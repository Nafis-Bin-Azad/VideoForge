from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field

from video_forge.core.enums import JobStage, JobStatus


class JobCreate(BaseModel):
    job_type: str
    project_id: str | None = None
    parent_job_id: str | None = None
    stage: JobStage = JobStage.TREND_COLLECTION
    parameters: dict[str, Any] = Field(default_factory=dict)
    priority: int = 0
    tags: list[str] = Field(default_factory=list)


class JobUpdate(BaseModel):
    status: JobStatus | None = None
    stage: JobStage | None = None
    progress: float | None = None
    result: dict[str, Any] | None = None
    error: str | None = None
    retry_count: int | None = None


class JobStageResult(BaseModel):
    stage: JobStage
    status: JobStatus
    started_at: datetime | None = None
    completed_at: datetime | None = None
    duration_seconds: float = 0.0
    inputs: dict[str, Any] = Field(default_factory=dict)
    outputs: dict[str, Any] = Field(default_factory=dict)
    metrics: dict[str, float] = Field(default_factory=dict)
    evaluation_scores: dict[str, float] = Field(default_factory=dict)
    model_used: str = ""
    error: str | None = None
    logs: list[str] = Field(default_factory=list)


class JobDetail(BaseModel):
    job_id: str
    job_type: str
    project_id: str | None = None
    parent_job_id: str | None = None
    child_job_ids: list[str] = Field(default_factory=list)
    status: JobStatus = JobStatus.QUEUED
    current_stage: JobStage = JobStage.TREND_COLLECTION
    progress: float = 0.0
    stages: list[JobStageResult] = Field(default_factory=list)
    parameters: dict[str, Any] = Field(default_factory=dict)
    result: dict[str, Any] = Field(default_factory=dict)
    error: str | None = None
    retry_count: int = 0
    max_retries: int = 3
    priority: int = 0
    tags: list[str] = Field(default_factory=list)
    created_at: datetime = Field(default_factory=datetime.utcnow)
    started_at: datetime | None = None
    completed_at: datetime | None = None
    updated_at: datetime = Field(default_factory=datetime.utcnow)

    @property
    def elapsed_seconds(self) -> float | None:
        if self.started_at is None:
            return None
        end = self.completed_at or datetime.utcnow()
        return (end - self.started_at).total_seconds()


class JobListQuery(BaseModel):
    status: JobStatus | None = None
    stage: JobStage | None = None
    project_id: str | None = None
    job_type: str | None = None
    tags: list[str] | None = None
    limit: int = 50
    offset: int = 0
    order_by: str = "created_at"
    order_desc: bool = True


class JobLog(BaseModel):
    job_id: str
    timestamp: datetime = Field(default_factory=datetime.utcnow)
    level: str = "INFO"
    stage: JobStage | None = None
    message: str = ""
    data: dict[str, Any] = Field(default_factory=dict)
