from __future__ import annotations

from datetime import datetime

from sqlalchemy import DateTime, Float, Integer, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from video_forge.core.models.base import Base, TimestampMixin, UUIDMixin


class TrendRecordModel(UUIDMixin, TimestampMixin, Base):
    __tablename__ = "trend_records"

    source: Mapped[str] = mapped_column(String(100), nullable=False, index=True)
    topic: Mapped[str] = mapped_column(String(500), nullable=False, index=True)
    title: Mapped[str] = mapped_column(String(1000), default="")
    description: Mapped[str] = mapped_column(Text, default="")
    url: Mapped[str] = mapped_column(String(2000), default="")
    region: Mapped[str] = mapped_column(String(50), default="global", index=True)
    language: Mapped[str] = mapped_column(String(10), default="en")
    raw_score: Mapped[float] = mapped_column(Float, default=0.0)
    metadata_json: Mapped[str] = mapped_column(Text, default="{}")
    cluster_id: Mapped[str | None] = mapped_column(String(36), index=True)
    collected_at: Mapped[datetime] = mapped_column(DateTime, default=func.now(), nullable=False)


class TrendClusterModel(UUIDMixin, TimestampMixin, Base):
    __tablename__ = "trend_clusters"

    canonical_topic: Mapped[str] = mapped_column(String(500), nullable=False)
    aliases_json: Mapped[str] = mapped_column(Text, default="[]")
    source_coverage_json: Mapped[str] = mapped_column(Text, default="[]")
    region: Mapped[str] = mapped_column(String(50), default="global")
    momentum: Mapped[float] = mapped_column(Float, default=0.0)
    emotional_tone: Mapped[str] = mapped_column(String(200), default="")
    visual_richness_score: Mapped[float] = mapped_column(Float, default=0.0)
    originality_risk: Mapped[float] = mapped_column(Float, default=0.0)
    video_adaptability_score: Mapped[float] = mapped_column(Float, default=0.0)
    composite_score: Mapped[float] = mapped_column(Float, default=0.0, index=True)
    risk_flags_json: Mapped[str] = mapped_column(Text, default="[]")
    recommended_genres_json: Mapped[str] = mapped_column(Text, default="[]")
    record_count: Mapped[int] = mapped_column(Integer, default=0)
    insight_json: Mapped[str] = mapped_column(Text, default="{}")


class ConceptModel(UUIDMixin, TimestampMixin, Base):
    __tablename__ = "concepts"

    title: Mapped[str] = mapped_column(String(500), nullable=False)
    logline: Mapped[str] = mapped_column(Text, default="")
    hook: Mapped[str] = mapped_column(Text, default="")
    genre_json: Mapped[str] = mapped_column(Text, default="[]")
    themes_json: Mapped[str] = mapped_column(Text, default="[]")
    tone: Mapped[str] = mapped_column(String(200), default="")
    setting: Mapped[str] = mapped_column(Text, default="")
    story_outline: Mapped[str] = mapped_column(Text, default="")
    visual_style: Mapped[str] = mapped_column(Text, default="")
    characters_json: Mapped[str] = mapped_column(Text, default="[]")
    key_visuals_json: Mapped[str] = mapped_column(Text, default="[]")
    source_cluster_ids_json: Mapped[str] = mapped_column(Text, default="[]")
    generation_mode: Mapped[str] = mapped_column(String(50), default="trend_to_story")
    user_idea: Mapped[str | None] = mapped_column(Text)
    scores_json: Mapped[str] = mapped_column(Text, default="{}")
    evaluations_json: Mapped[str] = mapped_column(Text, default="[]")
    overall_score: Mapped[float] = mapped_column(Float, default=0.0, index=True)
    selected: Mapped[bool] = mapped_column(default=False, index=True)
    selection_reasoning: Mapped[str] = mapped_column(Text, default="")
