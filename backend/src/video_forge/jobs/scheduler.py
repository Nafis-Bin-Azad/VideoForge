from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta
from typing import Any, Callable, Coroutine

logger = logging.getLogger(__name__)


class ScheduledTask:
    def __init__(
        self,
        name: str,
        coro_factory: Callable[[], Coroutine],
        interval_seconds: float | None = None,
        cron_expression: str | None = None,
    ):
        self.name = name
        self.coro_factory = coro_factory
        self.interval_seconds = interval_seconds
        self.cron_expression = cron_expression
        self.last_run: datetime | None = None
        self.next_run: datetime | None = None
        self.run_count: int = 0
        self.last_error: str | None = None
        self.enabled: bool = True


class JobScheduler:
    """Simple interval-based scheduler for recurring tasks (nightly runs, folder watches, etc.)."""

    def __init__(self):
        self._tasks: dict[str, ScheduledTask] = {}
        self._running = False

    def register_task(self, task: ScheduledTask) -> None:
        self._tasks[task.name] = task
        if task.interval_seconds:
            task.next_run = datetime.utcnow() + timedelta(seconds=task.interval_seconds)
        logger.info("Registered scheduled task: %s (interval=%ss)", task.name, task.interval_seconds)

    async def start(self) -> None:
        self._running = True
        logger.info("Scheduler started with %d tasks", len(self._tasks))
        while self._running:
            now = datetime.utcnow()
            for task in self._tasks.values():
                if not task.enabled or task.next_run is None or now < task.next_run:
                    continue
                await self._run_task(task)
            await asyncio.sleep(10)

    def stop(self) -> None:
        self._running = False
        logger.info("Scheduler stopped")

    async def run_task_now(self, name: str) -> dict[str, Any]:
        task = self._tasks.get(name)
        if task is None:
            return {"error": f"Task '{name}' not found"}
        return await self._run_task(task)

    async def _run_task(self, task: ScheduledTask) -> dict[str, Any]:
        logger.info("Running scheduled task: %s", task.name)
        task.last_run = datetime.utcnow()
        task.run_count += 1

        try:
            await task.coro_factory()
            task.last_error = None
            result = {"task": task.name, "status": "completed", "run_count": task.run_count}
        except Exception as e:
            task.last_error = str(e)
            logger.error("Scheduled task %s failed: %s", task.name, e)
            result = {"task": task.name, "status": "failed", "error": str(e)}

        if task.interval_seconds:
            task.next_run = datetime.utcnow() + timedelta(seconds=task.interval_seconds)

        return result

    def list_tasks(self) -> list[dict[str, Any]]:
        return [
            {
                "name": t.name,
                "enabled": t.enabled,
                "interval_seconds": t.interval_seconds,
                "last_run": t.last_run.isoformat() if t.last_run else None,
                "next_run": t.next_run.isoformat() if t.next_run else None,
                "run_count": t.run_count,
                "last_error": t.last_error,
            }
            for t in self._tasks.values()
        ]
