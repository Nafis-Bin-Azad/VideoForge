from __future__ import annotations

from datetime import datetime

from sqlalchemy import DateTime, Float, Integer, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from video_forge.core.models.base import Base, TimestampMixin, UUIDMixin


class ProjectModel(UUIDMixin, TimestampMixin, Base):
    __tablename__ = "projects"

    title: Mapped[str] = mapped_column(String(500), nullable=False)
    concept_id: Mapped[str | None] = mapped_column(String(36))
    status: Mapped[str] = mapped_column(String(50), default="draft", index=True)
    logline: Mapped[str] = mapped_column(Text, default="")
    synopsis: Mapped[str] = mapped_column(Text, default="")
    output_format: Mapped[str] = mapped_column(String(50), default="short_20s")
    performance_profile: Mapped[str] = mapped_column(String(50), default="balanced")
    continuity_mode: Mapped[str] = mapped_column(String(100), default="last_frame_plus_character_refs")
    style_brief_json: Mapped[str] = mapped_column(Text, default="{}")
    characters_json: Mapped[str] = mapped_column(Text, default="[]")
    environments_json: Mapped[str] = mapped_column(Text, default="[]")
    audio_plan_json: Mapped[str] = mapped_column(Text, default="{}")
    metadata_json: Mapped[str] = mapped_column(Text, default="{}")
    series_potential: Mapped[str] = mapped_column(Text, default="")
    episode_notes: Mapped[str] = mapped_column(Text, default="")


class SceneModel(UUIDMixin, TimestampMixin, Base):
    __tablename__ = "scenes"

    project_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    sequence_index: Mapped[int] = mapped_column(Integer, default=0)
    title: Mapped[str] = mapped_column(String(500), default="")
    description: Mapped[str] = mapped_column(Text, default="")
    location: Mapped[str] = mapped_column(String(500), default="")
    time_of_day: Mapped[str] = mapped_column(String(100), default="")
    mood: Mapped[str] = mapped_column(String(200), default="")
    characters_present_json: Mapped[str] = mapped_column(Text, default="[]")
    dialogue_summary: Mapped[str] = mapped_column(Text, default="")
    action_summary: Mapped[str] = mapped_column(Text, default="")
    transition_in: Mapped[str] = mapped_column(String(100), default="")
    transition_out: Mapped[str] = mapped_column(String(100), default="")


class ShotModel(UUIDMixin, TimestampMixin, Base):
    __tablename__ = "shots"

    scene_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    project_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    sequence_index: Mapped[int] = mapped_column(Integer, default=0)
    prompt: Mapped[str] = mapped_column(Text, default="")
    negative_prompt: Mapped[str] = mapped_column(Text, default="")
    continuity_notes: Mapped[str] = mapped_column(Text, default="")
    character_state_json: Mapped[str] = mapped_column(Text, default="{}")
    environment_state_json: Mapped[str] = mapped_column(Text, default="{}")
    camera_language: Mapped[str] = mapped_column(String(200), default="")
    motion_guidance: Mapped[str] = mapped_column(String(500), default="")
    duration_seconds: Mapped[float] = mapped_column(Float, default=3.0)
    fps: Mapped[int] = mapped_column(Integer, default=24)
    aspect_ratio: Mapped[str] = mapped_column(String(20), default="9:16")
    style_ref_ids_json: Mapped[str] = mapped_column(Text, default="[]")
    character_ref_ids_json: Mapped[str] = mapped_column(Text, default="[]")
    lora_ids_json: Mapped[str] = mapped_column(Text, default="[]")
    lora_strengths_json: Mapped[str] = mapped_column(Text, default="{}")
    backend_preset: Mapped[str] = mapped_column(String(50), default="balanced")
    retry_policy_json: Mapped[str] = mapped_column(Text, default='{"max_retries": 3}')
    audio_line: Mapped[str] = mapped_column(Text, default="")
    subtitle_line: Mapped[str] = mapped_column(Text, default="")
    image_path: Mapped[str | None] = mapped_column(String(1000))
    video_path: Mapped[str | None] = mapped_column(String(1000))
    audio_path: Mapped[str | None] = mapped_column(String(1000))
    status: Mapped[str] = mapped_column(String(50), default="pending", index=True)
    render_seed: Mapped[int | None] = mapped_column(Integer)
