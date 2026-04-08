from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field

from video_forge.core.enums import (
    AudioStrategy,
    ContinuityMode,
    PerformanceProfile,
    ProjectOutputFormat,
    ShotType,
)


class CharacterBrief(BaseModel):
    name: str
    description: str = ""
    appearance: str = ""
    personality: str = ""
    role_in_story: str = ""
    reference_pack_id: str | None = None
    lora_id: str | None = None
    costume_notes: str = ""
    expression_defaults: list[str] = Field(default_factory=list)


class EnvironmentBrief(BaseModel):
    name: str
    description: str = ""
    visual_style: str = ""
    lighting: str = ""
    time_of_day: str = ""
    weather: str = ""
    reference_images: list[str] = Field(default_factory=list)
    prompt_keywords: list[str] = Field(default_factory=list)


class StyleBrief(BaseModel):
    name: str = "default"
    description: str = ""
    art_style: str = ""
    color_palette: list[str] = Field(default_factory=list)
    line_weight: str = ""
    shading_style: str = ""
    reference_pack_id: str | None = None
    lora_ids: list[str] = Field(default_factory=list)
    prompt_prefix: str = ""
    negative_prompt_additions: str = ""


class ShotPlan(BaseModel):
    shot_id: str
    scene_id: str
    sequence_index: int = 0
    shot_type: ShotType = ShotType.MEDIUM_TWO_SHOT
    acting_intensity: float = Field(default=0.5, ge=0.0, le=1.0)
    prompt: str = ""
    negative_prompt: str = ""
    dialogue_line: str = ""
    narration_line: str = ""
    character_action: str = ""
    emotional_beat: str = ""
    story_purpose: str = ""
    continuity_notes: str = ""
    character_state: dict[str, str] = Field(default_factory=dict)
    environment_state: dict[str, str] = Field(default_factory=dict)
    camera_language: str = ""
    motion_guidance: str = ""
    duration_seconds: float = 5.0
    fps: int = 16
    aspect_ratio: str = "16:9"
    style_ref_ids: list[str] = Field(default_factory=list)
    character_ref_ids: list[str] = Field(default_factory=list)
    lora_ids: list[str] = Field(default_factory=list)
    lora_strengths: dict[str, float] = Field(default_factory=dict)
    backend_preset: str = "balanced"
    retry_policy: dict[str, Any] = Field(default_factory=lambda: {"max_retries": 3, "backoff": "exponential"})
    audio_line: str = ""
    subtitle_line: str = ""
    characters: list[str] = Field(default_factory=list)
    speaker: str = ""
    background_reference: str = ""
    character_reference_paths: list[str] = Field(default_factory=list)
    wardrobe_selection: dict[str, str] = Field(default_factory=dict)
    composite_source_images: list[str] = Field(default_factory=list)
    audio_expectation: str = ""
    continuity_in: str = ""
    continuity_out: str = ""
    review_status: str = "pending"
    review_notes: list[str] = Field(default_factory=list)
    expected_image_path: str = ""
    expected_video_path: str = ""
    expected_audio_path: str = ""


class ScenePlan(BaseModel):
    scene_id: str
    title: str = ""
    description: str = ""
    location: str = ""
    time_of_day: str = ""
    mood: str = ""
    characters_present: list[str] = Field(default_factory=list)
    dialogue_summary: str = ""
    action_summary: str = ""
    transition_in: str = ""
    transition_out: str = ""
    shots: list[ShotPlan] = Field(default_factory=list)

    @property
    def total_duration(self) -> float:
        return sum(s.duration_seconds for s in self.shots)


class AudioPlan(BaseModel):
    strategy: AudioStrategy = AudioStrategy.SEPARATE_PIPELINE
    narration_script: str = ""
    dialogue_lines: list[dict[str, str]] = Field(default_factory=list)
    voice_assignments: dict[str, str] = Field(default_factory=dict)
    background_music_prompt: str = ""
    sound_effects: list[dict[str, str]] = Field(default_factory=list)


class ProjectBrief(BaseModel):
    project_id: str = ""
    title: str
    concept_id: str = ""
    logline: str = ""
    synopsis: str = ""
    output_format: ProjectOutputFormat = ProjectOutputFormat.SHORT_20S
    style_brief: StyleBrief = Field(default_factory=StyleBrief)
    characters: list[CharacterBrief] = Field(default_factory=list)
    environments: list[EnvironmentBrief] = Field(default_factory=list)
    scenes: list[ScenePlan] = Field(default_factory=list)
    audio_plan: AudioPlan = Field(default_factory=AudioPlan)
    performance_profile: PerformanceProfile = PerformanceProfile.BALANCED
    continuity_mode: ContinuityMode = ContinuityMode.LAST_FRAME_PLUS_CHARACTER_REFS
    series_potential: str = ""
    episode_notes: str = ""
    created_at: datetime = Field(default_factory=datetime.utcnow)
    metadata: dict[str, Any] = Field(default_factory=dict)

    @property
    def total_shots(self) -> int:
        return sum(len(s.shots) for s in self.scenes)

    @property
    def total_duration(self) -> float:
        return sum(s.total_duration for s in self.scenes)


class ProjectCreate(BaseModel):
    title: str
    concept_id: str | None = None
    user_idea: str | None = None
    output_format: ProjectOutputFormat = ProjectOutputFormat.SHORT_20S
    performance_profile: PerformanceProfile = PerformanceProfile.BALANCED
    continuity_mode: ContinuityMode = ContinuityMode.LAST_FRAME_PLUS_CHARACTER_REFS
    style_ref_ids: list[str] = Field(default_factory=list)
    character_ref_ids: list[str] = Field(default_factory=list)
    lora_ids: list[str] = Field(default_factory=list)
    auto_plan: bool = True


class ProjectSummary(BaseModel):
    project_id: str
    title: str
    status: str = "draft"
    output_format: ProjectOutputFormat = ProjectOutputFormat.SHORT_20S
    total_scenes: int = 0
    total_shots: int = 0
    total_duration: float = 0.0
    created_at: datetime = Field(default_factory=datetime.utcnow)
    updated_at: datetime = Field(default_factory=datetime.utcnow)
