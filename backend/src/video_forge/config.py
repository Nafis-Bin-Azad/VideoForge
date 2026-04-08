from __future__ import annotations

import logging
import os
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, Field
from pydantic_settings import BaseSettings, SettingsConfigDict

from video_forge.core.enums import (
    AudioStrategy,
    ContinuityMode,
    LLMProviderType,
    PerformanceProfile,
)
from video_forge.providers.llm.model_catalog import LATEST_FRONTIER_MODEL

logger = logging.getLogger(__name__)

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent.parent
BACKEND_DIR = PROJECT_ROOT / "backend"


def resolve_env_path() -> Path:
    explicit = os.environ.get("ATF_ENV_FILE", "").strip()
    if explicit:
        return Path(explicit).expanduser().resolve()
    return (PROJECT_ROOT / "backend" / ".env").resolve()


def get_active_env_path() -> Path:
    return resolve_env_path()


def get_active_config_path() -> Path | None:
    config_path = os.environ.get("ATF_CONFIG", "").strip()
    if not config_path:
        return None
    return Path(config_path).expanduser().resolve()


def build_url(*, host: str, port: int, use_ssl: bool = False, ws: bool = False, path: str = "") -> str:
    if ws:
        scheme = "wss" if use_ssl else "ws"
    else:
        scheme = "https" if use_ssl else "http"
    normalized_path = f"/{path.lstrip('/')}" if path else ""
    return f"{scheme}://{host}:{port}{normalized_path}"


class LLMRoleConfig(BaseModel):
    provider: LLMProviderType = LLMProviderType.CODEX
    model: str = LATEST_FRONTIER_MODEL
    temperature: float = 0.7
    max_tokens: int = 4096


class LLMConfig(BaseModel):
    roles: dict[str, LLMRoleConfig] = Field(default_factory=lambda: {
        "writer":       LLMRoleConfig(provider=LLMProviderType.CODEX, model=LATEST_FRONTIER_MODEL, temperature=0.85, max_tokens=4096),
        "critic":       LLMRoleConfig(provider=LLMProviderType.CODEX, model=LATEST_FRONTIER_MODEL, temperature=0.3,  max_tokens=4096),
        "judge":        LLMRoleConfig(provider=LLMProviderType.CODEX, model=LATEST_FRONTIER_MODEL, temperature=0.2,  max_tokens=4096),
        "summarizer":   LLMRoleConfig(provider=LLMProviderType.CODEX, model=LATEST_FRONTIER_MODEL, temperature=0.2,  max_tokens=2048),
        "planner":      LLMRoleConfig(provider=LLMProviderType.CODEX, model=LATEST_FRONTIER_MODEL, temperature=0.5,  max_tokens=8192),
        "fast_planner": LLMRoleConfig(provider=LLMProviderType.CODEX, model=LATEST_FRONTIER_MODEL, temperature=0.5,  max_tokens=2048),
        "metadata":     LLMRoleConfig(provider=LLMProviderType.CODEX, model=LATEST_FRONTIER_MODEL, temperature=0.1,  max_tokens=1024),
    })


class WanGPConfig(BaseModel):
    install_path: str = ""
    config_path: str = ""
    headless_boot: bool = True
    cli_args: list[str] = Field(default_factory=lambda: ["--attention", "sdpa", "--profile", "4", "--fp16"])
    image_model_type: str = "z_image_control2_1"
    video_model_type: str = "ltx2_22B_distilled_gguf_q8_0"
    disclosure: str = "VideoForge uses Wan2GP (WanGP) as its local generation engine."


class ImageGenerationConfig(BaseModel):
    default_checkpoint: str = ""
    still_workflow_template: str = "still_basic"
    reference_workflow_template: str = "continuity_refresh_keyframe"
    style_reference_workflow_template: str = "style_reference_render"
    lora_base_checkpoint: str = ""
    default_width: int = 1216
    default_height: int = 832
    char_still_width: int = 832
    char_still_height: int = 1216
    default_steps: int = 25
    default_cfg_scale: float = 7.0
    default_sampler: str = "euler_ancestral"
    default_scheduler: str = "karras"
    candidates_per_shot: int = 1
    enable_upscale: bool = False
    upscale_factor: float = 2.0
    # Legacy continuity hint retained for compatibility with existing configs.
    continuity_ipadapter_file: str = ""


class WanVideoConfig(BaseModel):
    unet_model: str = "Index-Anisora-V3.2-Low-Q3_K_M.gguf"
    unet_model_fp8: str = "Wan2_1-Anisora-I2V-480P-14B_fp8_e4m3fn.safetensors"
    clip_model: str = "umt5-xxl-encoder-Q5_K_M.gguf"
    vae_model: str = "wan_2.1_vae.safetensors"
    clip_vision_model: str = "clip_vision_h.safetensors"
    distill_lora: str = "Wan21_T2V_14B_lightx2v_cfg_step_distill_lora_rank64.safetensors"
    upscale_model: str = "2xLexicaRRDBNet_Sharp.pth"
    default_shift: float = 2.0
    default_cfg: float = 1.0
    default_sampler: str = "euler_ancestral"
    default_scheduler: str = "sgm_uniform"
    default_denoise: float = 1.0
    use_gguf: bool = True


class LtxSafeProfile(BaseModel):
    """Hardware-aware LTX generation profile inspired by Wan2GP's profile system."""
    name: str
    label: str
    description: str
    unet_file: str
    quantization: str
    is_distilled: bool
    workflow_prefix: str
    max_width: int
    max_height: int
    max_frames: int
    default_steps: int
    default_cfg: float
    audio_enabled: bool
    expected_vram_gb: float
    offload_strategy: str
    text_encoder: str
    text_projection: str


LTX_SAFE_PROFILES: dict[str, LtxSafeProfile] = {
    "safe_test": LtxSafeProfile(
        name="safe_test",
        label="Safe Test",
        description="Safe profile for 10-16 GB VRAM GPUs. Dev GGUF Q3, 768x512 landscape at 97 frames (4s). "
                    "Confirmed safe on RTX 5080 16 GB: peak VRAM ~14.3 GB. "
                    "Minimum 8 steps for coherent motion without grey collapse.",
        unet_file="ltx-2.3-22b-dev-Q3_K_M.gguf",
        quantization="gguf_q3",
        is_distilled=False,
        workflow_prefix="ltx23_gguf",
        max_width=768,
        max_height=512,
        max_frames=97,
        default_steps=30,
        default_cfg=5.0,
        audio_enabled=False,
        expected_vram_gb=12.0,
        offload_strategy="wangp_auto",
        text_encoder="gemma_3_12B_it_fp4_mixed.safetensors",
        text_projection="ltx-2.3-22b-dev-fp8.safetensors",
    ),
    "gguf_balanced": LtxSafeProfile(
        name="gguf_balanced",
        label="Balanced (GGUF Q3)",
        description="Balanced quality with GGUF Q3. 768x512 at 97 frames (4s). "
                    "Good trade-off between quality and VRAM safety for 12-16 GB VRAM.",
        unet_file="ltx-2.3-22b-dev-Q3_K_M.gguf",
        quantization="gguf_q3",
        is_distilled=False,
        workflow_prefix="ltx23_gguf",
        max_width=768,
        max_height=512,
        max_frames=97,
        default_steps=30,
        default_cfg=5.0,
        audio_enabled=False,
        expected_vram_gb=12.0,
        offload_strategy="wangp_auto",
        text_encoder="gemma_3_12B_it_fp4_mixed.safetensors",
        text_projection="ltx-2.3-22b-dev-fp8.safetensors",
    ),
    "distilled_fp8": LtxSafeProfile(
        name="distilled_fp8",
        label="Quality (FP8 + distill LoRA)",
        description="FP8 dev UNet with runtime distilled LoRA (see ltx.distill_lora). 768x512 at 97 frames. "
                    "Requires 20+ GB VRAM. NOT safe for 16 GB cards.",
        unet_file="ltx-2.3-22b-dev-fp8.safetensors",
        quantization="fp8",
        is_distilled=True,
        workflow_prefix="ltx23_scene",
        max_width=768,
        max_height=512,
        max_frames=97,
        default_steps=30,
        default_cfg=5.0,
        audio_enabled=False,
        expected_vram_gb=20.0,
        offload_strategy="wangp_auto",
        text_encoder="gemma_3_12B_it_fp4_mixed.safetensors",
        text_projection="ltx-2.3-22b-dev-fp8.safetensors",
    ),
    "quality": LtxSafeProfile(
        name="quality",
        label="High Quality (FP8 Dev)",
        description="Full dev FP8 model at 768x512 with 121 frames. "
                    "Requires 20+ GB VRAM. NOT safe for 16 GB cards.",
        unet_file="ltx-2.3-22b-dev-fp8.safetensors",
        quantization="fp8",
        is_distilled=False,
        workflow_prefix="ltx23_scene",
        max_width=768,
        max_height=512,
        max_frames=121,
        default_steps=30,
        default_cfg=5.0,
        audio_enabled=False,
        expected_vram_gb=20.0,
        offload_strategy="wangp_auto",
        text_encoder="gemma_3_12B_it_fp4_mixed.safetensors",
        text_projection="ltx-2.3-22b-dev-fp8.safetensors",
    ),
    "experimental_audio": LtxSafeProfile(
        name="experimental_audio",
        label="Experimental Audio",
        description="GGUF model with native LTX audio-video generation. "
                    "Requires 20+ GB VRAM. Audio adds significant memory overhead.",
        unet_file="ltx-2.3-22b-dev-Q3_K_M.gguf",
        quantization="gguf_q3",
        is_distilled=False,
        workflow_prefix="ltx23_gguf",
        max_width=768,
        max_height=512,
        max_frames=65,
        default_steps=30,
        default_cfg=5.0,
        audio_enabled=True,
        expected_vram_gb=20.0,
        offload_strategy="wangp_auto",
        text_encoder="gemma_3_12B_it_fp4_mixed.safetensors",
        text_projection="ltx-2.3-22b-dev-fp8.safetensors",
    ),
}


class LtxVideoConfig(BaseModel):
    active_profile: str = "safe_test"
    gpu_stats_unavailable_policy: Literal["fail_preflight", "safe_test_fallback"] = "fail_preflight"
    gpu_stats_unavailable_vram_override_gb: float = Field(default=0.0, ge=0.0)
    unet_model: str = "ltx-2.3-22b-dev-Q3_K_M.gguf"
    unet_model_fp8: str = "ltx-2.3-22b-dev-fp8.safetensors"
    text_encoder: str = "gemma_3_12B_it_fp4_mixed.safetensors"
    distill_lora: str = "ltx-2.3-22b-distilled-lora-384.safetensors"
    distill_lora_strength: float = 0.6
    spatial_upscaler: str = "ltx-2.3-spatial-upscaler-x2-1.0.safetensors"
    default_steps: int = 30
    default_cfg: float = 3.5
    default_sampler: str = "euler_ancestral"
    default_scheduler: str = "ltx_shifted_cosine"
    use_gguf: bool = True
    audio_enabled: bool = False
    gemma_api_key: str = ""
    use_gemma_api: bool = False

    def get_active_profile(self) -> LtxSafeProfile:
        return LTX_SAFE_PROFILES.get(self.active_profile, LTX_SAFE_PROFILES["safe_test"])


SCENE_QUALITY_PRESETS: dict[str, dict[str, int | float]] = {
    "scene_safe_test": {
        "width": 768, "height": 512, "steps": 8,
        "num_frames": 65, "fps": 24,
    },
    "scene_test_quick": {
        "width": 768, "height": 512, "steps": 8,
        "num_frames": 73, "fps": 24,
    },
    "scene_test_standard": {
        "width": 768, "height": 512, "steps": 8,
        "num_frames": 97, "fps": 24,
    },
    "scene_standard_720p": {
        "width": 1280, "height": 720, "steps": 8,
        "num_frames": 121, "fps": 24,
    },
    "scene_quality_1080p": {
        "width": 1920, "height": 1080, "steps": 8,
        "num_frames": 121, "fps": 24,
    },
}

SCENE_DURATION_PROFILES: dict[str, dict[str, float]] = {
    "short": {"target_seconds": 60.0, "min_seconds": 30.0, "max_seconds": 90.0},
    "medium": {"target_seconds": 150.0, "min_seconds": 90.0, "max_seconds": 200.0},
    "full": {"target_seconds": 240.0, "min_seconds": 180.0, "max_seconds": 300.0},
    "cinematic": {"target_seconds": 300.0, "min_seconds": 240.0, "max_seconds": 360.0},
}


class VideoGenerationConfig(BaseModel):
    scene_backend: str = "ltx23"
    wan: WanVideoConfig = Field(default_factory=WanVideoConfig)
    ltx: LtxVideoConfig = Field(default_factory=LtxVideoConfig)


class AudioConfig(BaseModel):
    strategy: AudioStrategy = AudioStrategy.SEPARATE_PIPELINE
    default_voice: str = "default"
    sample_rate: int = 44100
    subtitle_format: str = "srt"


class ContinuityConfig(BaseModel):
    mode: ContinuityMode = ContinuityMode.LAST_FRAME_PLUS_CHARACTER_REFS
    keyframe_refresh_interval: int = 5
    drift_threshold: float = 0.3
    max_seed_drift: int = 100


class ResearchConfig(BaseModel):
    enabled_sources: list[str] = Field(default_factory=lambda: [
        "google_trends", "news_api", "youtube", "reddit"
    ])
    max_trends_per_source: int = 50
    cluster_similarity_threshold: float = 0.7
    min_cluster_size: int = 2
    enrichment_depth: int = 3
    cache_hours: int = 6


class StorageConfig(BaseModel):
    data_dir: str = str(BACKEND_DIR / "data")
    output_dir: str = str(BACKEND_DIR / "output")
    assets_dir: str = str(BACKEND_DIR / "assets")
    lora_dir: str = str(BACKEND_DIR / "loras")
    cache_dir: str = str(BACKEND_DIR / "cache")
    db_path: str = str(BACKEND_DIR / "data" / "video_forge.db")


class PerformanceProfileConfig(BaseModel):
    profile: PerformanceProfile = PerformanceProfile.BALANCED
    image_width: int = 768
    image_height: int = 1024
    image_steps: int = 25
    video_width: int = 768
    video_height: int = 512
    video_frames: int = 49
    batch_size: int = 1
    candidates_per_shot: int = 1
    enable_upscale: bool = False
    enable_refine: bool = False
    free_memory_between_stages: bool = True
    max_concurrent_renders: int = 1


PERFORMANCE_PROFILES: dict[PerformanceProfile, PerformanceProfileConfig] = {
    PerformanceProfile.LOW_VRAM: PerformanceProfileConfig(
        profile=PerformanceProfile.LOW_VRAM,
        image_width=854, image_height=480, image_steps=20,
        video_width=480, video_height=272, video_frames=49,
        batch_size=1, candidates_per_shot=1,
        free_memory_between_stages=True, max_concurrent_renders=1,
    ),
    PerformanceProfile.BALANCED: PerformanceProfileConfig(
        profile=PerformanceProfile.BALANCED,
        image_width=1280, image_height=720, image_steps=25,
        video_width=832, video_height=480, video_frames=81,
        batch_size=1, candidates_per_shot=1,
        free_memory_between_stages=True, max_concurrent_renders=1,
    ),
    PerformanceProfile.QUALITY: PerformanceProfileConfig(
        profile=PerformanceProfile.QUALITY,
        image_width=1280, image_height=720, image_steps=30,
        video_width=1280, video_height=720, video_frames=121,
        batch_size=1, candidates_per_shot=2,
        enable_upscale=True, enable_refine=True,
        free_memory_between_stages=True, max_concurrent_renders=1,
    ),
    PerformanceProfile.OVERNIGHT_MAX_QUALITY: PerformanceProfileConfig(
        profile=PerformanceProfile.OVERNIGHT_MAX_QUALITY,
        image_width=1280, image_height=720, image_steps=35,
        video_width=1280, video_height=720, video_frames=121,
        batch_size=1, candidates_per_shot=2,
        enable_upscale=True, enable_refine=True,
        free_memory_between_stages=True, max_concurrent_renders=1,
    ),
    PerformanceProfile.REMOTE_ASSISTED: PerformanceProfileConfig(
        profile=PerformanceProfile.REMOTE_ASSISTED,
        image_width=1920, image_height=1080, image_steps=35,
        video_width=1280, video_height=720, video_frames=121,
        batch_size=2, candidates_per_shot=4,
        enable_upscale=True, enable_refine=True,
        free_memory_between_stages=False, max_concurrent_renders=2,
    ),
}


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="ATF_",
        env_nested_delimiter="__",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "VideoForge"
    debug: bool = False
    dry_run: bool = False
    host: str = "127.0.0.1"
    port: int = Field(default=8000, ge=1, le=65535)
    daemon_health_port: int = Field(default=8010, ge=1, le=65535)
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = "INFO"
    cors_origins: list[str] = Field(default_factory=lambda: [
        "http://localhost:3000", "http://127.0.0.1:3000",
    ])

    news_api_key: str = ""
    youtube_api_key: str = ""
    reddit_client_id: str = ""
    reddit_client_secret: str = ""

    performance_profile: PerformanceProfile = PerformanceProfile.BALANCED

    ollama_host: str = "http://localhost:11434"
    ollama_auto_unload: bool = True
    ollama_idle_timeout: int = 300
    prompt_improvement_mode: str = "assisted"

    llm: LLMConfig = Field(default_factory=LLMConfig)
    wangp: WanGPConfig = Field(default_factory=WanGPConfig)
    image: ImageGenerationConfig = Field(default_factory=ImageGenerationConfig)
    video: VideoGenerationConfig = Field(default_factory=VideoGenerationConfig)
    audio: AudioConfig = Field(default_factory=AudioConfig)
    continuity: ContinuityConfig = Field(default_factory=ContinuityConfig)
    research: ResearchConfig = Field(default_factory=ResearchConfig)
    storage: StorageConfig = Field(default_factory=StorageConfig)

    def get_profile_config(self) -> PerformanceProfileConfig:
        return PERFORMANCE_PROFILES[self.performance_profile]

    @property
    def api_base_url(self) -> str:
        return build_url(host=self.host, port=self.port)

    @classmethod
    def from_yaml(cls, path: str | Path, **overrides: Any) -> Settings:
        config_path = Path(path)
        if not config_path.exists():
            return cls(**overrides)
        try:
            with open(config_path, encoding="utf-8") as f:
                data = yaml.safe_load(f) or {}
        except (yaml.YAMLError, OSError) as exc:
            logger.error("Failed to load config from %s: %s", config_path, exc)
            return cls(**overrides)
        data.update(overrides)
        return cls(**data)


_settings: Settings | None = None


def get_settings() -> Settings:
    global _settings
    if _settings is None:
        config_path = get_active_config_path()
        env_path = resolve_env_path()
        if config_path and config_path.exists():
            _settings = Settings.from_yaml(config_path, _env_file=env_path)
        else:
            _settings = Settings(_env_file=env_path)
    return _settings


def reset_settings() -> None:
    global _settings
    _settings = None
