from __future__ import annotations

import asyncio
import importlib.util
import logging
import os
import re
import time
from contextlib import asynccontextmanager
from urllib.parse import urlsplit

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from video_forge.config import BACKEND_DIR, get_settings
from video_forge.logging_config import setup_logging

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    from video_forge.database import close_db, init_db
    from video_forge.providers.llm.registry import init_llm_registry
    from video_forge.research.engine import init_research_engine

    settings = get_settings()
    setup_logging(
        level=settings.log_level,
        log_file=str(BACKEND_DIR / "data" / "logs" / "video_forge.log"),
    )

    from video_forge.assets.registry import get_asset_registry
    get_asset_registry()

    for name, init_fn in [
        ("database", init_db),
        ("LLM registry", init_llm_registry),
        ("research engine", init_research_engine),
    ]:
        try:
            await init_fn()
        except Exception as exc:
            logger.error("Failed to initialize %s (degraded mode): %s", name, exc)

    from video_forge.database import check_db_health
    if not await check_db_health():
        logger.error(
            "Database health check FAILED after init — queries will likely fail. "
            "The DB file may be corrupted or the schema migration encountered an error. "
            "Delete backend/data/video_forge.db to start with a fresh database."
        )

    await _cleanup_stale_jobs()

    if settings.wangp.headless_boot:
        try:
            from video_forge.services.wangp_service import get_wangp_service
            wangp_status = await asyncio.to_thread(get_wangp_service().boot_headless)
            if not wangp_status.get("running"):
                logger.warning("Wan2GP unavailable: %s", wangp_status.get("detail", "not ready"))
        except Exception as exc:
            logger.warning("Wan2GP unavailable: %s", exc)

    await _log_dependency_status()
    from video_forge import studio_jobs
    studio_jobs.start()
    logger.info("VideoForge ready")

    yield

    studio_jobs.shutdown()
    logger.info("Shutting down...")

    from video_forge.api.routes.pipeline import _running_jobs
    for job_id, task in list(_running_jobs.items()):
        logger.info("Cancelling pipeline task %s", job_id)
        task.cancel()
    _running_jobs.clear()

    try:
        from video_forge.services.wangp_service import get_wangp_service

        get_wangp_service().stop_headless()
    except Exception:
        pass
    await close_db()


async def _cleanup_stale_jobs() -> None:
    """Mark any jobs still in a live state as failed — they were interrupted by a server restart."""
    try:
        from datetime import datetime

        from sqlalchemy import select

        from video_forge.core.enums import JobStatus
        from video_forge.database import get_db_session
        from video_forge.core.models.job import JobModel

        live_states = {
            JobStatus.RUNNING.value,
            JobStatus.WAITING_FOR_BACKEND.value,
            JobStatus.RETRYING.value,
            JobStatus.QUEUED.value,
        }
        async with get_db_session() as session:
            result = await session.execute(
                select(JobModel).where(JobModel.status.in_(list(live_states)))
            )
            stale_jobs = result.scalars().all()
            count = 0
            for job in stale_jobs:
                job.status = JobStatus.FAILED.value
                job.error = "Server restarted while job was in progress"
                job.completed_at = datetime.utcnow()
                count += 1
            if count:
                await session.commit()
                logger.warning("Marked %d stale job(s) as failed (server restarted)", count)
    except Exception as exc:
        logger.warning("Stale job cleanup failed: %s", exc)


async def _log_dependency_status():
    try:
        from video_forge.services.dependency_manager import get_dependency_manager
        mgr = get_dependency_manager()
        deps = await mgr.check_all()

        issues: list[str] = []
        if not (deps.get("ffmpeg") and deps["ffmpeg"].status.value in ("ok", "running")):
            issues.append("FFmpeg missing")
        if not (deps.get("codex_auth") and deps["codex_auth"].status.value in ("ok", "running")):
            issues.append("Codex auth not set")
        models_ready = (
            deps.get("wan_models")
            and deps["wan_models"].status.value == "ok"
            and deps.get("ltx_models")
            and deps["ltx_models"].status.value == "ok"
        )
        if not models_ready:
            issues.append("models not downloaded")

        if issues:
            logger.warning("Service warnings: %s", ", ".join(issues))
    except Exception as exc:
        logger.debug("Dependency check on startup skipped: %s", exc)


def create_app() -> FastAPI:
    settings = get_settings()

    app = FastAPI(
        title="VideoForge",
        description="AI-powered video content studio API",
        version="0.1.0",
        lifespan=lifespan,
    )

    cors_origins = getattr(settings, "cors_origins", None) or [
        "http://localhost:3000",
        "http://127.0.0.1:3000",
    ]
    app.add_middleware(
        CORSMiddleware,
        allow_origins=cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.middleware("http")
    async def local_requests(request: Request, call_next):
        origin=request.headers.get("origin")
        allowed={*cors_origins,"http://127.0.0.1:8003","http://localhost:8003"}
        if os.environ.get("VIDEOFORGE_UI"):
            allowed.add(os.environ["VIDEOFORGE_UI"])
        here={"localhost","127.0.0.1","::1","testserver","test"}
        # The studio page forwards requests and puts the address the browser used in this header.
        through=request.headers.get("x-forwarded-host")
        try:
            foreign=through is not None and urlsplit("//"+through).hostname not in here
        except ValueError:
            foreign=True
        if foreign or request.url.hostname not in here or (
            origin and origin not in allowed
        ) or request.headers.get("sec-fetch-site")=="cross-site":
            return JSONResponse(status_code=403,content={"detail":"Local requests only"})
        if request.url.path.rstrip("/")=="/api/admin/reset-data":
            return JSONResponse(status_code=403,content={"detail":"Studio data reset is disabled"})
        if request.method=="POST" and re.fullmatch(
            r"/api/(generation/(image|video)|pipeline/(run|scene|projects/[^/]+/regenerate-stage))/?",request.url.path
        ):
            # These start an engine beside the queue. Two loaded models would not fit on the graphics card.
            return JSONResponse(status_code=410,content={"detail":"This address starts an engine outside the studio queue and is switched off. "
                "Use /api/studio/projects/{id}/jobs, see docs/API.md"})
        return await call_next(request)

    if settings.debug:
        @app.middleware("http")
        async def request_logging_middleware(request: Request, call_next):
            start = time.perf_counter()
            response = await call_next(request)
            elapsed_ms = (time.perf_counter() - start) * 1000
            logger.info(
                "%s %s -> %d (%.1fms)",
                request.method, request.url.path, response.status_code, elapsed_ms,
            )
            return response

    @app.exception_handler(Exception)
    async def global_exception_handler(request: Request, exc: Exception):
        logger.error(
            "Unhandled exception on %s %s: %s",
            request.method, request.url.path, exc, exc_info=True,
        )
        detail = str(exc) if settings.debug else "Internal server error"
        return JSONResponse(
            status_code=500,
            content={"error": type(exc).__name__, "detail": detail},
        )

    from video_forge.api.routes import (
        assets,
        generation,
        ideas,
        jobs,
        pipeline,
        projects,
        reports,
        research,
        setup,
        settings as settings_routes,
        trends,
    )

    from video_forge.api.routes import studio
    from video_forge.api.routes import studio_package, studio_writers, studio_library, studio_catalog
    # Package routes come first. The general export route would claim their addresses.
    app.include_router(studio_package.router,prefix="/api/studio",tags=["studio"])
    app.include_router(studio.router,prefix="/api/studio",tags=["studio"])
    app.include_router(studio_writers.router,prefix="/api/studio",tags=["studio"])
    app.include_router(studio_library.router,prefix="/api/studio",tags=["studio"])
    app.include_router(studio_catalog.router,prefix="/api/studio",tags=["studio"])
    if importlib.util.find_spec("video_forge.api.routes.studio_publish"):
        from video_forge.api.routes import studio_publish
        app.include_router(studio_publish.router,prefix="/api/studio",tags=["studio"])
    app.include_router(trends.router, prefix="/api/trends", tags=["trends"])
    app.include_router(research.router, prefix="/api/research", tags=["research"])
    app.include_router(ideas.router, prefix="/api/ideas", tags=["ideas"])
    app.include_router(projects.router, prefix="/api/projects", tags=["projects"])
    app.include_router(jobs.router, prefix="/api/jobs", tags=["jobs"])
    app.include_router(assets.router, prefix="/api/assets", tags=["assets"])
    app.include_router(generation.router, prefix="/api/generation", tags=["generation"])
    app.include_router(pipeline.router, prefix="/api/pipeline", tags=["pipeline"])
    app.include_router(reports.router, prefix="/api/reports", tags=["reports"])
    app.include_router(settings_routes.router, prefix="/api/settings", tags=["settings"])
    app.include_router(setup.router, prefix="/api/setup", tags=["setup"])

    @app.get("/api/health")
    async def health():
        return {"status": "ok", "app": settings.app_name}

    @app.get("/api/health/detailed")
    async def health_detailed():
        """Deep health check used by the startup script to detect broken-but-running instances.

        Returns HTTP 200 always (so the caller can inspect the body), but the
        ``status`` field will be ``"degraded"`` when critical subsystems are down.
        """
        from video_forge.database import check_db_health
        from video_forge.providers.llm.registry import get_llm_registry

        db_ok = await check_db_health()

        llm_ok = False
        llm_detail: str = "not checked"
        try:
            registry = get_llm_registry()
            providers = registry.available_providers
            roles = registry.configured_roles
            llm_ok = len(providers) > 0 and len(roles) > 0
            llm_detail = (
                f"providers={providers}, roles={len(roles)}"
                if llm_ok
                else f"no providers registered (providers={providers}, roles={len(roles)})"
            )
        except Exception as exc:
            llm_detail = str(exc)

        overall = "ok" if (db_ok and llm_ok) else "degraded"
        return {
            "status": overall,
            "app": settings.app_name,
            "db": db_ok,
            "llm": llm_ok,
            "detail": {
                "db": "ok" if db_ok else "unreachable",
                "llm": llm_detail,
            },
        }

    @app.post("/api/admin/shutdown")
    async def admin_shutdown():
        """Gracefully terminate the server process.

        Uses signal.raise_signal(SIGINT) which triggers uvicorn's native
        graceful-shutdown on all platforms including Windows (where SIGTERM
        calls TerminateProcess and kills before the HTTP response is sent).
        """
        import asyncio
        import signal as _signal

        logger.info("Shutdown requested via /api/admin/shutdown")

        async def _do_shutdown():
            await asyncio.sleep(1.0)
            _signal.raise_signal(_signal.SIGINT)

        asyncio.create_task(_do_shutdown())
        return {"status": "shutting_down"}

    @app.post("/api/admin/reset-data")
    async def admin_reset_data():
        """Wipe all job data, output folders, and recreate the DB from scratch.

        Steps:
        1. Cancel all running pipeline tasks.
        2. Drop and recreate all DB tables (+ dynamic migrations).
        3. Delete contents of ``backend/output/`` and ``backend/data/logs/``.
        """
        import shutil

        from video_forge.api.routes.pipeline import _running_jobs
        from video_forge.core.models.base import Base
        from video_forge.database import get_engine, init_db

        cancelled = 0
        for job_id, task in list(_running_jobs.items()):
            logger.info("Reset: cancelling pipeline task %s", job_id)
            task.cancel()
            cancelled += 1
        _running_jobs.clear()

        engine = await get_engine()
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.drop_all)
        await init_db()
        logger.info("Reset: DB tables dropped and recreated")

        output_dir = BACKEND_DIR / "output"
        output_cleared = False
        if output_dir.exists():
            for child in output_dir.iterdir():
                try:
                    if child.is_dir():
                        shutil.rmtree(child)
                    else:
                        child.unlink()
                except Exception as exc:
                    logger.warning("Reset: could not remove %s: %s", child, exc)
            output_cleared = True

        logs_dir = BACKEND_DIR / "data" / "logs"
        if logs_dir.exists():
            for child in logs_dir.iterdir():
                try:
                    child.unlink()
                except Exception:
                    pass

        logger.info("Reset: output and logs cleared")
        return {
            "status": "reset",
            "tables_recreated": True,
            "output_cleared": output_cleared,
            "jobs_cancelled": cancelled,
        }

    @app.get("/api/admin/services")
    async def admin_services():
        """Single-call aggregated service health for the frontend."""
        try:
            from video_forge.services.dependency_manager import get_dependency_manager
            mgr = get_dependency_manager()
            deps = await mgr.check_all()
            result = {}
            for name, info in deps.items():
                d = (
                    info.to_dict()
                    if hasattr(info, "to_dict")
                    else {"status": str(info.status.value), "detail": str(info.detail)}
                )
                if name == "wangp" and isinstance(d.get("extras"), dict):
                    d.update(d["extras"])
                status_val = d.get("status", "unknown")
                if status_val in ("ok", "running"):
                    d["level"] = "ok"
                elif status_val == "found_stopped":
                    d["level"] = "degraded"
                else:
                    d["level"] = "offline"
                result[name] = d
            return {"services": result}
        except Exception as exc:
            logger.warning("Service health check failed: %s", exc)
            return {"services": {}, "error": str(exc)}

    return app
