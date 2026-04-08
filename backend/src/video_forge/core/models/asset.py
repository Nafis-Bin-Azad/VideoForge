from __future__ import annotations

from datetime import datetime

from sqlalchemy import Boolean, DateTime, Float, Integer, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from video_forge.core.models.base import Base, TimestampMixin, UUIDMixin


class BackgroundModel(UUIDMixin, TimestampMixin, Base):
    __tablename__ = "backgrounds"

    name: Mapped[str] = mapped_column(String(300), nullable=False)
    description: Mapped[str] = mapped_column(Text, default="")
    plate_path: Mapped[str] = mapped_column(Text, default="")
    variants_json: Mapped[str] = mapped_column(Text, default="[]")
    fallback_prompt: Mapped[str] = mapped_column(Text, default="")
    camera_safe_zones_json: Mapped[str] = mapped_column(Text, default="[]")
    tags_json: Mapped[str] = mapped_column(Text, default="[]")
    metadata_json: Mapped[str] = mapped_column(Text, default="{}")


class VoiceModel(UUIDMixin, TimestampMixin, Base):
    __tablename__ = "voices"

    name: Mapped[str] = mapped_column(String(300), nullable=False)
    character_id: Mapped[str] = mapped_column(String(36), default="")
    source_wav: Mapped[str] = mapped_column(Text, default="")
    alternate_wavs_json: Mapped[str] = mapped_column(Text, default="[]")
    language: Mapped[str] = mapped_column(String(20), default="en")
    emotional_range_notes: Mapped[str] = mapped_column(Text, default="")
    tts_backend: Mapped[str] = mapped_column(String(50), default="edge_tts")
    approved: Mapped[bool] = mapped_column(Boolean, default=False)
    model_preferences_json: Mapped[str] = mapped_column(Text, default="{}")
    normalization_json: Mapped[str] = mapped_column(Text, default="{}")
    quality_score: Mapped[float] = mapped_column(Float, default=0.0)
    notes: Mapped[str] = mapped_column(Text, default="")
    metadata_json: Mapped[str] = mapped_column(Text, default="{}")


class PropModel(UUIDMixin, TimestampMixin, Base):
    __tablename__ = "props"

    name: Mapped[str] = mapped_column(String(300), nullable=False)
    description: Mapped[str] = mapped_column(Text, default="")
    image_path: Mapped[str] = mapped_column(Text, default="")
    prompt_fragment: Mapped[str] = mapped_column(Text, default="")
    tags_json: Mapped[str] = mapped_column(Text, default="[]")
    metadata_json: Mapped[str] = mapped_column(Text, default="{}")


class CharacterRefModel(UUIDMixin, TimestampMixin, Base):
    __tablename__ = "character_refs"

    name: Mapped[str] = mapped_column(String(300), nullable=False)
    description: Mapped[str] = mapped_column(Text, default="")
    images_json: Mapped[str] = mapped_column(Text, default="[]")
    default_prompt_tokens_json: Mapped[str] = mapped_column(Text, default="[]")
    lora_id: Mapped[str | None] = mapped_column(String(36))
    lora_strength: Mapped[float] = mapped_column(Float, default=0.8)
    metadata_json: Mapped[str] = mapped_column(Text, default="{}")


class StylePackModel(UUIDMixin, TimestampMixin, Base):
    __tablename__ = "style_packs"

    name: Mapped[str] = mapped_column(String(300), nullable=False)
    description: Mapped[str] = mapped_column(Text, default="")
    images_json: Mapped[str] = mapped_column(Text, default="[]")
    style_descriptors_json: Mapped[str] = mapped_column(Text, default="[]")
    prompt_prefix: Mapped[str] = mapped_column(Text, default="")
    prompt_suffix: Mapped[str] = mapped_column(Text, default="")
    negative_prompt_additions: Mapped[str] = mapped_column(Text, default="")
    lora_ids_json: Mapped[str] = mapped_column(Text, default="[]")
    embedding_placeholder: Mapped[str] = mapped_column(String(200), default="")
    metadata_json: Mapped[str] = mapped_column(Text, default="{}")


class LoRAModel(UUIDMixin, TimestampMixin, Base):
    __tablename__ = "loras"

    name: Mapped[str] = mapped_column(String(300), nullable=False)
    filename: Mapped[str] = mapped_column(String(500), nullable=False)
    path: Mapped[str] = mapped_column(String(1000), nullable=False)
    model_family: Mapped[str] = mapped_column(String(100), default="")
    trigger_words_json: Mapped[str] = mapped_column(Text, default="[]")
    default_strength: Mapped[float] = mapped_column(Float, default=0.8)
    min_strength: Mapped[float] = mapped_column(Float, default=0.0)
    max_strength: Mapped[float] = mapped_column(Float, default=1.5)
    description: Mapped[str] = mapped_column(Text, default="")
    tags_json: Mapped[str] = mapped_column(Text, default="[]")
    compatibility_notes: Mapped[str] = mapped_column(Text, default="")
    trained_locally: Mapped[bool] = mapped_column(Boolean, default=False)
    training_job_id: Mapped[str | None] = mapped_column(String(36))
    metadata_json: Mapped[str] = mapped_column(Text, default="{}")
