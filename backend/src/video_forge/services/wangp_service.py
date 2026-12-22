from __future__ import annotations

import asyncio
import importlib
import json
import logging
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from video_forge.child_process import tie
from video_forge.config import get_settings

logger = logging.getLogger(__name__)

_DEFAULT_WANGP_DISCLOSURE = "VideoForge uses Wan2GP (WanGP) as its local generation engine."
_WANGP_COMMON_PATHS_WIN = [
    Path.home() / "Documents" / "Software" / "Wan2GP",
    Path("C:/Users/Usuario/Documents/AI/Wan2GP"),
    Path.home() / "Documents" / "AI" / "Wan2GP",
    Path.home() / "Wan2GP",
    Path("C:/Wan2GP"),
    Path("D:/Wan2GP"),
]
_INDEX_CACHE_TTL_SECONDS = 5.0
_HANDLER_MODULES = {
    "z_image": "models.z_image.z_image_handler",
    "ltx2": "models.ltx2.ltx2_handler",
    "flux2": "models.flux.flux_handler",
}
_SAVED_LINE = re.compile(r"New (?:\w+ )+saved to Path: (.+)$")
_TASK_LINE = re.compile(r"^\s*\[Task (\d+)/\d+\]")
_DONE_LINE = re.compile(r"^\s*Task \d+ completed")
_HELP_PROBE_TTL_SECONDS = 120.0
_CLI_OUTPUT_TAIL_LINES = 160
_SUBPROCESS_IDLE_TIMEOUT = 600
_JOB_SETTINGS_FILENAME = "task_settings.json"
_LAUNCHER_BATCH_FILES = ("safe-wangp-headless.bat", "run.bat")
# Also tells the studio that the engine stopped early, because a refused task has its own message.
NO_FILE = "The engine finished without a file for this shot"
ProgressCallback = Callable[[int, int, str], None]

_STEP_PATTERNS = [
    re.compile(r"(?:step|Step|sampling|Sampling)\s*[:\s]*(\d+)\s*/\s*(\d+)", re.IGNORECASE),
    re.compile(r"(\d+)\s*/\s*(\d+)\s*\["),
    re.compile(r"\b(\d+)%\|"),
]
_PHASE_PATTERNS = [
    re.compile(r"(?:loading|Loading)\s+model", re.IGNORECASE),
    re.compile(r"(?:encoding|Encoding)", re.IGNORECASE),
    re.compile(r"(?:decoding|Decoding)", re.IGNORECASE),
    re.compile(r"(?:saving|Saving)", re.IGNORECASE),
    re.compile(r"(?:VAE|vae)", re.IGNORECASE),
]


def _parse_progress_line(line: str) -> tuple[int, int] | None:
    """Extract (current_step, total_steps) from a Wan2GP stdout line.

    Returns ``None`` when the line does not contain recognisable progress info.
    """
    for pattern in _STEP_PATTERNS:
        m = pattern.search(line)
        if m:
            groups = m.groups()
            if len(groups) == 2:
                return int(groups[0]), int(groups[1])
            if len(groups) == 1:
                pct = int(groups[0])
                return pct, 100
    return None


_WINDOWS_PYTHON_CANDIDATES = (
    "env_venv/Scripts/python.exe",
    "python.exe",
    ".venv/Scripts/python.exe",
    "venv/Scripts/python.exe",
    "env/Scripts/python.exe",
    "runtime/python.exe",
    "python/python.exe",
)
_POSIX_PYTHON_CANDIDATES = (
    "python",
    ".venv/bin/python",
    "venv/bin/python",
    "env/bin/python",
)


@dataclass(frozen=True)
class WanGPGenerationError:
    message: str


@dataclass(frozen=True)
class WanGPGenerationResult:
    success: bool
    generated_files: list[str]
    errors: list[WanGPGenerationError]
    total_tasks: int
    successful_tasks: int
    failed_tasks: int
    returncode: int
    command: list[str] = field(default_factory=list)
    output_tail: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class WanGPLauncher:
    kind: str
    entrypoint: str
    source: str
    python_path: str = ""
    notes: str = ""

    def to_dict(self) -> dict[str, str]:
        return {
            "kind": self.kind,
            "entrypoint": self.entrypoint,
            "python_path": self.python_path,
            "source": self.source,
            "notes": self.notes,
        }


class WanGPService:
    """Discovery, model inventory, and external headless execution wrapper for Wan2GP."""

    def __init__(self) -> None:
        self._file_index_root: Path | None = None
        self._file_index_timestamp: float = 0.0
        self._file_index: dict[str, list[str]] = {}
        self._headless_ready_root: Path | None = None
        self._headless_ready_timestamp: float = 0.0
        self._last_launcher: WanGPLauncher | None = None

    def get_status(self) -> dict[str, Any]:
        root = self.resolve_install_path()
        settings = get_settings().wangp
        available = root is not None
        launcher = self._discover_launcher(root) if root is not None else None
        ready = self._is_headless_ready(root)
        config_path = self._resolve_config_path(root) if root is not None else None

        if ready:
            detail = "Wan2GP headless launcher validated and ready for VideoForge jobs"
        elif available and launcher is not None:
            detail = "Wan2GP install detected and ready for headless use"
        elif available:
            detail = "Wan2GP install detected, but VideoForge could not find a runnable headless launcher"
        else:
            detail = "Wan2GP not detected. Point setup to your Wan2GP folder."

        return {
            "available": available,
            "running": ready,
            "booted": ready,
            "persistent_runtime": False,
            "headless_mode": "external_cli",
            "headless_boot": settings.headless_boot,
            "install_path": str(root) if root is not None else "",
            "config_path": str(config_path) if config_path is not None else "",
            "cli_args": list(settings.cli_args),
            "image_model_type": settings.image_model_type,
            "video_model_type": settings.video_model_type,
            "disclosure": settings.disclosure or _DEFAULT_WANGP_DISCLOSURE,
            "launcher": launcher.to_dict() if launcher is not None else {},
            "detail": detail,
        }

    def resolve_install_path(self) -> Path | None:
        settings = get_settings().wangp
        candidates: list[Path] = []

        for raw in [
            settings.install_path,
            os.environ.get("ATF_WANGP__INSTALL_PATH", ""),
            os.environ.get("ATF_WAN2GP_INSTALL_PATH", ""),
        ]:
            if raw:
                candidates.append(Path(raw).expanduser())

        candidates.extend(_WANGP_COMMON_PATHS_WIN)

        for candidate in candidates:
            try:
                resolved = candidate.resolve()
            except OSError:
                continue
            if self.is_valid_install(resolved):
                return resolved
        return None

    def is_valid_install(self, path: Path) -> bool:
        return (
            path.is_dir()
            and (path / "wgp.py").is_file()
            and (path / "defaults").is_dir()
        )

    def boot_headless(self) -> dict[str, Any]:
        root = self.resolve_install_path()
        if root is None:
            raise RuntimeError("Wan2GP install path is not configured or could not be detected.")

        launcher = self._require_launcher(root)
        now = time.time()
        if self._is_headless_ready(root) and (now - self._headless_ready_timestamp) < _HELP_PROBE_TTL_SECONDS:
            status = self.get_status()
            status["detail"] = "Wan2GP headless launcher already validated"
            return status

        command = self._build_probe_command(root, launcher)
        returncode, output_tail = self._run_command(command, cwd=root)
        if returncode != 0:
            raise RuntimeError(self._format_command_error(output_tail, "Wan2GP headless probe failed"))

        self._headless_ready_root = root
        self._headless_ready_timestamp = time.time()
        self._last_launcher = launcher

        status = self.get_status()
        status["running"] = True
        status["booted"] = True
        status["detail"] = "Wan2GP headless launcher validated"
        return status

    def stop_headless(self) -> dict[str, Any]:
        self._headless_ready_root = None
        self._headless_ready_timestamp = 0.0
        status = self.get_status()
        status["running"] = False
        status["booted"] = False
        status["detail"] = "Wan2GP headless launcher state cleared"
        return status

    def release_loaded_model(self) -> dict[str, Any]:
        return {
            "freed": True,
            "detail": (
                "Wan2GP jobs run in their own external process, so models are released when each job exits."
            ),
        }

    def list_models(self, *, force_refresh: bool = False) -> dict[str, Any]:
        root = self.resolve_install_path()
        if root is None:
            return {
                "install_path": "",
                "image_models": [],
                "video_models": [],
                "all_models": [],
                "selected": {
                    "image_model_type": get_settings().wangp.image_model_type,
                    "video_model_type": get_settings().wangp.video_model_type,
                },
            }

        config = self._read_runtime_config(root)
        search_roots = self._get_search_roots(root, config)
        file_index = self._get_file_index(root, search_roots, force_refresh=force_refresh)
        models = self._build_model_inventory(root, file_index)

        image_models = [model for model in models if model["usage"] == "image"]
        video_models = [model for model in models if model["usage"] == "video"]

        return {
            "install_path": str(root),
            "config_path": str(self._resolve_config_path(root)),
            "image_models": image_models,
            "video_models": video_models,
            "all_models": models,
            "selected": {
                "image_model_type": get_settings().wangp.image_model_type,
                "video_model_type": get_settings().wangp.video_model_type,
            },
        }

    def get_model_status(self, model_type: str) -> dict[str, Any] | None:
        models = self.list_models().get("all_models", [])
        return next((model for model in models if model["model_type"] == model_type), None)

    def ensure_model_ready(self, model_type: str, *, usage_label: str) -> dict[str, Any]:
        model = self.get_model_status(model_type)
        if model is None:
            raise RuntimeError(f"Wan2GP model '{model_type}' is unknown.")
        if model["installed"]:
            return model

        missing = ", ".join(model["missing_requirements"][:6]) or "required files are missing"
        raise RuntimeError(
            f"Wan2GP {usage_label} model '{model_type}' is not downloaded yet. "
            f"Download it in Wan2GP first, then retry. Missing: {missing}"
        )

    async def run_task(
        self,
        task_settings: dict[str, Any],
        *,
        output_dir: str | Path,
        progress_callback: ProgressCallback | None = None,
    ) -> WanGPGenerationResult:
        return await asyncio.to_thread(self._run_task_sync, task_settings, Path(output_dir), progress_callback)

    def _run_task_sync(
        self,
        task_settings: dict[str, Any],
        output_dir: Path,
        progress_callback: ProgressCallback | None = None,
    ) -> WanGPGenerationResult:
        root = self.resolve_install_path()
        if root is None:
            raise RuntimeError("Wan2GP install path is not configured or could not be detected.")

        launcher = self._require_launcher(root)
        output_dir = output_dir.resolve()
        output_dir.mkdir(parents=True, exist_ok=True)
        before_files = self._snapshot_files(output_dir)

        internal_dir = output_dir / "_wangp"
        internal_dir.mkdir(parents=True, exist_ok=True)
        settings_path = internal_dir / _JOB_SETTINGS_FILENAME
        settings_payload = self._normalize_task_settings(task_settings)
        settings_path.write_text(
            json.dumps(settings_payload, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )

        command = self._build_process_command(
            root=root,
            launcher=launcher,
            settings_path=settings_path,
            output_dir=output_dir,
        )

        logger.info("Launching Wan2GP headless job: %s", subprocess.list2cmdline(command))
        returncode, output_tail = self._run_command(command, cwd=root, progress_callback=progress_callback)
        generated_files = self._find_new_output_files(output_dir, before_files)
        self._headless_ready_root = root
        self._headless_ready_timestamp = time.time()
        self._last_launcher = launcher

        if returncode != 0:
            error_message = self._format_command_error(output_tail, "Wan2GP generation failed")
            return WanGPGenerationResult(
                success=False,
                generated_files=generated_files,
                errors=[WanGPGenerationError(message=error_message)],
                total_tasks=1,
                successful_tasks=0,
                failed_tasks=1,
                returncode=returncode,
                command=command,
                output_tail=output_tail,
            )

        return WanGPGenerationResult(
            success=True,
            generated_files=generated_files,
            errors=[],
            total_tasks=1,
            successful_tasks=1,
            failed_tasks=0,
            returncode=returncode,
            command=command,
            output_tail=output_tail,
        )

    def run_batch(
        self,
        tasks: list[dict[str, Any]],
        output_dir: Path,
        *,
        profile: str = "4",
        on_step: Callable[[int, int, int], None] | None = None,
        on_file: Callable[[int, Path], None] | None = None,
        on_poll: Callable[[], None] | None = None,
    ) -> tuple[dict[int, Path], dict[int, str], list[str]]:
        """Run several tasks in one Wan2GP process so the model loads once.

        Each task needs a unique output_filename. on_file fires as soon as a file is
        finished. Raising from any callback stops the engine process immediately.
        """
        root = self.resolve_install_path()
        if root is None:
            raise RuntimeError("Wan2GP install path is not configured or could not be detected.")
        output_dir = output_dir.resolve()
        (output_dir / "_wangp").mkdir(parents=True, exist_ok=True)
        settings_path = output_dir / "_wangp" / _JOB_SETTINGS_FILENAME
        settings_path.write_text(
            json.dumps([self._normalize_task_settings(t) for t in tasks], indent=2, ensure_ascii=False),
            encoding="utf-8",
        )
        names = {t["output_filename"]: i for i, t in enumerate(tasks)}
        if len(names) != len(tasks):
            raise ValueError("Batch tasks need unique output filenames")
        command = [
            *_without_flag(
                self._build_process_command(
                    root=root, launcher=self._require_launcher(root), settings_path=settings_path, output_dir=output_dir
                ),
                "--profile",
            ),
            "--profile",
            profile,
        ]
        done: dict[int, Path] = {}
        errors: dict[int, str] = {}
        current = 0

        waiting: dict[int, Path] = {}

        def hand_over(keep: int = -1) -> None:
            for index in [i for i in waiting if i != keep]:
                done[index] = waiting.pop(index)
                if on_file is not None:
                    on_file(index, done[index])

        def finished(path: Path) -> None:
            # Long clips are made in windows. The engine saves the film so far after each one, as name.mp4,
            # name(2).mp4 and so on, so a clip is only complete once the engine says that the task is.
            index = names.get(re.sub(r"\(\d+\)$", "", path.stem))
            if index is not None and index not in done and index not in errors and path.is_file():
                waiting[index] = path
                if tasks[index].get("image_mode"):
                    hand_over()

        def line_seen(line: str) -> None:
            nonlocal current
            task = _TASK_LINE.match(line)
            if task:
                current = int(task.group(1)) - 1
                hand_over(current)
            saved = _SAVED_LINE.search(line)
            if saved:
                finished(Path(saved.group(1).strip()))
            elif "[ERROR]" in line or "[SKIP]" in line:
                errors.setdefault(current, line.split("]", 1)[-1].strip()[:240])
                waiting.pop(current, None)
            elif _DONE_LINE.match(line):
                hand_over()
            elif on_step is not None:
                step = _parse_progress_line(line)
                if step:
                    on_step(current, *step)

        _, tail = self._run_command(command, cwd=root, on_line=line_seen, on_poll=on_poll)
        hand_over()
        for path in sorted(output_dir.iterdir(), key=lambda p: p.stat().st_mtime):
            finished(path)
        hand_over()
        for index in range(len(tasks)):
            if index not in done:
                errors.setdefault(index, NO_FILE)
        return done, {i: e for i, e in errors.items() if i not in done}, tail

    def _resolve_config_path(self, root: Path | None) -> Path:
        settings = get_settings().wangp
        if root is None:
            raise RuntimeError("Wan2GP install path is not configured.")
        raw = (settings.config_path or "").strip()
        if not raw:
            return (root / "wgp_config.json").resolve()
        path = Path(raw).expanduser()
        if not path.is_absolute():
            path = root / path
        return path.resolve()

    def _read_runtime_config(self, root: Path) -> dict[str, Any]:
        config_path = self._resolve_config_path(root)
        if not config_path.exists():
            return {}
        try:
            return json.loads(config_path.read_text(encoding="utf-8"))
        except Exception as exc:
            logger.warning("Failed to read Wan2GP config at %s: %s", config_path, exc)
            return {}

    def _get_search_roots(self, root: Path, config: dict[str, Any]) -> list[Path]:
        raw_paths = list(config.get("checkpoints_paths", []) or [])
        if not raw_paths:
            raw_paths = ["ckpts", "."]

        roots: list[Path] = []
        for raw_path in raw_paths:
            base = Path(raw_path)
            if not base.is_absolute():
                base = root / base
            resolved = base.resolve()
            if resolved.exists() and resolved not in roots:
                roots.append(resolved)

        if root not in roots:
            roots.append(root)
        return roots

    def model_folders(self) -> list[Path]:
        """Every folder the engine searches for models. Empty when there is no Wan2GP."""
        root = self.resolve_install_path()
        return self._get_search_roots(root, self._read_runtime_config(root)) if root is not None else []

    def download_folder(self) -> Path:
        """Where new model files belong: the first folder in the engine's own list."""
        root = self.resolve_install_path()
        if root is None:
            raise RuntimeError("Wan2GP was not found on this computer.")
        first = Path(next(iter(self._read_runtime_config(root).get("checkpoints_paths") or []), "ckpts"))
        return (first if first.is_absolute() else root / first).resolve()

    def forget_files(self) -> None:
        """Look at the disk again next time, for example after a download."""
        self._file_index_root = None

    def _get_file_index(
        self,
        root: Path,
        search_roots: list[Path],
        *,
        force_refresh: bool = False,
    ) -> dict[str, list[str]]:
        now = time.time()
        if (
            not force_refresh
            and self._file_index_root == root
            and (now - self._file_index_timestamp) < _INDEX_CACHE_TTL_SECONDS
        ):
            return self._file_index

        index: dict[str, list[str]] = {}
        visited: set[Path] = set()
        for search_root in search_roots:
            if not search_root.exists():
                continue
            # WanGP often lists both ckpts and ".". Avoid scanning the Python
            # runtime, model download metadata, outputs and the same tree twice.
            for parent, dirs, files in os.walk(search_root):
                folder = Path(parent)
                if folder in visited:
                    dirs.clear()
                    continue
                visited.add(folder)
                dirs[:] = [d for d in dirs if d.lower() not in {
                    ".git", ".cache", "__pycache__", "env_venv", "venv", ".venv",
                    "env", "node_modules", "outputs", "site-packages", ".triton_cache"
                }]
                for name in files:
                    index.setdefault(name.lower(), []).append(str(folder / name))

        self._file_index_root = root
        self._file_index_timestamp = now
        self._file_index = index
        return index

    def _build_model_inventory(self, root: Path, file_index: dict[str, list[str]]) -> list[dict[str, Any]]:
        model_files = sorted((root / "defaults").glob("*.json")) + sorted((root / "finetunes").glob("*.json"))
        models: list[dict[str, Any]] = []
        settings = get_settings().wangp

        for path in model_files:
            try:
                raw = json.loads(path.read_text(encoding="utf-8"))
            except Exception as exc:
                logger.warning("Skipping invalid Wan2GP model definition %s: %s", path, exc)
                continue

            model_type = path.stem
            model_def = dict(raw.get("model", {}) or {})
            architecture = str(model_def.get("architecture", model_type) or model_type)
            family = self._infer_family(architecture)
            usage = self._infer_usage(family)

            required_choice_groups = self._extract_primary_choice_groups(model_def)
            auxiliary_files = self._extract_auxiliary_required_files(root, family, architecture, model_def)
            found_files: list[str] = []
            missing_requirements: list[str] = []

            for choice_group in required_choice_groups:
                found_choice = next(
                    (
                        self._locate_file_in_index(file_index, filename)
                        for filename in choice_group
                        if self._locate_file_in_index(file_index, filename)
                    ),
                    None,
                )
                if found_choice is not None:
                    found_files.append(Path(found_choice).name)
                else:
                    missing_requirements.append("one of: " + ", ".join(choice_group))

            for filename in auxiliary_files:
                found_choice = self._locate_file_in_index(file_index, filename)
                if found_choice is not None:
                    found_files.append(Path(found_choice).name)
                else:
                    missing_requirements.append(filename)

            models.append({
                "model_type": model_type,
                "label": str(model_def.get("name", model_type)),
                "family": family,
                "usage": usage,
                "architecture": architecture,
                "description": str(model_def.get("description", "")),
                "installed": len(missing_requirements) == 0 and len(required_choice_groups) > 0,
                "missing_requirements": missing_requirements,
                "found_files": sorted(set(found_files)),
                "definition_path": str(path),
                "recommended": (
                    model_type == settings.image_model_type if usage == "image"
                    else model_type == settings.video_model_type
                ),
                "selected": model_type in {settings.image_model_type, settings.video_model_type},
                "default_settings": {
                    key: value
                    for key, value in raw.items()
                    if key != "model"
                },
            })

        return models

    def _discover_launcher(self, root: Path | None) -> WanGPLauncher | None:
        if root is None:
            return None

        python_path = self._discover_python_executable(root)
        if python_path is not None:
            return WanGPLauncher(
                kind="python",
                entrypoint=str(python_path),
                python_path=str(python_path),
                source="python_executable",
            )

        for filename in _LAUNCHER_BATCH_FILES:
            launcher = root / filename
            if launcher.is_file():
                return WanGPLauncher(
                    kind="batch",
                    entrypoint=str(launcher),
                    source=filename,
                    notes="Fallback launcher. Custom VideoForge CLI args are not injected in this mode.",
                )

        system_python = shutil.which("python")
        if system_python:
            return WanGPLauncher(
                kind="python",
                entrypoint=system_python,
                python_path=system_python,
                source="system_python",
                notes="Using python from PATH. Wan2GP dependencies must be installed there.",
            )

        return None

    def _discover_python_executable(self, root: Path) -> Path | None:
        candidates = _WINDOWS_PYTHON_CANDIDATES if os.name == "nt" else _POSIX_PYTHON_CANDIDATES
        for relative in candidates:
            candidate = (root / relative).resolve()
            if candidate.is_file():
                return candidate

        for filename in _LAUNCHER_BATCH_FILES:
            launcher = root / filename
            if not launcher.is_file():
                continue
            parsed = self._parse_python_from_launcher(launcher)
            if parsed is not None:
                return parsed
        return None

    def _parse_python_from_launcher(self, launcher_path: Path) -> Path | None:
        try:
            lines = launcher_path.read_text(encoding="utf-8", errors="ignore").splitlines()
        except Exception as exc:
            logger.debug("Could not read Wan2GP launcher %s: %s", launcher_path, exc)
            return None

        for raw_line in lines:
            line = raw_line.strip()
            if not line or line.lower().startswith("@echo"):
                continue

            lower = line.lower()
            if "activate.bat" in lower:
                env_path = self._extract_activate_env_path(line)
                if env_path:
                    python_path = (Path(env_path) / ("python.exe" if os.name == "nt" else "bin/python")).resolve()
                    if python_path.is_file():
                        return python_path

            for token in self._extract_quoted_or_split_tokens(line):
                token_lower = token.lower()
                if token_lower.endswith("python.exe") or token_lower.endswith("/python") or token_lower.endswith("\\python"):
                    path = Path(token).expanduser()
                    if path.is_file():
                        return path.resolve()

        return None

    def _extract_activate_env_path(self, line: str) -> str:
        tokens = self._extract_quoted_or_split_tokens(line)
        for index, token in enumerate(tokens):
            if token.lower().endswith("activate.bat") and index + 1 < len(tokens):
                return tokens[index + 1]
        return ""

    @staticmethod
    def _extract_quoted_or_split_tokens(line: str) -> list[str]:
        tokens: list[str] = []
        current = ""
        in_quotes = False
        for char in line:
            if char == '"':
                in_quotes = not in_quotes
                continue
            if char.isspace() and not in_quotes:
                if current:
                    tokens.append(current)
                    current = ""
                continue
            current += char
        if current:
            tokens.append(current)
        return tokens

    def _require_launcher(self, root: Path) -> WanGPLauncher:
        launcher = self._discover_launcher(root)
        if launcher is None:
            raise RuntimeError(
                "VideoForge found Wan2GP, but could not find a runnable python environment or launcher script."
            )
        self._last_launcher = launcher
        return launcher

    def _build_probe_command(self, root: Path, launcher: WanGPLauncher) -> list[str]:
        return self._build_wgp_command(
            root=root,
            launcher=launcher,
            extra_args=["--help"],
            include_process_args=False,
        )

    def _build_process_command(
        self,
        *,
        root: Path,
        launcher: WanGPLauncher,
        settings_path: Path,
        output_dir: Path,
    ) -> list[str]:
        return self._build_wgp_command(
            root=root,
            launcher=launcher,
            extra_args=[
                "--process",
                str(settings_path),
                "--output-dir",
                str(output_dir),
            ],
            include_process_args=True,
        )

    def _build_wgp_command(
        self,
        *,
        root: Path,
        launcher: WanGPLauncher,
        extra_args: list[str],
        include_process_args: bool,
    ) -> list[str]:
        config_args = self._build_config_cli_args(root)
        if launcher.kind == "python":
            command = [
                launcher.python_path or launcher.entrypoint,
                "wgp.py",
                *self._cli_args_for_python_launcher(),
                *config_args,
                *extra_args,
            ]
            return [str(part) for part in command]

        if launcher.kind == "batch":
            batch_args = [launcher.entrypoint, *config_args, *extra_args]
            return ["cmd.exe", "/d", "/c", subprocess.list2cmdline(batch_args)]

        raise RuntimeError(f"Unsupported Wan2GP launcher type: {launcher.kind}")

    def _build_config_cli_args(self, root: Path) -> list[str]:
        config_path = self._resolve_config_path(root)
        default_config_path = (root / "wgp_config.json").resolve()
        if config_path.name != "wgp_config.json":
            raise RuntimeError(
                "Wan2GP config_path must point to a file named 'wgp_config.json'."
            )
        if config_path == default_config_path:
            return []
        config_path.parent.mkdir(parents=True, exist_ok=True)
        return ["--config", str(config_path.parent)]

    def _cli_args_for_python_launcher(self) -> list[str]:
        return [str(arg) for arg in get_settings().wangp.cli_args]

    def _normalize_task_settings(self, task_settings: dict[str, Any]) -> dict[str, Any]:
        normalized = json.loads(json.dumps(task_settings))
        force_fps = normalized.get("force_fps")
        if isinstance(force_fps, (int, float)) and not isinstance(force_fps, bool):
            normalized["force_fps"] = str(int(force_fps))
        return normalized

    def _run_command(
        self,
        command: list[str],
        *,
        cwd: Path,
        idle_timeout: int = _SUBPROCESS_IDLE_TIMEOUT,
        progress_callback: ProgressCallback | None = None,
        on_line: Callable[[str], None] | None = None,
        on_poll: Callable[[], None] | None = None,
    ) -> tuple[int, list[str]]:
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        output_tail: list[str] = []
        last_output = threading.Event()
        timed_out = False

        process = subprocess.Popen(
            command,
            cwd=str(cwd),
            env={**os.environ, "PYTHONUTF8": "1", "PYTHONUNBUFFERED": "1",
                 "GRADIO_ANALYTICS_ENABLED": "False", "HF_HUB_OFFLINE": "1",
                 "TRANSFORMERS_OFFLINE": "1"},
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
            creationflags=creationflags,
        )
        tie(process)

        def _watchdog() -> None:
            nonlocal timed_out
            while process.poll() is None:
                if not last_output.wait(timeout=idle_timeout):
                    timed_out = True
                    logger.error(
                        "Wan2GP process idle for %ds — killing PID %d",
                        idle_timeout,
                        process.pid,
                    )
                    _kill_tree(process)
                    return
                last_output.clear()

        watchdog = threading.Thread(target=_watchdog, daemon=True)
        watchdog.start()

        # Model loading can be silent for a while. Poll separately so cancel stays prompt.
        stopped: list[BaseException] = []

        def _poll() -> None:
            while process.poll() is None:
                time.sleep(1)
                try:
                    on_poll()
                except BaseException as exc:  # noqa: BLE001
                    stopped.append(exc)
                    _kill_tree(process)
                    return

        if on_poll is not None:
            threading.Thread(target=_poll, daemon=True).start()

        assert process.stdout is not None
        for raw_line in process.stdout:
            last_output.set()
            line = raw_line.rstrip()
            if not line:
                continue
            logger.debug("[Wan2GP] %s", line)
            output_tail.append(line)
            if len(output_tail) > _CLI_OUTPUT_TAIL_LINES:
                output_tail.pop(0)

            if on_line is not None:
                try:
                    on_line(line)
                except BaseException:
                    _kill_tree(process)
                    raise

            if progress_callback is not None:
                parsed = _parse_progress_line(line)
                if parsed is not None:
                    step, total = parsed
                    try:
                        progress_callback(step, total, line)
                    except Exception:
                        pass

        returncode = process.wait()
        last_output.set()
        watchdog.join(timeout=5)

        if stopped:
            raise stopped[0]
        if timed_out:
            logger.warning("Wan2GP process was killed due to idle timeout")
            return -9, output_tail

        return returncode, output_tail

    def _snapshot_files(self, root: Path) -> set[str]:
        return {
            str(path.resolve())
            for path in root.rglob("*")
            if path.is_file()
        }

    def _find_new_output_files(self, output_dir: Path, before_files: set[str]) -> list[str]:
        ignored = {
            str((output_dir / "_wangp" / _JOB_SETTINGS_FILENAME).resolve()),
        }
        discovered = []
        for path in output_dir.rglob("*"):
            if not path.is_file():
                continue
            resolved = str(path.resolve())
            if resolved in ignored or resolved in before_files:
                continue
            discovered.append(resolved)
        return sorted(discovered)

    def _format_command_error(self, output_tail: list[str], fallback: str) -> str:
        if not output_tail:
            return fallback
        summary = " | ".join(output_tail[-8:])
        return summary if summary else fallback

    def _is_headless_ready(self, root: Path | None) -> bool:
        return (
            root is not None
            and self._headless_ready_root == root
            and self._headless_ready_timestamp > 0
        )

    def _extract_primary_choice_groups(self, model_def: dict[str, Any]) -> list[list[str]]:
        modules = model_def.get("modules")
        if isinstance(modules, list) and modules:
            groups: list[list[str]] = []
            for group in modules:
                if isinstance(group, list):
                    filenames = [self._filename_from_url(item) for item in group if self._filename_from_url(item)]
                    if filenames:
                        groups.append(sorted(set(filenames)))
            if groups:
                return groups

        urls = model_def.get("URLs")
        if isinstance(urls, str):
            return [[self._filename_from_url(urls)]] if self._filename_from_url(urls) else []
        if isinstance(urls, list):
            filenames = [self._filename_from_url(item) for item in urls if self._filename_from_url(item)]
            return [sorted(set(filenames))] if filenames else []
        return []

    def _extract_auxiliary_required_files(
        self,
        root: Path,
        family: str,
        architecture: str,
        model_def: dict[str, Any],
    ) -> list[str]:
        module_name = _HANDLER_MODULES.get(family)
        if not module_name:
            return []

        try:
            root_str = str(root)
            if root_str not in sys.path:
                sys.path.insert(0, root_str)
            importlib.invalidate_caches()
            with _pushd(root):
                handler_module = importlib.import_module(module_name)
        except Exception as exc:
            logger.debug("Could not import Wan2GP handler %s: %s", module_name, exc)
            return []

        handler = getattr(handler_module, "family_handler", None)
        if handler is None or not hasattr(handler, "query_model_files"):
            return []

        try:
            download_defs = handler.query_model_files(lambda _: [], architecture, model_def)
        except Exception as exc:
            logger.debug("Wan2GP handler query_model_files failed for %s: %s", architecture, exc)
            return []

        filenames: list[str] = []
        for download_def in download_defs or []:
            for file_group in download_def.get("fileList", []) or []:
                if isinstance(file_group, list):
                    filenames.extend(str(item) for item in file_group if item)
                elif file_group:
                    filenames.append(str(file_group))
        return sorted(set(filenames))

    @staticmethod
    def _locate_file_in_index(file_index: dict[str, list[str]], filename: str) -> str | None:
        matches = file_index.get(filename.lower(), [])
        return matches[0] if matches else None

    @staticmethod
    def _filename_from_url(value: Any) -> str:
        text = str(value or "").strip()
        if not text:
            return ""
        text = text.split("?", 1)[0].rstrip("/")
        return Path(text).name

    @staticmethod
    def _infer_family(architecture: str) -> str:
        if architecture.startswith("z_image"):
            return "z_image"
        if architecture.startswith("ltx2"):
            return "ltx2"
        if architecture.startswith("qwen"):
            return "qwen"
        if architecture.startswith("flux2") or architecture.startswith("pi_flux2"):
            return "flux2"
        return architecture.split("_", 1)[0]

    @staticmethod
    def _infer_usage(family: str) -> str:
        if family in {"z_image", "qwen", "flux", "flux2"}:
            return "image"
        return "video"


def _without_flag(command: list[str], flag: str) -> list[str]:
    """The saved options may hold the same flag. Two values would rely on the last one winning."""
    out: list[str] = []
    skip = False
    for part in command:
        if skip:
            skip = False
        elif part == flag:
            skip = True
        elif not part.startswith(flag + "="):
            out.append(part)
    return out


def _kill_tree(process: subprocess.Popen) -> None:
    """Stop an engine process this service started, including the interpreter behind a venv launcher."""
    import psutil

    try:
        family = [*psutil.Process(process.pid).children(recursive=True), psutil.Process(process.pid)]
    except psutil.Error:
        return
    for member in family:
        try:
            member.kill()
        except psutil.Error:
            pass


@contextmanager
def _pushd(path: Path):
    previous = Path.cwd()
    os.chdir(path)
    try:
        yield
    finally:
        os.chdir(previous)


_service: WanGPService | None = None


def get_wangp_service() -> WanGPService:
    global _service
    if _service is None:
        _service = WanGPService()
    return _service
