from __future__ import annotations

import asyncio
import importlib.util
import logging
import shutil
import subprocess
from dataclasses import dataclass, field
from enum import StrEnum

import httpx

from video_forge.config import get_settings
from video_forge.services.wangp_service import get_wangp_service

logger = logging.getLogger(__name__)


class DepStatus(StrEnum):
    OK = "ok"
    MISSING = "missing"
    FOUND_STOPPED = "found_stopped"
    LAUNCHING = "launching"
    RUNNING = "running"
    ERROR = "error"
    UNKNOWN = "unknown"
    UNRESOLVED = "unresolved"


@dataclass
class DependencyInfo:
    name: str
    status: DepStatus = DepStatus.UNKNOWN
    path: str = ""
    version: str = ""
    detail: str = ""
    extras: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "status": self.status.value,
            "path": self.path,
            "version": self.version,
            "detail": self.detail,
            "extras": self.extras,
        }


class DependencyManager:
    """Detects and reports on external dependencies required by VideoForge."""

    def __init__(self):
        pass

    async def check_all(self) -> dict[str, DependencyInfo]:
        results = await asyncio.gather(
            self.check_ffmpeg(),
            self.check_wangp(),
            self.check_codex_auth(),
            self.check_wan_models(),
            self.check_ltx_models(),
            return_exceptions=True,
        )
        names = ["ffmpeg", "wangp", "codex_auth", "wan_models", "ltx_models"]
        out: dict[str, DependencyInfo] = {}
        for name, result in zip(names, results):
            if isinstance(result, Exception):
                out[name] = DependencyInfo(name=name, status=DepStatus.ERROR, detail=str(result))
            else:
                out[name] = result

        return out

    async def check_ffmpeg(self) -> DependencyInfo:
        ffmpeg_path = shutil.which("ffmpeg")
        ffprobe_path = shutil.which("ffprobe")
        if not ffmpeg_path:
            return DependencyInfo(
                name="ffmpeg",
                status=DepStatus.MISSING,
                detail="FFmpeg not found on PATH. Required for muxing, audio extraction, and review.",
            )

        version = ""
        try:
            result = await asyncio.to_thread(
                subprocess.run,
                [ffmpeg_path, "-version"],
                capture_output=True,
                text=True,
                timeout=10,
            )
            version = result.stdout.split("\n")[0].strip()
        except Exception as exc:
            logger.warning("Could not determine FFmpeg version: %s", exc)

        return DependencyInfo(
            name="ffmpeg",
            status=DepStatus.OK,
            path=ffmpeg_path,
            version=version,
            detail="ffprobe also found" if ffprobe_path else "ffprobe missing (some checks may be limited)",
            extras={"ffprobe_path": ffprobe_path or ""},
        )

    async def check_ollama(self) -> DependencyInfo:
        ollama_path = shutil.which("ollama")
        try:
            async with httpx.AsyncClient(timeout=5) as client:
                resp = await client.get("http://localhost:11434/api/tags")
                if resp.status_code == 200:
                    data = resp.json()
                    models = [m.get("name", "") for m in data.get("models", [])]
                    return DependencyInfo(
                        name="ollama",
                        status=DepStatus.RUNNING,
                        path=ollama_path or "",
                        detail=f"{len(models)} model(s) available",
                        extras={"models": models},
                    )
        except (httpx.ConnectError, httpx.TimeoutException):
            pass
        except Exception as exc:
            logger.debug("Ollama check error: %s", exc)

        if ollama_path:
            return DependencyInfo(
                name="ollama",
                status=DepStatus.FOUND_STOPPED,
                path=ollama_path,
                detail="Ollama is installed but not running. Start it with: ollama serve",
            )
        return DependencyInfo(
            name="ollama",
            status=DepStatus.MISSING,
            detail="Ollama not found. Install from https://ollama.com",
        )

    async def check_wangp(self) -> DependencyInfo:
        service = get_wangp_service()
        status = service.get_status()

        if not status["available"]:
            return DependencyInfo(
                name="wangp",
                status=DepStatus.MISSING,
                detail="Wan2GP not detected. Point setup to your Wan2GP install folder.",
                extras=status,
            )

        return DependencyInfo(
            name="wangp",
            status=DepStatus.RUNNING if status["running"] else DepStatus.FOUND_STOPPED,
            path=str(status["install_path"]),
            detail=str(status["detail"]),
            extras=status,
        )

    async def check_wan_models(self) -> DependencyInfo:
        settings = get_settings()
        service = get_wangp_service()
        if not service.get_status()["available"]:
            return DependencyInfo(
                name="wan_models",
                status=DepStatus.UNRESOLVED,
                detail="Wan2GP is not available, so the image model inventory could not be checked.",
            )

        model = service.get_model_status(settings.wangp.image_model_type)
        if model is None:
            return DependencyInfo(
                name="wan_models",
                status=DepStatus.MISSING,
                detail=f"Configured Wan2GP image model '{settings.wangp.image_model_type}' was not found.",
            )
        if model["installed"]:
            return DependencyInfo(
                name="wan_models",
                status=DepStatus.OK,
                detail=f"{model['label']} is installed and ready",
                extras=model,
            )

        return DependencyInfo(
            name="wan_models",
            status=DepStatus.MISSING,
            detail=(
                f"{model['label']} is not fully downloaded yet. Missing: "
                + ", ".join(model["missing_requirements"][:6])
            ),
            extras=model,
        )

    async def check_ltx_models(self) -> DependencyInfo:
        settings = get_settings()
        service = get_wangp_service()
        if not service.get_status()["available"]:
            return DependencyInfo(
                name="ltx_models",
                status=DepStatus.UNRESOLVED,
                detail="Wan2GP is not available, so the video model inventory could not be checked.",
            )

        model = service.get_model_status(settings.wangp.video_model_type)
        if model is None:
            return DependencyInfo(
                name="ltx_models",
                status=DepStatus.MISSING,
                detail=f"Configured Wan2GP video model '{settings.wangp.video_model_type}' was not found.",
            )
        if model["installed"]:
            return DependencyInfo(
                name="ltx_models",
                status=DepStatus.OK,
                detail=f"{model['label']} is installed and ready",
                extras=model,
            )

        return DependencyInfo(
            name="ltx_models",
            status=DepStatus.MISSING,
            detail=(
                f"{model['label']} is not fully downloaded yet. Missing: "
                + ", ".join(model["missing_requirements"][:6])
            ),
            extras=model,
        )

    async def check_codex_auth(self) -> DependencyInfo:
        pkg_installed = importlib.util.find_spec("codex_auth") is not None
        if not pkg_installed:
            return DependencyInfo(
                name="codex_auth",
                status=DepStatus.MISSING,
                detail="codex-auth package not installed. Run: pip install codex-auth",
            )

        from video_forge.providers.llm.codex_provider import CODEX_AUTH_PATH, CodexProvider

        if CodexProvider.is_authenticated():
            return DependencyInfo(
                name="codex_auth",
                status=DepStatus.OK,
                path=str(CODEX_AUTH_PATH),
                detail="Authenticated with ChatGPT subscription",
            )

        return DependencyInfo(
            name="codex_auth",
            status=DepStatus.FOUND_STOPPED,
            detail="codex-auth installed but not authenticated. Log in from Settings.",
        )


_manager: DependencyManager | None = None


def get_dependency_manager() -> DependencyManager:
    global _manager
    if _manager is None:
        _manager = DependencyManager()
    return _manager
