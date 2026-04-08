from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field


class ImageRequest(BaseModel):
    prompt: str
    negative_prompt: str = ""
    width: int = 768
    height: int = 512
    steps: int = 25
    cfg_scale: float = 7.0
    sampler: str = "euler_ancestral"
    scheduler: str = "karras"
    seed: int = -1
    batch_size: int = 1
    style_preset: str | None = None
    character_preset: str | None = None
    lora_ids: list[str] = Field(default_factory=list)
    lora_strengths: dict[str, float] = Field(default_factory=dict)
    reference_image_paths: list[str] = Field(default_factory=list)
    reference_strength: float = 0.6
    style_reference_paths: list[str] = Field(default_factory=list)
    style_reference_strength: float = 0.5
    enable_upscale: bool = False
    upscale_factor: float = 2.0
    enable_refine: bool = False
    backend_preset: str = "balanced"
    workflow_template: str = "still_basic"
    metadata: dict[str, Any] = Field(default_factory=dict)


class ImageResult(BaseModel):
    request_id: str = ""
    output_paths: list[str] = Field(default_factory=list)
    seeds_used: list[int] = Field(default_factory=list)
    prompt_used: str = ""
    width: int = 0
    height: int = 0
    generation_time_seconds: float = 0.0
    selected_index: int = 0
    aesthetic_scores: list[float] = Field(default_factory=list)
    is_blank: list[bool] = Field(default_factory=list)
    backend_info: dict[str, Any] = Field(default_factory=dict)
    error: str | None = None


class VideoRequest(BaseModel):
    input_image_path: str = ""
    prompt: str = ""
    negative_prompt: str = ""
    width: int = 832
    height: int = 480
    num_frames: int = 81
    fps: int = 16
    cfg_scale: float = 1.0
    seed: int = -1
    motion_strength: float = 0.5
    motion_guidance: str = ""
    shot_type: str = "medium_two_shot"
    acting_intensity: float = 0.5
    lora_ids: list[str] = Field(default_factory=list)
    lora_strengths: dict[str, float] = Field(default_factory=dict)
    enable_extension: bool = False
    extension_frames: int = 49
    backend_preset: str = "balanced"
    backend: str = ""
    workflow_template: str = "wan_i2v"
    metadata: dict[str, Any] = Field(default_factory=dict)


class VideoResult(BaseModel):
    request_id: str = ""
    output_path: str = ""
    last_frame_path: str = ""
    duration_seconds: float = 0.0
    fps: int = 24
    frame_count: int = 0
    width: int = 0
    height: int = 0
    seed_used: int = -1
    generation_time_seconds: float = 0.0
    backend_info: dict[str, Any] = Field(default_factory=dict)
    error: str | None = None


class RenderBatchRequest(BaseModel):
    project_id: str
    shot_ids: list[str] = Field(default_factory=list)
    render_images: bool = True
    render_videos: bool = True
    render_audio: bool = False
    performance_profile: str = "balanced"


class RenderBatchResult(BaseModel):
    project_id: str
    job_id: str
    total_shots: int = 0
    completed_shots: int = 0
    failed_shots: int = 0
    image_results: list[ImageResult] = Field(default_factory=list)
    video_results: list[VideoResult] = Field(default_factory=list)
    total_time_seconds: float = 0.0
    errors: list[str] = Field(default_factory=list)
    timestamp: datetime = Field(default_factory=datetime.utcnow)
