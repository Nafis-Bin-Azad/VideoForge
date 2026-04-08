from __future__ import annotations

from sqlalchemy import Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from video_forge.core.models.base import Base, TimestampMixin, UUIDMixin


class SeriesModel(UUIDMixin, TimestampMixin, Base):
    __tablename__ = "series"

    name: Mapped[str] = mapped_column(String(500), nullable=False)
    description: Mapped[str] = mapped_column(Text, default="")
    premise: Mapped[str] = mapped_column(Text, default="")
    genre_json: Mapped[str] = mapped_column(Text, default="[]")
    target_episodes: Mapped[int] = mapped_column(Integer, default=12)
    status: Mapped[str] = mapped_column(String(50), default="active", index=True)
    style_guide_json: Mapped[str] = mapped_column(Text, default="{}")
    metadata_json: Mapped[str] = mapped_column(Text, default="{}")


class EpisodeModel(UUIDMixin, Base):
    __tablename__ = "episodes"

    series_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    episode_number: Mapped[int] = mapped_column(Integer, nullable=False)
    project_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    title: Mapped[str] = mapped_column(String(500), nullable=False)
    synopsis: Mapped[str] = mapped_column(Text, default="")
    arc_position: Mapped[str] = mapped_column(String(100), default="")
    character_development_json: Mapped[str] = mapped_column(Text, default="[]")
    plot_threads_json: Mapped[str] = mapped_column(Text, default="[]")
    status: Mapped[str] = mapped_column(String(50), default="planned", index=True)
    metadata_json: Mapped[str] = mapped_column(Text, default="{}")
