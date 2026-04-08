from __future__ import annotations

from dataclasses import dataclass


FPS = 24
MAX_CLIP_SECONDS = 20.0

RESOLUTION_HEIGHTS: dict[str, int] = {
    "360p": 360,
    "480p": 480,
    "720p": 720,
    "1080p": 1080,
}

ASPECT_RATIOS: dict[str, tuple[int, int]] = {
    "16:9": (16, 9),
    "4:3": (4, 3),
    "1:1": (1, 1),
    "9:16": (9, 16),
}

VIDEO_LENGTH_SECONDS: dict[str, float] = {
    "20_sec": 20.0,
    "1_min": 60.0,
    "2_min": 120.0,
    "3_min": 180.0,
    "5_min": 300.0,
}

LEGACY_SCENE_LENGTH_MAP: dict[str, str] = {
    "short": "1_min",
    "medium": "2_min",
    "full": "3_min",
    "cinematic": "5_min",
}


@dataclass(frozen=True)
class SceneRenderSpec:
    resolution: str
    aspect_ratio: str
    video_length: str
    width: int
    height: int
    target_seconds: float
    fps: int = FPS

    @property
    def story_driven_multi_clip(self) -> bool:
        return self.target_seconds > MAX_CLIP_SECONDS


def _nearest_multiple(value: float, *, multiple: int = 16) -> int:
    rounded = int(round(value / multiple) * multiple)
    return max(multiple, rounded)


def resolve_scene_render_spec(
    *,
    resolution: str | None = None,
    aspect_ratio: str | None = None,
    video_length: str | None = None,
    legacy_scene_length: str | None = None,
) -> SceneRenderSpec:
    resolved_resolution = resolution if resolution in RESOLUTION_HEIGHTS else "720p"
    resolved_aspect = aspect_ratio if aspect_ratio in ASPECT_RATIOS else "16:9"
    legacy_length = LEGACY_SCENE_LENGTH_MAP.get((legacy_scene_length or "").strip().lower(), "")
    resolved_length = video_length if video_length in VIDEO_LENGTH_SECONDS else legacy_length or "20_sec"

    ratio_w, ratio_h = ASPECT_RATIOS[resolved_aspect]
    height = RESOLUTION_HEIGHTS[resolved_resolution]
    width = _nearest_multiple(height * ratio_w / ratio_h, multiple=16)
    exact_height = _nearest_multiple(height, multiple=16)

    return SceneRenderSpec(
        resolution=resolved_resolution,
        aspect_ratio=resolved_aspect,
        video_length=resolved_length,
        width=width,
        height=exact_height,
        target_seconds=VIDEO_LENGTH_SECONDS[resolved_length],
    )


def scene_length_label(video_length: str) -> str:
    return {
        "20_sec": "20 sec",
        "1_min": "1 min",
        "2_min": "2 min",
        "3_min": "3 min",
        "5_min": "5 min",
    }.get(video_length, "20 sec")


def seconds_to_frame_count(seconds: float, *, fps: int = FPS) -> int:
    base = max(16, int(round(seconds * fps)))
    aligned = (base // 8) * 8
    return max(17, aligned + 1)
