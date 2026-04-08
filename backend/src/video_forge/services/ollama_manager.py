from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass, field

import httpx

logger = logging.getLogger(__name__)

OLLAMA_BASE = "http://localhost:11434"

RECOMMENDED_MODELS = [
    {
        "id": "qwen3:14b",
        "label": "Qwen3 14B (recommended)",
        "size_gb": 9.3,
        "vram_gb": 12,
        "tier": "balanced",
        "best_for": ["writer", "planner", "critic", "judge", "research"],
        "description": "Qwen3-14B with Q4_K_M quantization. Excels at creative writing, role-playing, "
                       "and instruction following. Supports thinking/non-thinking modes. Fits in 16 GB VRAM.",
    },
    {
        "id": "qwen3:8b",
        "label": "Qwen3 8B (fast)",
        "size_gb": 5.2,
        "vram_gb": 7,
        "tier": "fast",
        "best_for": ["summarizer", "metadata", "prompt improvement"],
        "description": "Smaller Qwen3 variant for quick tasks. Good balance of speed and quality.",
    },
    {
        "id": "gemma3:12b",
        "label": "Gemma 3 12B",
        "size_gb": 8.1,
        "vram_gb": 10,
        "tier": "balanced",
        "best_for": ["writer", "critic", "prompt improvement"],
        "description": "Google's 12B model with strong creative writing. Fits in 16 GB VRAM.",
    },
    {
        "id": "llama3.1:8b",
        "label": "Llama 3.1 8B (legacy)",
        "size_gb": 4.7,
        "vram_gb": 6,
        "tier": "fast",
        "best_for": ["summarizer", "metadata"],
        "description": "Fast 8B model for lightweight tasks. Use Qwen3 for better quality.",
    },
]

DEFAULT_FAST_MODEL = "qwen3:8b"
DEFAULT_QUALITY_MODEL = "qwen3:14b"


@dataclass
class OllamaModelInfo:
    name: str
    size_bytes: int = 0
    modified_at: str = ""
    digest: str = ""
    details: dict = field(default_factory=dict)

    @property
    def size_gb(self) -> float:
        return round(self.size_bytes / (1024 ** 3), 1)

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "size_bytes": self.size_bytes,
            "size_gb": self.size_gb,
            "modified_at": self.modified_at,
            "digest": self.digest,
            "details": self.details,
        }


class OllamaManager:
    """Manages Ollama models: list, pull, delete, and lifecycle control."""

    def __init__(self, host: str = OLLAMA_BASE, idle_timeout_seconds: int = 300):
        self.host = host
        self.idle_timeout_seconds = idle_timeout_seconds
        self._last_use: float = 0
        self._idle_task: asyncio.Task | None = None

    async def is_running(self) -> bool:
        try:
            async with httpx.AsyncClient(timeout=5) as client:
                resp = await client.get(f"{self.host}/api/tags")
                return resp.status_code == 200
        except Exception as exc:
            logger.debug("Ollama not reachable: %s", exc)
            return False

    async def list_models(self) -> list[OllamaModelInfo]:
        async with httpx.AsyncClient(timeout=10) as client:
            resp = await client.get(f"{self.host}/api/tags")
            resp.raise_for_status()
            data = resp.json()
            return [
                OllamaModelInfo(
                    name=m.get("name", ""),
                    size_bytes=m.get("size", 0),
                    modified_at=m.get("modified_at", ""),
                    digest=m.get("digest", ""),
                    details=m.get("details", {}),
                )
                for m in data.get("models", [])
            ]

    async def pull_model(self, model_name: str) -> AsyncPullStream:
        return AsyncPullStream(self.host, model_name)

    async def pull_model_blocking(self, model_name: str) -> bool:
        logger.info("Pulling Ollama model: %s", model_name)
        try:
            async with httpx.AsyncClient(timeout=600) as client:
                resp = await client.post(
                    f"{self.host}/api/pull",
                    json={"name": model_name, "stream": False},
                    timeout=600,
                )
                resp.raise_for_status()
                logger.info("Successfully pulled model: %s", model_name)
                return True
        except Exception as exc:
            logger.error("Failed to pull model %s: %s", model_name, exc)
            return False

    async def delete_model(self, model_name: str) -> bool:
        try:
            async with httpx.AsyncClient(timeout=30) as client:
                resp = await client.request(
                    "DELETE",
                    f"{self.host}/api/delete",
                    json={"name": model_name},
                )
                return resp.status_code == 200
        except Exception as exc:
            logger.error("Failed to delete model %s: %s", model_name, exc)
            return False

    async def model_exists(self, model_name: str) -> bool:
        models = await self.list_models()
        base_name = model_name.split(":")[0]
        for m in models:
            if m.name == model_name or m.name.startswith(base_name):
                return True
        return False

    async def ensure_model(self, model_name: str) -> bool:
        if await self.model_exists(model_name):
            return True
        return await self.pull_model_blocking(model_name)

    async def loaded_models(self) -> list[dict]:
        try:
            async with httpx.AsyncClient(timeout=10) as client:
                resp = await client.get(f"{self.host}/api/ps")
                if resp.status_code == 200:
                    data = resp.json()
                    return data.get("models", [])
        except Exception as exc:
            logger.warning("Failed to list loaded Ollama models: %s", exc)
        return []

    async def unload_all(self) -> None:
        loaded = await self.loaded_models()
        for m in loaded:
            name = m.get("name", "")
            if name:
                await self._unload_model(name)

    async def _unload_model(self, model_name: str) -> None:
        try:
            async with httpx.AsyncClient(timeout=30) as client:
                await client.post(
                    f"{self.host}/api/generate",
                    json={"model": model_name, "keep_alive": 0},
                )
                logger.info("Unloaded Ollama model: %s", model_name)
        except Exception as exc:
            logger.debug("Failed to unload model %s: %s", model_name, exc)

    def mark_used(self) -> None:
        self._last_use = time.time()

    async def maybe_unload_idle(self) -> bool:
        if self.idle_timeout_seconds <= 0:
            return False
        if self._last_use == 0:
            return False
        elapsed = time.time() - self._last_use
        if elapsed >= self.idle_timeout_seconds:
            logger.info("Ollama idle for %.0fs, unloading models to free VRAM", elapsed)
            await self.unload_all()
            self._last_use = 0
            return True
        return False

    def start_idle_watcher(self) -> None:
        if self._idle_task is not None:
            return

        async def _watch():
            while True:
                await asyncio.sleep(60)
                await self.maybe_unload_idle()

        self._idle_task = asyncio.create_task(_watch())

    def stop_idle_watcher(self) -> None:
        if self._idle_task:
            self._idle_task.cancel()
            self._idle_task = None

    @staticmethod
    def get_recommended_models(vram_gb: int = 16, ram_gb: int = 64) -> list[dict]:
        suitable = []
        for m in RECOMMENDED_MODELS:
            fits_vram = m["vram_gb"] <= vram_gb
            fits_offload = m["size_gb"] <= ram_gb * 0.6
            if fits_vram or fits_offload:
                rec = dict(m)
                rec["fits_vram"] = fits_vram
                rec["needs_offload"] = not fits_vram and fits_offload
                suitable.append(rec)
        return suitable


class AsyncPullStream:
    """Wraps the Ollama pull endpoint with streaming progress."""

    def __init__(self, host: str, model_name: str):
        self.host = host
        self.model_name = model_name
        self._client: httpx.AsyncClient | None = None
        self._response = None

    async def __aenter__(self):
        self._client = httpx.AsyncClient(timeout=None)
        self._response = await self._client.stream(
            "POST",
            f"{self.host}/api/pull",
            json={"name": self.model_name, "stream": True},
        )
        await self._response.__aenter__()
        return self

    async def __aexit__(self, *args):
        if self._response:
            await self._response.__aexit__(*args)
        if self._client:
            await self._client.aclose()

    async def __aiter__(self):
        import json as _json
        async for line in self._response.aiter_lines():
            if line.strip():
                try:
                    yield _json.loads(line)
                except _json.JSONDecodeError:
                    logger.debug("Skipping unparseable Ollama stream line: %s", line[:100])


_ollama_manager: OllamaManager | None = None


def get_ollama_manager() -> OllamaManager:
    global _ollama_manager
    if _ollama_manager is None:
        _ollama_manager = OllamaManager()
    return _ollama_manager
