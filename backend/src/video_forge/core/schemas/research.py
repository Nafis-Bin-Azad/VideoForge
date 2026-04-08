from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field


class RawTrendRecord(BaseModel):
    source: str
    topic: str
    title: str = ""
    description: str = ""
    url: str = ""
    region: str = "global"
    language: str = "en"
    timestamp: datetime = Field(default_factory=datetime.utcnow)
    raw_score: float = 0.0
    metadata: dict[str, Any] = Field(default_factory=dict)


class TrendCluster(BaseModel):
    cluster_id: str = ""
    canonical_topic: str
    aliases: list[str] = Field(default_factory=list)
    source_coverage: list[str] = Field(default_factory=list)
    region: str = "global"
    recency: datetime = Field(default_factory=datetime.utcnow)
    momentum: float = 0.0
    emotional_tone: str = ""
    visual_richness_score: float = 0.0
    originality_risk: float = 0.0
    video_adaptability_score: float = 0.0
    risk_flags: list[str] = Field(default_factory=list)
    recommended_genres: list[str] = Field(default_factory=list)
    raw_records: list[RawTrendRecord] = Field(default_factory=list)
    composite_score: float = 0.0


class TrendInsight(BaseModel):
    cluster_id: str
    why_people_care: str = ""
    emotional_drivers: list[str] = Field(default_factory=list)
    likely_audience: list[str] = Field(default_factory=list)
    visual_motifs: list[str] = Field(default_factory=list)
    timeline_urgency: str = ""
    memeability: float = 0.0
    virality_potential: float = 0.0
    story_potential: float = 0.0
    sensitivity_markers: list[str] = Field(default_factory=list)
    search_summaries: list[str] = Field(default_factory=list)
    article_excerpts: list[str] = Field(default_factory=list)
    social_context: list[str] = Field(default_factory=list)
    source_urls: list[str] = Field(default_factory=list)


class AudienceAppealReport(BaseModel):
    cluster_id: str
    target_demographics: list[str] = Field(default_factory=list)
    engagement_prediction: float = 0.0
    thumbnail_title_potential: float = 0.0
    repeat_watch_potential: float = 0.0
    short_form_retention: float = 0.0
    episode_expansion_potential: float = 0.0
    comparable_content: list[str] = Field(default_factory=list)
    notes: str = ""


class ResearchRequest(BaseModel):
    query: str | None = None
    sources: list[str] | None = None
    max_trends: int = 50
    regions: list[str] = Field(default_factory=lambda: ["global"])
    language: str = "en"
    enrich: bool = True


class ResearchResult(BaseModel):
    request_id: str = ""
    timestamp: datetime = Field(default_factory=datetime.utcnow)
    raw_trends: list[RawTrendRecord] = Field(default_factory=list)
    clusters: list[TrendCluster] = Field(default_factory=list)
    insights: list[TrendInsight] = Field(default_factory=list)
    audience_reports: list[AudienceAppealReport] = Field(default_factory=list)
    top_clusters: list[TrendCluster] = Field(default_factory=list)
    total_sources_queried: int = 0
    total_raw_trends: int = 0
    total_clusters: int = 0
    processing_time_seconds: float = 0.0
