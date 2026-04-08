from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class ContinuityState(BaseModel):
    project_id: str = ""
    last_frame_path: str = ""
    prompt_history: list[str] = Field(default_factory=list)
    active_lora_ids: list[str] = Field(default_factory=list)
    active_lora_strengths: dict[str, float] = Field(default_factory=dict)
    style_pack_id: str | None = None
    character_pack_ids: list[str] = Field(default_factory=list)
    environment_pack_id: str | None = None
    seed_strategy: str = "increment"
    last_seed: int = -1
    drift_score: float = 0.0
    best_keyframes: list[str] = Field(default_factory=list)
    review_flags: list[str] = Field(default_factory=list)
    segment_count: int = 0
    shots_since_refresh: int = 0
    metadata: dict[str, Any] = Field(default_factory=dict)
