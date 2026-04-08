from __future__ import annotations

import asyncio
import logging
import time
from datetime import datetime
from typing import Any

from video_forge.core.enums import JobStage, JobStatus
from video_forge.core.schemas.job import JobDetail, JobStageResult, JobUpdate
from video_forge.database import get_db_session
from video_forge.jobs.event_bus import get_event_bus
from video_forge.jobs.manager import JobManager

logger = logging.getLogger(__name__)

# Per-stage wall-clock timeouts (seconds).  If a stage exceeds its timeout the
# executor treats it as a failure so the pipeline never hangs.
STAGE_TIMEOUTS: dict[str, float] = {
    "scene_planning": 180,
    "scene_expansion": 180,
    "character_generation": 300,
    "prompt_compilation": 120,
    "still_generation": 600,
    "video_generation": 900,
    "video_verification": 120,
    "subtitle_generation": 120,
    "muxing": 300,
    "qc": 120,
    "finalization": 120,
    "reporting": 120,
    "trend_collection": 120,
    "trend_enrichment": 120,
    "idea_generation": 180,
    "story_judging": 120,
    "concept_selection": 120,
    "lora_training": 3600,
}
DEFAULT_STAGE_TIMEOUT: float = 300


class JobExecutor:
    """Stage-based job execution engine that processes jobs through their pipeline stages."""

    def __init__(self):
        self.job_manager = JobManager()
        self._stage_handlers: dict[str, Any] = {}

    def register_handler(self, stage: JobStage, handler) -> None:
        self._stage_handlers[stage.value] = handler

    async def execute_job(self, job_id: str, *, resume: bool = False) -> JobDetail | None:
        from video_forge.services.hardware_monitor import start_monitoring, stop_monitoring

        job_start = time.time()

        async with get_db_session() as session:
            job = await self.job_manager.get_job(session, job_id)
            if job is None:
                logger.error("Job not found: %s", job_id)
                return None

            await self.job_manager.update_job(
                session, job_id, JobUpdate(status=JobStatus.RUNNING)
            )

        async with get_db_session() as session:
            job = await self.job_manager.get_job(session, job_id)
            if job is None:
                return None

        if resume:
            try:
                from video_forge.jobs.handlers import rehydrate_job_context

                await rehydrate_job_context(job_id, job)
            except Exception as exc:
                logger.warning("Resume context rehydration failed for %s: %s", job_id, exc, exc_info=True)

        params = job.parameters or {}
        logger.info(
            "=== JOB START === id=%s type=%s concept=%r backend=%s resolution=%s length=%s params_keys=%s",
            job_id, job.job_type,
            str(params.get("concept", ""))[:200],
            params.get("backend", "?"),
            params.get("resolution", "?"),
            params.get("video_length", "?"),
            list(params.keys()),
        )

        await start_monitoring(job_id)

        all_stages = self._get_stages_for_job(job)
        if resume:
            completed = {sr.stage for sr in job.stages if sr.status == JobStatus.COMPLETED}
            stages = [s for s in all_stages if s not in completed]
        else:
            stages = all_stages

        if not stages:
            await stop_monitoring()
            async with get_db_session() as session:
                await self.job_manager.update_job(
                    session, job_id,
                    JobUpdate(status=JobStatus.COMPLETED, progress=1.0),
                )
                return await self.job_manager.get_job(session, job_id)

        total = len(all_stages)
        max_stage_retries = 4
        logger.info("Pipeline has %d stages: %s", total, [s.value for s in all_stages])

        bus = get_event_bus()
        try:
            for stage_idx, stage in enumerate(stages):
                # Cooperative cancellation: check DB status before each stage so
                # a cancel request issued mid-pipeline is honoured promptly.
                async with get_db_session() as session:
                    current_job = await self.job_manager.get_job(session, job_id)
                    if current_job and current_job.status.value == JobStatus.CANCELLED.value:
                        logger.info("Job %s cancelled — stopping before stage %s", job_id, stage.value)
                        return None

                logger.info(
                    "--- STAGE %d/%d: %s (job %s) ---",
                    stage_idx + 1, len(stages), stage.value, job_id,
                )
                await bus.emit_stage_started(job_id, stage.value)

                attempt = 0
                stage_result = None
                while attempt <= max_stage_retries:
                    if attempt > 0:
                        logger.info("Retrying stage %s (attempt %d/%d)", stage.value, attempt + 1, max_stage_retries + 1)
                    stage_result = await self._execute_stage(job_id, stage, job)
                    if stage_result.status != JobStatus.FAILED:
                        break
                    attempt += 1

                async with get_db_session() as session:
                    job = await self.job_manager.get_job(session, job_id)
                    await self.job_manager.add_stage_result(session, job_id, stage_result)

                    if stage_result.status == JobStatus.FAILED:
                        logger.error(
                            "Stage %s FAILED after %d attempts (%.1fs): %s",
                            stage.value, attempt, stage_result.duration_seconds or 0, stage_result.error,
                        )
                        await bus.emit_stage_failed(job_id, stage.value, stage_result.error or "Unknown error")
                        await self.job_manager.update_job(
                            session, job_id,
                            JobUpdate(
                                status=JobStatus.FAILED,
                                error=f"Stage {stage.value} failed: {stage_result.error}",
                            ),
                        )
                        return await self.job_manager.get_job(session, job_id)

                    logger.info(
                        "Stage %s COMPLETED in %.1fs | output_keys=%s | summary=%s",
                        stage.value, stage_result.duration_seconds or 0,
                        list((stage_result.outputs or {}).keys()),
                        str((stage_result.outputs or {}).get("summary", ""))[:500],
                    )

                    progress = (all_stages.index(stage) + 1) / total if total else 1.0
                    await bus.emit_stage_completed(
                        job_id, stage.value,
                        outputs_summary=str((stage_result.outputs or {}).get("summary", ""))[:300],
                        artifacts=(stage_result.outputs or {}).get("artifacts"),
                    )
                    await bus.emit_progress(job_id, progress, stage=stage.value)
                    await self.job_manager.update_job(
                        session, job_id,
                        JobUpdate(stage=stage, progress=round(progress, 2)),
                    )

            elapsed = round(time.time() - job_start, 1)
            logger.info("=== JOB COMPLETED === id=%s total_time=%.1fs stages=%d", job_id, elapsed, total)

            async with get_db_session() as session:
                await self.job_manager.update_job(
                    session, job_id,
                    JobUpdate(status=JobStatus.COMPLETED, progress=1.0),
                )
                return await self.job_manager.get_job(session, job_id)
        finally:
            await stop_monitoring()

    async def _execute_stage(
        self, job_id: str, stage: JobStage, job: JobDetail
    ) -> JobStageResult:
        start = time.time()
        handler = self._stage_handlers.get(stage.value)

        if handler is None:
            logger.warning("No handler registered for stage %s — skipping", stage.value)
            return JobStageResult(
                stage=stage,
                status=JobStatus.COMPLETED,
                started_at=datetime.utcnow(),
                completed_at=datetime.utcnow(),
            )

        timeout = STAGE_TIMEOUTS.get(stage.value, DEFAULT_STAGE_TIMEOUT)
        try:
            result = await asyncio.wait_for(handler(job_id, job), timeout=timeout)
            elapsed = time.time() - start
            outputs = result if isinstance(result, dict) else {}
            has_error = bool(outputs.get("error"))
            status = JobStatus.FAILED if has_error else JobStatus.COMPLETED
            if has_error:
                logger.warning(
                    "Stage %s handler error (%.1fs): %s", stage.value, elapsed, outputs.get("error"),
                )
            return JobStageResult(
                stage=stage,
                status=status,
                started_at=datetime.utcnow(),
                completed_at=datetime.utcnow(),
                duration_seconds=round(elapsed, 2),
                outputs=outputs,
                error=outputs.get("error") if has_error else None,
            )
        except asyncio.TimeoutError:
            elapsed = time.time() - start
            msg = f"Stage {stage.value} timed out after {timeout:.0f}s"
            logger.error(msg)
            return JobStageResult(
                stage=stage,
                status=JobStatus.FAILED,
                started_at=datetime.utcnow(),
                completed_at=datetime.utcnow(),
                duration_seconds=round(elapsed, 2),
                error=msg,
            )
        except Exception as e:
            elapsed = time.time() - start
            logger.error("Stage %s EXCEPTION (%.1fs): %s", stage.value, elapsed, e, exc_info=True)
            return JobStageResult(
                stage=stage,
                status=JobStatus.FAILED,
                started_at=datetime.utcnow(),
                completed_at=datetime.utcnow(),
                duration_seconds=round(elapsed, 2),
                error=str(e),
            )

    def _get_stages_for_job(self, job: JobDetail) -> list[JobStage]:
        if job.job_type == "nightly_run":
            return [
                JobStage.TREND_COLLECTION, JobStage.TREND_ENRICHMENT,
                JobStage.IDEA_GENERATION, JobStage.STORY_JUDGING,
                JobStage.CONCEPT_SELECTION, JobStage.PROJECT_PLANNING,
                JobStage.STILL_GENERATION, JobStage.STILL_VERIFICATION,
                JobStage.VIDEO_GENERATION, JobStage.FRAME_EXTRACTION,
                JobStage.CONTINUITY_UPDATE, JobStage.AUDIO_GENERATION,
                JobStage.SUBTITLE_GENERATION, JobStage.MUXING,
                JobStage.QC, JobStage.FINALIZATION, JobStage.REPORTING,
            ]
        elif job.job_type == "full_pipeline":
            stages = []
            params = job.parameters or {}
            if params.get("include_trends", False):
                stages.extend([JobStage.TREND_COLLECTION, JobStage.TREND_ENRICHMENT])
            stages.extend([
                JobStage.IDEA_GENERATION, JobStage.STORY_JUDGING,
                JobStage.CONCEPT_SELECTION, JobStage.PROJECT_PLANNING,
                JobStage.STILL_GENERATION, JobStage.STILL_VERIFICATION,
                JobStage.VIDEO_GENERATION, JobStage.FRAME_EXTRACTION,
                JobStage.CONTINUITY_UPDATE, JobStage.AUDIO_GENERATION,
                JobStage.SUBTITLE_GENERATION, JobStage.MUXING,
                JobStage.QC, JobStage.FINALIZATION, JobStage.REPORTING,
            ])
            return stages
        elif job.job_type == "render_project":
            return [
                JobStage.STILL_GENERATION, JobStage.STILL_VERIFICATION,
                JobStage.VIDEO_GENERATION, JobStage.FRAME_EXTRACTION,
                JobStage.CONTINUITY_UPDATE, JobStage.AUDIO_GENERATION,
                JobStage.SUBTITLE_GENERATION, JobStage.MUXING,
                JobStage.QC, JobStage.FINALIZATION,
            ]
        elif job.job_type == "research":
            return [JobStage.TREND_COLLECTION, JobStage.TREND_ENRICHMENT]
        elif job.job_type == "generate_ideas":
            return [JobStage.IDEA_GENERATION, JobStage.STORY_JUDGING, JobStage.CONCEPT_SELECTION]
        elif job.job_type == "single_scene":
            params = job.parameters or {}
            video_length = str(params.get("video_length", "20_sec") or "20_sec")
            if video_length == "20_sec":
                # Short video: prompt -> still -> video from still -> output.
                # Character mentions enrich the prompt; they do NOT trigger
                # character generation, location packs, or multi-clip planning.
                return [
                    JobStage.SCENE_PLANNING,
                    JobStage.STILL_GENERATION,
                    JobStage.VIDEO_GENERATION,
                    JobStage.SUBTITLE_GENERATION,
                    JobStage.MUXING,
                    JobStage.FINALIZATION,
                ]
            return [
                JobStage.SCENE_PLANNING,
                JobStage.SCENE_EXPANSION,
                JobStage.CHARACTER_GENERATION,
                JobStage.PROMPT_COMPILATION,
                JobStage.STILL_GENERATION,
                JobStage.VIDEO_GENERATION,
                JobStage.VIDEO_VERIFICATION,
                JobStage.SUBTITLE_GENERATION,
                JobStage.MUXING,
                JobStage.QC,
                JobStage.FINALIZATION,
            ]
        elif job.job_type == "lora_training":
            return [JobStage.LORA_TRAINING]
        else:
            return [JobStage(job.current_stage.value)]
