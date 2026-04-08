from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field

from video_forge.core.enums import AssetType


class OutfitVariant(BaseModel):
    name: str
    description: str = ""
    tags: list[str] = Field(default_factory=list)
    default_for_modes: list[str] = Field(default_factory=list)


class ExpressionPreset(BaseModel):
    name: str
    description: str = ""
    prompt_tags: list[str] = Field(default_factory=list)


class PosePreset(BaseModel):
    name: str
    description: str = ""
    prompt_tags: list[str] = Field(default_factory=list)


class CharacterRefImage(BaseModel):
    path: str
    tags: list[str] = Field(default_factory=list)
    label: str = ""
    role: str = ""
    view: str = ""
    costume: str = ""
    pose: str = ""
    face_angle: str = ""
    expression: str = ""
    age_appearance: str = ""
    hairstyle: str = ""
    props: list[str] = Field(default_factory=list)
    shot_compatibility: list[str] = Field(default_factory=list)
    ltx_anchor: bool = False


class CharacterInputImage(BaseModel):
    path: str
    role: str = "extra"
    label: str = ""
    notes: str = ""


class CharacterCard(BaseModel):
    character_id: str = ""
    name: str
    description: str = ""
    images: list[CharacterRefImage] = Field(default_factory=list)
    default_prompt_tokens: list[str] = Field(default_factory=list)
    age_range: str = ""
    gender_presentation: str = ""
    hairstyle: str = ""
    eye_color: str = ""
    default_outfits: list[OutfitVariant] = Field(default_factory=list)
    alternate_outfits: list[OutfitVariant] = Field(default_factory=list)
    personality_tags: list[str] = Field(default_factory=list)
    expression_pack: list[ExpressionPreset] = Field(default_factory=list)
    pose_pack: list[PosePreset] = Field(default_factory=list)
    voice_id: str = ""
    default_voice_style: str = ""
    lora_slot: str = ""
    source_type: str = "user"
    is_builtin: bool = False
    builtin_slug: str = ""
    registry_tags: list[str] = Field(default_factory=list)
    lora_id: str | None = None
    lora_strength: float = 0.8
    training_status: str = "ready"
    training_job_id: str | None = None
    ready_for_mentions: bool = True
    mention_handle: str = ""
    created_at: datetime = Field(default_factory=datetime.utcnow)
    metadata: dict[str, Any] = Field(default_factory=dict)


class CharacterFactoryRequest(BaseModel):
    name: str
    description: str = ""
    images: list[CharacterInputImage] = Field(default_factory=list)
    training_steps: int = 1000
    base_model: str = ""
    auto_train: bool = True
    wait_for_training: bool = False
    metadata: dict[str, Any] = Field(default_factory=dict)


class CharacterFactoryResult(BaseModel):
    character: CharacterCard
    dataset_path: str = ""
    source_image_count: int = 0
    generated_image_count: int = 0
    captions_created: int = 0
    degraded_reasons: list[str] = Field(default_factory=list)


class StylePackImage(BaseModel):
    path: str
    description: str = ""
    weight: float = 1.0


class StylePack(BaseModel):
    pack_id: str = ""
    name: str
    description: str = ""
    images: list[StylePackImage] = Field(default_factory=list)
    style_descriptors: list[str] = Field(default_factory=list)
    prompt_prefix: str = ""
    prompt_suffix: str = ""
    negative_prompt_additions: str = ""
    lora_ids: list[str] = Field(default_factory=list)
    embedding_placeholder: str = ""
    created_at: datetime = Field(default_factory=datetime.utcnow)
    metadata: dict[str, Any] = Field(default_factory=dict)


class LoRAEntry(BaseModel):
    lora_id: str = ""
    name: str
    filename: str
    path: str
    model_family: str = ""
    trigger_words: list[str] = Field(default_factory=list)
    default_strength: float = 0.8
    min_strength: float = 0.0
    max_strength: float = 1.5
    description: str = ""
    tags: list[str] = Field(default_factory=list)
    compatibility_notes: str = ""
    trained_locally: bool = False
    training_job_id: str | None = None
    created_at: datetime = Field(default_factory=datetime.utcnow)
    metadata: dict[str, Any] = Field(default_factory=dict)


class LoRATrainingRequest(BaseModel):
    name: str
    dataset_path: str
    base_model: str = ""
    training_steps: int = 1000
    learning_rate: float = 1e-4
    network_rank: int = 32
    network_alpha: int = 16
    resolution: int = 512
    batch_size: int = 1
    caption_extension: str = ".txt"
    enable_masked_training: bool = False
    tags: list[str] = Field(default_factory=list)
    metadata: dict[str, Any] = Field(default_factory=dict)


class LoRATrainingStatus(BaseModel):
    job_id: str
    name: str
    status: str = "queued"
    progress: float = 0.0
    current_step: int = 0
    total_steps: int = 0
    loss: float | None = None
    output_path: str | None = None
    error: str | None = None
    started_at: datetime | None = None
    completed_at: datetime | None = None


class BackgroundVariant(BaseModel):
    """A single variant of a background plate (e.g. day, night, rain)."""
    key: str
    plate_path: str
    description: str = ""


class BackgroundAsset(BaseModel):
    background_id: str = ""
    name: str
    description: str = ""
    plate_path: str = ""
    variants: list[BackgroundVariant] = Field(default_factory=list)
    fallback_prompt: str = ""
    camera_safe_zones: list[dict[str, int]] = Field(default_factory=list)
    tags: list[str] = Field(default_factory=list)
    created_at: datetime = Field(default_factory=datetime.utcnow)
    metadata: dict[str, Any] = Field(default_factory=dict)

    def get_variant_path(self, variant_key: str) -> str:
        """Return plate path for a variant key, falling back to the canonical plate."""
        for v in self.variants:
            if v.key == variant_key:
                return v.plate_path
        return self.plate_path


class BackgroundCreate(BaseModel):
    name: str
    description: str = ""
    plate_path: str = ""
    fallback_prompt: str = ""
    camera_safe_zones: list[dict[str, int]] = Field(default_factory=list)
    tags: list[str] = Field(default_factory=list)
    metadata: dict[str, Any] = Field(default_factory=dict)


class VoiceAsset(BaseModel):
    voice_id: str = ""
    name: str
    character_id: str = ""
    source_wav: str = ""
    alternate_wavs: list[str] = Field(default_factory=list)
    language: str = "en"
    emotional_range_notes: str = ""
    tts_backend: str = "edge_tts"
    approved: bool = False
    model_preferences: dict[str, Any] = Field(default_factory=dict)
    normalization: dict[str, Any] = Field(default_factory=dict)
    quality_score: float = 0.0
    notes: str = ""
    created_at: datetime = Field(default_factory=datetime.utcnow)
    metadata: dict[str, Any] = Field(default_factory=dict)


class VoiceCreate(BaseModel):
    name: str
    character_id: str = ""
    source_wav: str = ""
    alternate_wavs: list[str] = Field(default_factory=list)
    language: str = "en"
    emotional_range_notes: str = ""
    tts_backend: str = "edge_tts"
    approved: bool = False
    model_preferences: dict[str, Any] = Field(default_factory=dict)
    normalization: dict[str, Any] = Field(default_factory=dict)
    quality_score: float = 0.0
    notes: str = ""
    metadata: dict[str, Any] = Field(default_factory=dict)


class PropAsset(BaseModel):
    prop_id: str = ""
    name: str
    description: str = ""
    image_path: str = ""
    prompt_fragment: str = ""
    tags: list[str] = Field(default_factory=list)
    created_at: datetime = Field(default_factory=datetime.utcnow)
    metadata: dict[str, Any] = Field(default_factory=dict)


class PropCreate(BaseModel):
    name: str
    description: str = ""
    image_path: str = ""
    prompt_fragment: str = ""
    tags: list[str] = Field(default_factory=list)
    metadata: dict[str, Any] = Field(default_factory=dict)


class ValidationIssue(BaseModel):
    severity: str  # "error" | "warning"
    asset_type: str
    asset_id: str
    asset_name: str
    issue: str


class AssetUpload(BaseModel):
    asset_type: AssetType
    name: str
    description: str = ""
    tags: list[str] = Field(default_factory=list)


class AssetSummary(BaseModel):
    asset_id: str
    asset_type: AssetType
    name: str
    description: str = ""
    path: str = ""
    thumbnail_path: str | None = None
    tags: list[str] = Field(default_factory=list)
    created_at: datetime = Field(default_factory=datetime.utcnow)
    metadata: dict[str, Any] = Field(default_factory=dict)
