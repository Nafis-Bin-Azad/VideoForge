from __future__ import annotations

import asyncio
import logging
import subprocess
from typing import Optional

import psutil

logger = logging.getLogger("hardware_monitor")

_monitor_task: Optional[asyncio.Task] = None
_active_job_id: Optional[str] = None
_INTERVAL_SECONDS = 1.0


def _query_nvidia_smi() -> tuple[float, float, float, float]:
    """Return (gpu_util%, vram_used_gb, vram_total_gb, temp_c) from nvidia-smi."""
    try:
        result = subprocess.run(
            [
                "nvidia-smi",
                "--query-gpu=utilization.gpu,memory.used,memory.total,temperature.gpu",
                "--format=csv,noheader,nounits",
            ],
            capture_output=True, text=True, timeout=5,
        )
        if result.returncode != 0:
            return 0.0, 0.0, 0.0, 0.0
        parts = result.stdout.strip().split(",")
        if len(parts) < 4:
            return 0.0, 0.0, 0.0, 0.0
        gpu_util = float(parts[0].strip())
        vram_used = float(parts[1].strip()) / 1024.0
        vram_total = float(parts[2].strip()) / 1024.0
        temp = float(parts[3].strip())
        return gpu_util, vram_used, vram_total, temp
    except Exception:
        return 0.0, 0.0, 0.0, 0.0


async def _monitor_loop(job_id: str) -> None:
    from video_forge.jobs.event_bus import get_event_bus
    bus = get_event_bus()
    while True:
        try:
            cpu_pct = psutil.cpu_percent(interval=None)
            mem = psutil.virtual_memory()
            ram_used_gb = mem.used / (1024 ** 3)
            ram_total_gb = mem.total / (1024 ** 3)

            gpu_util, vram_used, vram_total, gpu_temp = await asyncio.get_event_loop().run_in_executor(
                None, _query_nvidia_smi,
            )

            # Log to file only (console output suppressed — stats appear in the UI instead).
            logger.info(
                "job=%s | cpu=%.1f%% | ram=%.1f/%.1f GB | gpu=%.0f%% | vram=%.1f/%.1f GB | temp=%.0f°C",
                job_id, cpu_pct, ram_used_gb, ram_total_gb,
                gpu_util, vram_used, vram_total, gpu_temp,
            )

            # Push live stats to the frontend via the WebSocket event bus.
            await bus.emit_hardware_stats(
                job_id,
                cpu_pct=cpu_pct,
                ram_used_gb=ram_used_gb,
                ram_total_gb=ram_total_gb,
                gpu_util=gpu_util,
                vram_used_gb=vram_used,
                vram_total_gb=vram_total,
                gpu_temp=gpu_temp,
            )
        except Exception as exc:
            logger.warning("HW monitor tick error: %s", exc)

        await asyncio.sleep(_INTERVAL_SECONDS)


async def start_monitoring(job_id: str) -> None:
    global _monitor_task, _active_job_id
    await stop_monitoring()
    _active_job_id = job_id
    _monitor_task = asyncio.create_task(_monitor_loop(job_id))
    logger.info("Hardware monitoring STARTED for job %s", job_id)


async def stop_monitoring() -> None:
    global _monitor_task, _active_job_id
    if _monitor_task is not None:
        _monitor_task.cancel()
        try:
            await _monitor_task
        except asyncio.CancelledError:
            pass
        _monitor_task = None
    if _active_job_id:
        logger.info("Hardware monitoring STOPPED for job %s", _active_job_id)
        _active_job_id = None
