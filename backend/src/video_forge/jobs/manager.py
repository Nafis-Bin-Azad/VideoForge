from __future__ import annotations

import json
import logging
import uuid
from datetime import datetime

from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from video_forge.core.enums import JobStage, JobStatus
from video_forge.core.models.job import JobLogModel, JobModel, JobStageModel
from video_forge.core.schemas.job import JobCreate, JobDetail, JobListQuery, JobLog, JobStageResult, JobUpdate

logger = logging.getLogger(__name__)


class JobManager:
    async def create_job(self, session: AsyncSession, create: JobCreate) -> JobDetail:
        job_id = str(uuid.uuid4())
        model = JobModel(
            id=job_id,
            job_type=create.job_type,
            project_id=create.project_id,
            parent_job_id=create.parent_job_id,
            status=JobStatus.QUEUED.value,
            current_stage=create.stage.value,
            parameters_json=json.dumps(create.parameters),
            priority=create.priority,
            tags_json=json.dumps(create.tags),
        )
        session.add(model)
        await session.flush()
        logger.info("Created job %s (type=%s)", job_id, create.job_type)
        return await self.get_job(session, job_id)

    async def get_job(self, session: AsyncSession, job_id: str) -> JobDetail | None:
        result = await session.execute(
            select(JobModel).where(JobModel.id == job_id)
        )
        model = result.scalar_one_or_none()
        if model is None:
            return None

        stages_result = await session.execute(
            select(JobStageModel).where(JobStageModel.job_id == job_id)
        )
        stages = [self._stage_to_schema(s) for s in stages_result.scalars().all()]

        children_result = await session.execute(
            select(JobModel.id).where(JobModel.parent_job_id == job_id)
        )
        child_ids = [r[0] for r in children_result.all()]

        return JobDetail(
            job_id=model.id,
            job_type=model.job_type,
            project_id=model.project_id,
            parent_job_id=model.parent_job_id,
            child_job_ids=child_ids,
            status=JobStatus(model.status),
            current_stage=JobStage(model.current_stage),
            progress=model.progress,
            stages=stages,
            parameters=json.loads(model.parameters_json or "{}"),
            result=json.loads(model.result_json or "{}"),
            error=model.error,
            retry_count=model.retry_count,
            max_retries=model.max_retries,
            priority=model.priority,
            tags=json.loads(model.tags_json or "[]"),
            created_at=model.created_at,
            started_at=model.started_at,
            completed_at=model.completed_at,
            updated_at=model.updated_at,
        )

    async def update_job(self, session: AsyncSession, job_id: str, update_data: JobUpdate) -> JobDetail | None:
        values: dict = {}
        if update_data.status is not None:
            values["status"] = update_data.status.value
            if update_data.status == JobStatus.RUNNING:
                values["started_at"] = datetime.utcnow()
            elif update_data.status in (JobStatus.COMPLETED, JobStatus.FAILED, JobStatus.CANCELLED):
                values["completed_at"] = datetime.utcnow()
        if update_data.stage is not None:
            values["current_stage"] = update_data.stage.value
        if update_data.progress is not None:
            values["progress"] = update_data.progress
        if update_data.result is not None:
            values["result_json"] = json.dumps(update_data.result)
        if update_data.error is not None:
            values["error"] = update_data.error
        if update_data.retry_count is not None:
            values["retry_count"] = update_data.retry_count

        if values:
            values["updated_at"] = datetime.utcnow()
            await session.execute(
                update(JobModel).where(JobModel.id == job_id).values(**values)
            )

        return await self.get_job(session, job_id)

    async def delete_job(self, session: AsyncSession, job_id: str) -> bool:
        result = await session.execute(
            select(JobModel).where(JobModel.id == job_id)
        )
        model = result.scalar_one_or_none()
        if model is None:
            return False

        await session.execute(
            delete(JobLogModel).where(JobLogModel.job_id == job_id)
        )
        await session.execute(
            delete(JobStageModel).where(JobStageModel.job_id == job_id)
        )
        await session.delete(model)
        return True

    async def list_jobs(self, session: AsyncSession, query: JobListQuery) -> list[JobDetail]:
        stmt = select(JobModel)
        if query.status:
            stmt = stmt.where(JobModel.status == query.status.value)
        if query.stage:
            stmt = stmt.where(JobModel.current_stage == query.stage.value)
        if query.project_id:
            stmt = stmt.where(JobModel.project_id == query.project_id)
        if query.job_type:
            stmt = stmt.where(JobModel.job_type == query.job_type)

        stmt = stmt.order_by(
            JobModel.created_at.desc() if query.order_desc else JobModel.created_at.asc()
        ).limit(query.limit).offset(query.offset)

        result = await session.execute(stmt)
        jobs = []
        for model in result.scalars().all():
            detail = await self.get_job(session, model.id)
            if detail:
                jobs.append(detail)
        return jobs

    async def add_stage_result(
        self, session: AsyncSession, job_id: str, stage_result: JobStageResult
    ) -> None:
        model = JobStageModel(
            id=str(uuid.uuid4()),
            job_id=job_id,
            stage=stage_result.stage.value,
            status=stage_result.status.value,
            started_at=stage_result.started_at,
            completed_at=stage_result.completed_at,
            duration_seconds=stage_result.duration_seconds,
            inputs_json=json.dumps(stage_result.inputs),
            outputs_json=json.dumps(stage_result.outputs),
            metrics_json=json.dumps(stage_result.metrics),
            model_used=stage_result.model_used,
            error=stage_result.error,
        )
        session.add(model)

    async def add_log(self, session: AsyncSession, log: JobLog) -> None:
        model = JobLogModel(
            id=str(uuid.uuid4()),
            job_id=log.job_id,
            level=log.level,
            stage=log.stage.value if log.stage else None,
            message=log.message,
            data_json=json.dumps(log.data),
        )
        session.add(model)

    def _stage_to_schema(self, model: JobStageModel) -> JobStageResult:
        return JobStageResult(
            stage=JobStage(model.stage),
            status=JobStatus(model.status),
            started_at=model.started_at,
            completed_at=model.completed_at,
            duration_seconds=model.duration_seconds,
            inputs=json.loads(model.inputs_json or "{}"),
            outputs=json.loads(model.outputs_json or "{}"),
            metrics=json.loads(model.metrics_json or "{}"),
            model_used=model.model_used,
            error=model.error,
        )
