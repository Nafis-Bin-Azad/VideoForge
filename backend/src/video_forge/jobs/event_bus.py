from __future__ import annotations

import asyncio
import json
import logging
import time
from dataclasses import dataclass, field
from typing import Any

logger = logging.getLogger(__name__)


@dataclass
class PipelineEvent:
    job_id: str
    event_type: str
    timestamp: float = field(default_factory=time.time)
    data: dict[str, Any] = field(default_factory=dict)

    def to_json(self) -> str:
        return json.dumps({
            "job_id": self.job_id,
            "type": self.event_type,
            "timestamp": self.timestamp,
            "data": self.data,
        })


class EventBus:
    """Lightweight pub/sub for pipeline events, keyed by job_id."""

    def __init__(self) -> None:
        self._subscribers: dict[str, list[asyncio.Queue[PipelineEvent]]] = {}
        self._lock = asyncio.Lock()

    async def subscribe(self, job_id: str) -> asyncio.Queue[PipelineEvent]:
        queue: asyncio.Queue[PipelineEvent] = asyncio.Queue(maxsize=500)
        async with self._lock:
            self._subscribers.setdefault(job_id, []).append(queue)
        return queue

    async def unsubscribe(self, job_id: str, queue: asyncio.Queue[PipelineEvent]) -> None:
        async with self._lock:
            queues = self._subscribers.get(job_id, [])
            if queue in queues:
                queues.remove(queue)
            if not queues:
                self._subscribers.pop(job_id, None)

    async def emit(self, event: PipelineEvent) -> None:
        async with self._lock:
            queues = list(self._subscribers.get(event.job_id, []))
        for queue in queues:
            try:
                queue.put_nowait(event)
            except asyncio.QueueFull:
                try:
                    queue.get_nowait()
                    queue.put_nowait(event)
                except (asyncio.QueueEmpty, asyncio.QueueFull):
                    pass

    def emit_sync(self, event: PipelineEvent) -> None:
        """Non-async emit for contexts where the loop is available but caller is sync."""
        try:
            loop = asyncio.get_running_loop()
            loop.call_soon_threadsafe(asyncio.ensure_future, self.emit(event))
        except RuntimeError:
            pass

    async def emit_stage_started(self, job_id: str, stage: str) -> None:
        await self.emit(PipelineEvent(
            job_id=job_id,
            event_type="stage_started",
            data={"stage": stage},
        ))

    async def emit_stage_completed(
        self, job_id: str, stage: str, *, outputs_summary: str = "", artifacts: list[dict] | None = None,
    ) -> None:
        await self.emit(PipelineEvent(
            job_id=job_id,
            event_type="stage_completed",
            data={"stage": stage, "summary": outputs_summary, "artifacts": artifacts or []},
        ))

    async def emit_stage_failed(self, job_id: str, stage: str, error: str) -> None:
        await self.emit(PipelineEvent(
            job_id=job_id,
            event_type="stage_failed",
            data={"stage": stage, "error": error},
        ))

    async def emit_progress(
        self, job_id: str, progress: float, *, stage: str = "", detail: str = "",
    ) -> None:
        await self.emit(PipelineEvent(
            job_id=job_id,
            event_type="progress",
            data={"progress": round(progress, 3), "stage": stage, "detail": detail},
        ))

    async def emit_artifact(
        self, job_id: str, artifact_type: str, path: str, *, name: str = "", role: str = "",
    ) -> None:
        await self.emit(PipelineEvent(
            job_id=job_id,
            event_type="artifact_created",
            data={"artifact_type": artifact_type, "path": path, "name": name, "role": role},
        ))

    async def emit_clip_completed(
        self, job_id: str, clip_id: str, video_path: str, *, last_frame_path: str = "",
    ) -> None:
        await self.emit(PipelineEvent(
            job_id=job_id,
            event_type="clip_completed",
            data={"clip_id": clip_id, "video_path": video_path, "last_frame_path": last_frame_path},
        ))

    async def emit_video_progress(
        self, job_id: str, clip_id: str, step: int, total_steps: int, percentage: float,
    ) -> None:
        await self.emit(PipelineEvent(
            job_id=job_id,
            event_type="video_progress",
            data={"clip_id": clip_id, "step": step, "total_steps": total_steps, "percentage": round(percentage, 1)},
        ))

    async def emit_hardware_stats(
        self,
        job_id: str,
        *,
        cpu_pct: float,
        ram_used_gb: float,
        ram_total_gb: float,
        gpu_util: float,
        vram_used_gb: float,
        vram_total_gb: float,
        gpu_temp: float,
    ) -> None:
        await self.emit(PipelineEvent(
            job_id=job_id,
            event_type="hardware_stats",
            data={
                "cpu_pct": round(cpu_pct, 1),
                "ram_used_gb": round(ram_used_gb, 2),
                "ram_total_gb": round(ram_total_gb, 2),
                "gpu_util": round(gpu_util, 1),
                "vram_used_gb": round(vram_used_gb, 2),
                "vram_total_gb": round(vram_total_gb, 2),
                "gpu_temp": round(gpu_temp, 1),
            },
        ))

    async def emit_text_generating(self, job_id: str, partial_text: str) -> None:
        await self.emit(PipelineEvent(
            job_id=job_id,
            event_type="text_generating",
            data={"text": partial_text},
        ))

    async def emit_llm_generation(
        self,
        job_id: str,
        *,
        role: str,
        model: str,
        provider: str,
        system_prompt: str,
        input_messages: list[dict[str, str]],
        output: str,
        fallback_used: bool = False,
        usage: dict[str, int] | None = None,
    ) -> None:
        await self.emit(PipelineEvent(
            job_id=job_id,
            event_type="llm_generation",
            data={
                "role": role,
                "model": model,
                "provider": provider,
                "system_prompt": system_prompt,
                "input_messages": input_messages,
                "output": output,
                "fallback_used": fallback_used,
                "usage": usage or {},
            },
        ))


_event_bus: EventBus | None = None


def get_event_bus() -> EventBus:
    global _event_bus
    if _event_bus is None:
        _event_bus = EventBus()
    return _event_bus
