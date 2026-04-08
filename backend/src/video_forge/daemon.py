from __future__ import annotations

import asyncio
import json
import logging
import os
import time
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

import uvicorn
import yaml
from fastapi import FastAPI
from sqlalchemy import select
from watchfiles import Change, awatch

from video_forge.assets.character_manager import CharacterManager
from video_forge.assets.lora_manager import LORA_EXTENSIONS, LoRAManager
from video_forge.config import get_settings
from video_forge.core.models.asset import LoRAModel
from video_forge.core.models.project import ProjectModel
from video_forge.core.schemas.asset import CharacterCard, CharacterRefImage, LoRAEntry
from video_forge.database import get_db_session
from video_forge.jobs.scheduler import JobScheduler, ScheduledTask
from video_forge.research.engine import get_research_engine, init_research_engine

logger = logging.getLogger(__name__)

IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp", ".tif", ".tiff"}
SCRIPT_EXTENSIONS = {".txt", ".yaml", ".yml"}


def _is_under(root: Path, path: Path) -> bool:
    try:
        path.resolve().relative_to(root.resolve())
        return True
    except ValueError:
        return False


def _pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    return True


class CronJobLockManager:
    """Lock files under ``data/locks/{job_type}.lock`` for cron-safe idempotency."""

    def __init__(self, locks_dir: Path, stale_seconds: float = 3600.0) -> None:
        self._locks_dir = locks_dir
        self.stale_seconds = stale_seconds

    def _path(self, job_type: str) -> Path:
        return self._locks_dir / f"{job_type}.lock"

    def _acquire_sync(self, job_type: str) -> bool:
        self._locks_dir.mkdir(parents=True, exist_ok=True)
        path = self._path(job_type)
        now = time.time()

        if path.exists():
            age = now - path.stat().st_mtime
            if age > self.stale_seconds:
                try:
                    path.unlink(missing_ok=True)
                except OSError as exc:
                    logger.debug("Could not remove stale lock %s: %s", path, exc)
            else:
                try:
                    data = json.loads(path.read_text(encoding="utf-8"))
                    pid = int(data.get("pid", -1))
                    if pid == os.getpid():
                        return False
                    if _pid_alive(pid):
                        return False
                except (OSError, ValueError, json.JSONDecodeError) as exc:
                    logger.debug("Could not read lock file %s: %s", path, exc)
                try:
                    path.unlink()
                except OSError:
                    return False

        payload = {
            "pid": os.getpid(),
            "started_at": datetime.utcnow().isoformat(),
            "job_type": job_type,
        }
        try:
            path.write_text(json.dumps(payload), encoding="utf-8")
        except OSError:
            return False
        return True

    def _release_sync(self, job_type: str) -> None:
        path = self._path(job_type)
        if not path.exists():
            return
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if int(data.get("pid", -1)) == os.getpid():
                path.unlink(missing_ok=True)
        except (OSError, ValueError, json.JSONDecodeError) as exc:
            logger.debug("Lock release read error for %s, removing: %s", job_type, exc)
            try:
                path.unlink(missing_ok=True)
            except OSError as inner_exc:
                logger.debug("Could not remove lock %s: %s", path, inner_exc)

    async def acquire(self, job_type: str) -> bool:
        return await asyncio.to_thread(self._acquire_sync, job_type)

    async def release(self, job_type: str) -> None:
        await asyncio.to_thread(self._release_sync, job_type)

    def wrap_coro(
        self,
        job_type: str,
        factory: Callable[[], Awaitable[None]],
    ) -> Callable[[], Awaitable[None]]:
        async def _wrapped() -> None:
            if not await self.acquire(job_type):
                logger.info("Skipping job %s: lock held or concurrent run", job_type)
                return
            try:
                await factory()
            finally:
                await self.release(job_type)

        return _wrapped


@dataclass
class FolderWatcher:
    """Watch configured directories and dispatch asset / project hooks."""

    character_refs_dir: Path
    lora_dir: Path
    scripts_dir: Path
    character_manager: CharacterManager = field(default_factory=CharacterManager)
    lora_manager: LoRAManager = field(default_factory=LoRAManager)
    debounce_ms: int = 500

    def paths_to_watch(self) -> list[Path]:
        out: list[Path] = []
        for p in (self.character_refs_dir, self.lora_dir, self.scripts_dir):
            if p.exists():
                out.append(p)
        return out

    async def handle_paths(self, paths: set[str]) -> None:
        for raw in paths:
            path = Path(raw)
            if not path.is_file():
                continue
            suffix = path.suffix.lower()
            try:
                if _is_under(self.character_refs_dir, path):
                    if suffix in IMAGE_EXTENSIONS:
                        await self._register_character_image(path)
                elif _is_under(self.lora_dir, path):
                    if suffix == ".safetensors" or suffix in LORA_EXTENSIONS:
                        await self._register_lora(path)
                elif _is_under(self.scripts_dir, path):
                    if suffix in SCRIPT_EXTENSIONS:
                        await self._create_project_from_script(path)
            except Exception as e:
                logger.warning("Folder watcher handler failed for %s: %s", path, e)

    async def _register_character_image(self, path: Path) -> None:
        async with get_db_session() as session:
            card = CharacterCard(
                name=path.stem,
                description=f"Auto-registered from {path.name}",
                images=[CharacterRefImage(path=str(path.resolve()))],
                metadata={"source": "folder_watcher", "auto": True},
            )
            await self.character_manager.create(session, card)
        logger.info("Registered character ref from watch: %s", path)

    async def _register_lora(self, path: Path) -> None:
        if not path.exists():
            return
        resolved = str(path.resolve())
        async with get_db_session() as session:
            result = await session.execute(select(LoRAModel).where(LoRAModel.path == resolved))
            if result.scalar_one_or_none():
                return
            entry = LoRAEntry(
                lora_id=str(uuid.uuid4()),
                name=path.stem,
                filename=path.name,
                path=resolved,
                model_family=LoRAManager._guess_family(path),  # noqa: SLF001
                metadata={"source": "folder_watcher"},
            )
            await self.lora_manager.register(session, entry)
        logger.info("Registered LoRA from watch: %s", path)

    async def _create_project_from_script(self, path: Path) -> None:
        text = path.read_text(encoding="utf-8", errors="replace")
        if path.suffix.lower() in (".yaml", ".yml"):
            data = yaml.safe_load(text) or {}
            title = str(data.get("title", path.stem))
            synopsis = str(data.get("synopsis", data.get("description", "")))
        else:
            title = path.stem
            synopsis = text[:5000]

        resolved = str(path.resolve())
        async with get_db_session() as session:
            result = await session.execute(
                select(ProjectModel).where(ProjectModel.metadata_json.contains(resolved))
            )
            if result.scalars().first():
                logger.info("Project already exists for script %s", path)
                return

            meta = {"source_script": resolved, "imported_from": "folder_watcher"}
            project = ProjectModel(
                title=title,
                synopsis=synopsis,
                status="draft",
                metadata_json=json.dumps(meta),
            )
            session.add(project)
        logger.info("Created project from script watch: %s", path)

    async def run(self, stop_event: asyncio.Event) -> None:
        roots = self.paths_to_watch()
        if not roots:
            logger.warning("FolderWatcher: no watch roots exist yet")
            while not stop_event.is_set():
                await asyncio.sleep(1.0)
            return

        async for changes in awatch(*roots, debounce=self.debounce_ms, stop_event=stop_event):
            batch_paths: set[str] = set()
            for change, changed_str in changes:
                if change == Change.deleted:
                    continue
                batch_paths.add(changed_str)
            if batch_paths:
                await self.handle_paths(batch_paths)


class DaemonRunner:
    """Long-running async service: scheduler, file watchers, and health HTTP."""

    def __init__(
        self,
        *,
        health_host: str | None = None,
        health_port: int | None = None,
        lock_stale_seconds: float = 3600.0,
    ) -> None:
        self._settings = get_settings()
        self._data_dir = Path(self._settings.storage.data_dir)
        self._locks_dir = self._data_dir / "locks"
        self._lock_manager = CronJobLockManager(self._locks_dir, stale_seconds=lock_stale_seconds)
        self._scheduler = JobScheduler()
        self._watch_dirs: list[Path] = []
        self._character_refs = Path(self._settings.storage.assets_dir) / "character_refs"
        self._lora_dir = Path(self._settings.storage.lora_dir)
        self._scripts_dir = self._data_dir / "scripts"
        self._watcher = FolderWatcher(
            character_refs_dir=self._character_refs,
            lora_dir=self._lora_dir,
            scripts_dir=self._scripts_dir,
        )
        self._stop = asyncio.Event()
        self._tasks: list[asyncio.Task[Any]] = []
        self._started_at: float | None = None
        self._health_host = health_host or "127.0.0.1"
        self._health_port = health_port if health_port is not None else self._settings.daemon_health_port

    def add_watch_directory(self, path: str | Path) -> None:
        p = Path(path)
        self._watch_dirs.append(p)
        logger.info("Added watch directory: %s", p)

    def get_status(self) -> dict[str, Any]:
        return {
            "running": self._started_at is not None and not self._stop.is_set(),
            "started_at": datetime.utcfromtimestamp(self._started_at).isoformat() if self._started_at else None,
            "scheduler_tasks": self._scheduler.list_tasks(),
            "extra_watch_dirs": [str(p) for p in self._watch_dirs],
            "character_refs_dir": str(self._character_refs),
            "lora_dir": str(self._lora_dir),
            "scripts_dir": str(self._scripts_dir),
            "health": f"http://{self._health_host}:{self._health_port}/health",
        }

    def _build_health_app(self) -> FastAPI:
        runner = self

        app = FastAPI(title="VideoForge Daemon", version="0.1.0")

        @app.get("/health")
        async def health() -> dict[str, Any]:
            return {"status": "ok", "daemon": runner.get_status()}

        return app

    async def _health_server(self) -> None:
        config = uvicorn.Config(
            self._build_health_app(),
            host=self._health_host,
            port=self._health_port,
            log_level="warning",
        )
        server = uvicorn.Server(config)
        self._uvicorn_server = server
        await server.serve()

    async def _run_scheduler(self) -> None:
        await self._scheduler.start()

    async def _run_folder_watch(self) -> None:
        roots: list[Path] = []
        for p in self._watch_dirs:
            if p.exists():
                roots.append(p)
        roots.extend(self._watcher.paths_to_watch())
        seen: set[Path] = set()
        uniq: list[Path] = []
        for p in roots:
            key = p.resolve()
            if key not in seen:
                seen.add(key)
                uniq.append(p)
        if not uniq:
            logger.warning("No watch directories exist; folder watch idle")
            while not self._stop.is_set():
                await asyncio.sleep(1.0)
            return

        async for changes in awatch(*uniq, debounce=self._watcher.debounce_ms, stop_event=self._stop):
            batch_paths: set[str] = set()
            for change, changed_str in changes:
                if change == Change.deleted:
                    continue
                batch_paths.add(changed_str)
            if batch_paths:
                await self._watcher.handle_paths(batch_paths)

    async def _trend_scan_job(self) -> None:
        await init_research_engine()
        engine = get_research_engine()
        await engine.scan_trends()

    async def _nightly_job(self) -> None:
        from video_forge.core.enums import JobStage
        from video_forge.core.schemas.job import JobCreate
        from video_forge.jobs.executor import JobExecutor
        from video_forge.jobs.handlers import register_all_handlers
        from video_forge.jobs.manager import JobManager

        async with get_db_session() as session:
            mgr = JobManager()
            job = await mgr.create_job(
                session,
                JobCreate(
                    job_type="nightly_run",
                    stage=JobStage.TREND_COLLECTION,
                    parameters={
                        "max_trends": 50,
                        "regions": ["US"],
                        "num_concepts": 3,
                    },
                    tags=["nightly"],
                ),
            )
            if job is None:
                logger.error("Failed to create nightly_run job")
                return
            job_id = job.job_id

        logger.info("Created nightly_run job: %s", job_id)

        executor = JobExecutor()
        register_all_handlers(executor)
        result = await executor.execute_job(job_id)

        if result is None:
            logger.error("nightly_run job execution failed: %s", job_id)
            return

        logger.info("nightly_run job completed: id=%s status=%s", job_id, result.status.value)

    def _register_default_tasks(self) -> None:
        self._scheduler.register_task(
            ScheduledTask(
                name="trend_scan",
                interval_seconds=3600.0,
                coro_factory=self._lock_manager.wrap_coro("trend_scan", self._trend_scan_job),
            )
        )
        self._scheduler.register_task(
            ScheduledTask(
                name="nightly_run",
                interval_seconds=86400.0,
                coro_factory=self._lock_manager.wrap_coro("nightly_run", self._nightly_job),
            )
        )

    async def start(self) -> None:
        if self._started_at is not None:
            return
        self._started_at = time.time()
        self._stop.clear()
        self._register_default_tasks()

        gather_tasks = [
            asyncio.create_task(self._run_scheduler(), name="scheduler"),
            asyncio.create_task(self._run_folder_watch(), name="folder_watch"),
            asyncio.create_task(self._health_server(), name="health"),
        ]
        self._tasks = gather_tasks
        await asyncio.gather(*gather_tasks)

    async def stop(self) -> None:
        self._stop.set()
        self._scheduler.stop()
        server = getattr(self, "_uvicorn_server", None)
        if server is not None:
            server.should_exit = True
        for t in self._tasks:
            t.cancel()
        try:
            await asyncio.gather(*self._tasks, return_exceptions=True)
        finally:
            self._tasks.clear()
            self._started_at = None


async def run_daemon() -> None:
    runner = DaemonRunner()
    try:
        await runner.start()
    except asyncio.CancelledError:
        await runner.stop()
        raise
