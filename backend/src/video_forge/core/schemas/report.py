from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field

from video_forge.core.enums import ReportFormat, ReportType


class ReportRequest(BaseModel):
    report_type: ReportType
    project_id: str | None = None
    job_id: str | None = None
    date: str | None = None
    format: ReportFormat = ReportFormat.JSON
    include_details: bool = True


class TrendSummary(BaseModel):
    total_scanned: int = 0
    total_clusters: int = 0
    top_topics: list[dict[str, Any]] = Field(default_factory=list)
    sources_queried: list[str] = Field(default_factory=list)


class ConceptSummary(BaseModel):
    concept_id: str
    title: str
    overall_score: float = 0.0
    selected: bool = False
    key_strengths: list[str] = Field(default_factory=list)
    key_weaknesses: list[str] = Field(default_factory=list)


class OutputFileSummary(BaseModel):
    path: str
    file_type: str = ""
    size_bytes: int = 0
    duration_seconds: float | None = None
    dimensions: str | None = None
    qc_passed: bool = True
    qc_notes: list[str] = Field(default_factory=list)


class FailureSummary(BaseModel):
    stage: str
    shot_id: str | None = None
    error: str = ""
    retries_attempted: int = 0
    recoverable: bool = True


class MorningReport(BaseModel):
    report_id: str = ""
    date: str = ""
    generated_at: datetime = Field(default_factory=datetime.utcnow)
    trends: TrendSummary = Field(default_factory=TrendSummary)
    generated_concepts: list[ConceptSummary] = Field(default_factory=list)
    selected_concept: ConceptSummary | None = None
    selection_reasoning: str = ""
    output_files: list[OutputFileSummary] = Field(default_factory=list)
    failures: list[FailureSummary] = Field(default_factory=list)
    recommended_rerenders: list[str] = Field(default_factory=list)
    continuation_ideas: list[str] = Field(default_factory=list)
    total_processing_time_seconds: float = 0.0
    total_render_time_seconds: float = 0.0


class RenderReport(BaseModel):
    report_id: str = ""
    project_id: str = ""
    job_id: str = ""
    generated_at: datetime = Field(default_factory=datetime.utcnow)
    total_shots: int = 0
    completed_shots: int = 0
    failed_shots: int = 0
    total_images_generated: int = 0
    total_videos_generated: int = 0
    total_audio_generated: int = 0
    output_files: list[OutputFileSummary] = Field(default_factory=list)
    failures: list[FailureSummary] = Field(default_factory=list)
    qc_issues: list[str] = Field(default_factory=list)
    total_time_seconds: float = 0.0


class ResearchReport(BaseModel):
    report_id: str = ""
    generated_at: datetime = Field(default_factory=datetime.utcnow)
    query: str = ""
    sources_used: list[str] = Field(default_factory=list)
    total_raw_trends: int = 0
    total_clusters: int = 0
    top_clusters: list[dict[str, Any]] = Field(default_factory=list)
    insights: list[dict[str, Any]] = Field(default_factory=list)
    cited_sources: list[dict[str, str]] = Field(default_factory=list)
    processing_time_seconds: float = 0.0


class LoRATrainingReport(BaseModel):
    report_id: str = ""
    job_id: str = ""
    name: str = ""
    generated_at: datetime = Field(default_factory=datetime.utcnow)
    dataset_size: int = 0
    training_steps: int = 0
    final_loss: float | None = None
    output_path: str = ""
    training_time_seconds: float = 0.0
    success: bool = False
    error: str | None = None
    sample_outputs: list[str] = Field(default_factory=list)
