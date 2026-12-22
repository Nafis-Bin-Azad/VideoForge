from __future__ import annotations

import asyncio
import logging
import os
import random
import re
import subprocess
import time
import uuid
from pathlib import Path
from typing import Any

from video_forge.config import (
    SCENE_QUALITY_PRESETS,
    LtxSafeProfile,
    get_settings,
)
from video_forge.core.schemas.generation import VideoRequest, VideoResult
from video_forge.generation.video.base import VideoGenerator
from video_forge.services.hardware_detector import (
    detect_gpu,
    effective_available_vram_gb,
    estimate_vram_usage,
    preflight_check,
)
from video_forge.services.wangp_service import ProgressCallback, get_wangp_service

logger = logging.getLogger(__name__)


def _run_ffcmd(cmd: list[str], timeout: int = 30) -> tuple[int, str, str]:
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return proc.returncode, proc.stdout, proc.stderr
    except FileNotFoundError:
        return -1, "", "FFmpeg/ffprobe not found"
    except subprocess.TimeoutExpired:
        return -2, "", "FFmpeg/ffprobe timed out"
    except Exception as exc:
        return -3, "", str(exc) or type(exc).__name__


def _parse_duration_seconds(text: str) -> float:
    match = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", text)
    if not match:
        return 0.0
    hours = int(match.group(1))
    minutes = int(match.group(2))
    seconds = float(match.group(3))
    return round((hours * 3600) + (minutes * 60) + seconds, 2)


def _parse_output_video_stats(text: str) -> dict[str, float | int | bool]:
    video_match = re.search(
        r"Video: .*?,\s*(\d+)x(\d+).*?,\s*([0-9.]+)\s*fps",
        text,
    )
    frame_match = re.search(r"frame=\s*(\d+)", text)
    return {
        "width": int(video_match.group(1)) if video_match else 0,
        "height": int(video_match.group(2)) if video_match else 0,
        "fps": float(video_match.group(3)) if video_match else 0.0,
        "frame_count": int(frame_match.group(1)) if frame_match else 0,
        "duration_seconds": _parse_duration_seconds(text),
        "has_audio": "Audio:" in text,
    }


def _pad_video_to_resolution(
    video_path: str,
    target_width: int,
    target_height: int,
    output_path: str,
) -> tuple[bool, str]:
    pad_filter = (
        f"pad={target_width}:{target_height}:"
        f"(ow-iw)/2:(oh-ih)/2:color=black"
    )
    rc, _, stderr = _run_ffcmd(
        [
            "ffmpeg",
            "-y",
            "-i",
            video_path,
            "-vf",
            pad_filter,
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-crf",
            "18",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "copy",
            output_path,
        ],
        timeout=300,
    )
    if rc == 0 and Path(output_path).exists():
        return True, output_path
    return False, stderr


# LTX-2.3 official resolutions used by VideoForge's scene planner.
LTX_SCENE_PRESETS: dict[str, dict[str, Any]] = {
    "establishing": {"steps": 30, "num_frames": 73, "cfg": 5.0, "width": 768, "height": 512, "fps": 24},
    "medium_two_shot": {"steps": 30, "num_frames": 73, "cfg": 5.0, "width": 768, "height": 512, "fps": 24},
    "dialogue_closeup": {"steps": 30, "num_frames": 97, "cfg": 5.5, "width": 768, "height": 512, "fps": 24},
    "over_shoulder": {"steps": 30, "num_frames": 73, "cfg": 5.0, "width": 768, "height": 512, "fps": 24},
    "reaction": {"steps": 30, "num_frames": 65, "cfg": 5.0, "width": 768, "height": 512, "fps": 24},
    "insert": {"steps": 30, "num_frames": 65, "cfg": 5.0, "width": 768, "height": 512, "fps": 24},
    "action_wide": {"steps": 30, "num_frames": 97, "cfg": 5.0, "width": 768, "height": 512, "fps": 24},
    "transition": {"steps": 30, "num_frames": 49, "cfg": 5.0, "width": 768, "height": 512, "fps": 24},
    "emotional_closeup": {"steps": 30, "num_frames": 97, "cfg": 5.5, "width": 768, "height": 512, "fps": 24},
    "tracking_run": {"steps": 30, "num_frames": 97, "cfg": 5.0, "width": 768, "height": 512, "fps": 24},
    "dramatic_zoom": {"steps": 30, "num_frames": 65, "cfg": 5.5, "width": 768, "height": 512, "fps": 24},
    "speed_line": {"steps": 30, "num_frames": 65, "cfg": 5.0, "width": 768, "height": 512, "fps": 24},
    "pan_across": {"steps": 30, "num_frames": 73, "cfg": 5.0, "width": 768, "height": 512, "fps": 24},
    "aerial": {"steps": 30, "num_frames": 73, "cfg": 5.0, "width": 768, "height": 512, "fps": 24},
    "character_intro": {"steps": 30, "num_frames": 73, "cfg": 5.5, "width": 768, "height": 512, "fps": 24},
    "power_up": {"steps": 30, "num_frames": 97, "cfg": 5.5, "width": 768, "height": 512, "fps": 24},
    "silhouette": {"steps": 30, "num_frames": 73, "cfg": 5.0, "width": 768, "height": 512, "fps": 24},
}

DEFAULT_LTX_PRESET = LTX_SCENE_PRESETS["medium_two_shot"]

_WANGP_NATIVE_LTX_RESOLUTIONS: set[tuple[int, int]] = {
    (512, 288),
    (768, 512),
    (832, 480),
    (1280, 720),
}


def validate_ltx_dimensions(width: int, height: int) -> tuple[int, int]:
    # Wan2GP supports custom resolutions in multiples of 16, including portrait formats.
    # Preserve native sizes when known and otherwise snap to 16 so 9:16 outputs remain valid.
    if (width, height) not in _WANGP_NATIVE_LTX_RESOLUTIONS:
        width = max(256, int(round(width / 16)) * 16)
        height = max(256, int(round(height / 16)) * 16)

    return max(width, 256), max(height, 256)


def _normalize_ltx_frame_count(num_frames: int) -> int:
    clamped = max(17, int(num_frames))
    return ((clamped - 1) // 8) * 8 + 1


def _resolve_ltx_generation_config(
    request: VideoRequest,
    shot_preset: dict[str, Any],
    quality_preset_name: str,
    profile: LtxSafeProfile,
) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any], dict[str, Any]]:
    profile_config: dict[str, Any] = {
        "width": profile.max_width,
        "height": profile.max_height,
        "num_frames": profile.max_frames,
        "steps": profile.default_steps,
        "cfg": profile.default_cfg,
        "fps": 24,
    }

    shot_config = {key: value for key, value in shot_preset.items() if key in {"width", "height", "num_frames", "steps", "cfg", "fps"}}
    quality_config = {key: value for key, value in SCENE_QUALITY_PRESETS.get(quality_preset_name, {}).items() if value is not None}

    request_overrides: dict[str, Any] = {}
    provided = getattr(request, "model_fields_set", set())
    if "width" in provided:
        request_overrides["width"] = request.width
    if "height" in provided:
        request_overrides["height"] = request.height
    if "num_frames" in provided:
        request_overrides["num_frames"] = request.num_frames
    if "fps" in provided:
        request_overrides["fps"] = request.fps
    if "cfg_scale" in provided:
        request_overrides["cfg"] = request.cfg_scale
    if "steps" in request.metadata:
        request_overrides["steps"] = request.metadata["steps"]

    merged = {**profile_config, **shot_config, **quality_config, **request_overrides}
    # Profiles provide defaults, not hard ceilings. If the user or a quality
    # preset intentionally asks for 720p, keep that request and let preflight
    # decide whether the local hardware can sustain it.
    raw_width = int(merged["width"])
    raw_height = int(merged["height"])
    clamped_width, clamped_height = validate_ltx_dimensions(raw_width, raw_height)
    clamped_frames = _normalize_ltx_frame_count(int(merged["num_frames"]))

    final_config = {
        "width": clamped_width,
        "height": clamped_height,
        "num_frames": clamped_frames,
        "steps": int(merged["steps"]),
        "cfg": float(merged["cfg"]),
        "fps": int(merged["fps"]),
    }
    return request_overrides, merged, final_config, quality_config


LTX_NEGATIVE_REALISTIC = (
    "internal emotional state labels, readable text, visible logos, watermarks, "
    "complex chaotic physics, overloaded scene with too many characters, conflicting lighting, "
    "multiple art styles, static image with no motion, slideshow effect, morphing faces, "
    "identity change between frames, costume change mid-shot, extra limbs, deformed anatomy, "
    "blurry, low quality, mushy frames, muddy details, soft focus haze, blur smear, "
    "cartoon, anime, 2d, cel-shaded, flat colors, linework, illustration, painting"
)

LTX_NEGATIVE_ANIMATION = (
    "internal emotional state labels, readable text, visible logos, watermarks, "
    "complex chaotic physics, overloaded scene with too many characters, conflicting lighting, "
    "multiple art styles, static image with no motion, slideshow effect, morphing faces, "
    "identity change between frames, costume change mid-shot, extra limbs, deformed anatomy, "
    "blurry, low quality, mushy frames, muddy details, soft focus haze, blur smear, unstable linework, "
    "photorealistic, live action, 3D render, gaussian blur, western cartoon, film grain"
)

LTX_NEGATIVE = LTX_NEGATIVE_REALISTIC


class LTXVideoGenerator(VideoGenerator):
    @property
    def backend_name(self) -> str:
        return "wangp_ltx23"

    async def generate(self, request: VideoRequest, *, progress_callback: ProgressCallback | None = None) -> VideoResult:
        start = time.time()
        settings = get_settings()
        request_id = str(uuid.uuid4())

        ltx = settings.video.ltx
        profile = ltx.get_active_profile()
        service = get_wangp_service()
        model_type = str(request.metadata.get("model_type") or settings.wangp.video_model_type)

        preset = LTX_SCENE_PRESETS.get(request.shot_type, DEFAULT_LTX_PRESET)
        quality = str(request.metadata.get("quality_preset", "") or "")
        requested_config, merged_config, final_config, quality_config = _resolve_ltx_generation_config(
            request=request,
            shot_preset=preset,
            quality_preset_name=quality,
            profile=profile,
        )

        try:
            model_status = service.ensure_model_ready(model_type, usage_label="video")
            hw = await detect_gpu()
            available_vram = effective_available_vram_gb(hw)
            if available_vram <= 0:
                override_vram = ltx.gpu_stats_unavailable_vram_override_gb
                if override_vram > 0:
                    available_vram = override_vram
                elif ltx.gpu_stats_unavailable_policy == "safe_test_fallback":
                    available_vram = 12.0
                else:
                    return VideoResult(
                        request_id=request_id,
                        error=(
                            "Cannot run Wan2GP LTX preflight because local GPU stats are unavailable. "
                            "Set video.ltx.gpu_stats_unavailable_policy='safe_test_fallback' or provide "
                            "video.ltx.gpu_stats_unavailable_vram_override_gb."
                        ),
                        generation_time_seconds=round(time.time() - start, 2),
                        backend_info={"preflight": "blocked_missing_gpu_stats"},
                    )

            flight = preflight_check(
                profile,
                final_config["width"],
                final_config["height"],
                final_config["num_frames"],
                available_vram_gb=available_vram,
            )
            if not flight.safe:
                # When Wan2GP manages memory via its own offloading strategy (wangp_auto),
                # our static VRAM estimate is overly conservative — it doesn't account for
                # sequential model loading, quantized weight sharing, or Wan2GP's built-in
                # --profile memory tiers. Log a warning and proceed; if Wan2GP genuinely
                # runs out of memory its process will fail and that error will surface.
                if profile.offload_strategy == "wangp_auto":
                    logger.warning(
                        "Preflight estimate (%s) — offload strategy is wangp_auto so Wan2GP "
                        "manages memory directly. Proceeding anyway.",
                        flight.message,
                    )
                else:
                    return VideoResult(
                        request_id=request_id,
                        error=flight.message,
                        generation_time_seconds=round(time.time() - start, 2),
                        backend_info={
                            "preflight": "failed",
                            "suggested_profile": flight.suggested_profile,
                            "estimated_vram_gb": flight.estimated_peak_vram_gb,
                        },
                    )

            seed = request.seed if request.seed >= 0 else random.randint(0, 2**32 - 1)
            default_out = Path(settings.storage.output_dir) / "videos" / request_id
            override = request.metadata.get("wangp_output_dir") or request.metadata.get("output_dir")
            output_dir = Path(str(override)) if override else default_out
            output_dir.mkdir(parents=True, exist_ok=True)
            has_start_image = bool(request.input_image_path) and Path(request.input_image_path).exists()
            prompt = request.prompt or (
                "A cinematic scene with sharp focus, stable character identity, stable wardrobe continuity, "
                "coherent background perspective, expressive acting, controlled camera motion, and clear ambient audio."
            )

            task_settings: dict[str, Any] = {
                "model_type": model_type,
                "prompt": prompt,
                "negative_prompt": request.negative_prompt or LTX_NEGATIVE,
                "resolution": f"{final_config['width']}x{final_config['height']}",
                "num_inference_steps": final_config["steps"],
                "video_length": final_config["num_frames"],
                "duration_seconds": max(1, int(round((final_config["num_frames"] - 1) / max(final_config["fps"], 1)))),
                "force_fps": final_config["fps"],
                "audio_guidance_scale": float(request.metadata.get("audio_guidance_scale") or 7.0),
                "seed": seed,
                "output_filename": f"atf_ltx_{request_id}_{seed}",
            }

            if has_start_image:
                task_settings["image_prompt_type"] = "S"
                task_settings["image_start"] = request.input_image_path
                is_continuation = request.metadata.get("start_mode") == "continue_from_last_frame"
                if is_continuation:
                    task_settings["start_image_strength"] = 0.55
                else:
                    task_settings["start_image_strength"] = 0.82

            result = await service.run_task(task_settings, output_dir=output_dir, progress_callback=progress_callback)
            generated_files = [str(Path(path).resolve()) for path in result.generated_files]
            video_files = sorted(path for path in generated_files if Path(path).suffix.lower() in {".mp4", ".webm", ".mkv"})
            audio_files = sorted(path for path in generated_files if Path(path).suffix.lower() in {".aac", ".wav", ".mp3", ".m4a"})

            if not result.success or not video_files:
                message = "; ".join(error.message for error in result.errors) or "Wan2GP did not produce a video."
                return VideoResult(
                    request_id=request_id,
                    error=message,
                    generation_time_seconds=round(time.time() - start, 2),
                )

            # Select the largest video file — Wan2GP can generate numbered variants
            # (file(2).mp4, file(3).mp4 …) across multiple internal retry passes; the
            # largest file represents the most complete generation.
            output_path = max(video_files, key=lambda p: Path(p).stat().st_size)
            requested_output_width = int(request.metadata.get("output_width") or final_config["width"])
            requested_output_height = int(request.metadata.get("output_height") or final_config["height"])
            probe_before_normalization = await self._probe_output_video(output_path)
            normalization: dict[str, Any] = {
                "requested_width": requested_output_width,
                "requested_height": requested_output_height,
                "performed": False,
                "reason": "",
            }
            normalized_output = await self._normalize_output_dimensions(
                output_path=output_path,
                output_dir=output_dir,
                target_width=requested_output_width,
                target_height=requested_output_height,
                probe=probe_before_normalization,
            )
            if normalized_output != output_path:
                normalization["performed"] = True
                normalization["reason"] = "padded_to_requested_resolution"
                normalization["source_path"] = output_path
                output_path = normalized_output
            elif (
                int(probe_before_normalization["width"]) != requested_output_width
                or int(probe_before_normalization["height"]) != requested_output_height
            ):
                normalization["reason"] = "kept_native_output"

            native_audio_present = bool(audio_files)
            audio_path = audio_files[0] if native_audio_present else await self._extract_audio(output_path, output_dir)
            last_frame_path = await self._extract_last_frame(output_path, output_dir)
            probe = await self._probe_output_video(output_path)
            actual_width = int(probe["width"]) or final_config["width"]
            actual_height = int(probe["height"]) or final_config["height"]
            actual_frames = int(probe["frame_count"]) or final_config["num_frames"]
            actual_fps = int(round(float(probe["fps"]))) or final_config["fps"]
            duration = float(probe["duration_seconds"]) or round(
                max(0.0, (actual_frames - 1) / actual_fps if actual_fps else 0.0),
                2,
            )

            return VideoResult(
                request_id=request_id,
                output_path=output_path,
                last_frame_path=last_frame_path,
                duration_seconds=duration,
                fps=actual_fps,
                frame_count=actual_frames,
                width=actual_width,
                height=actual_height,
                seed_used=seed,
                generation_time_seconds=round(time.time() - start, 2),
                backend_info={
                    "backend": str(request.backend or request.metadata.get("backend") or "wangp_ltx23"),
                    "engine": "Wan2GP",
                    "model_type": model_type,
                    "model_label": model_status["label"],
                    "shot_type": request.shot_type,
                    "audio_path": audio_path,
                    "audio_strategy": "native_video_audio" if native_audio_present else "extracted_from_generated_video",
                    "native_audio_present": native_audio_present,
                    "estimated_vram_gb": estimate_vram_usage(
                        profile,
                        final_config["width"],
                        final_config["height"],
                        final_config["num_frames"],
                    ),
                    "quality_preset": quality or "default",
                    "config_requested": requested_config,
                    "config_merged_pre_clamp": merged_config,
                    "config_final": final_config,
                    "config_output_target": {
                        "width": requested_output_width,
                        "height": requested_output_height,
                    },
                    "config_quality_preset": quality_config,
                    "actual_output": {
                        "width": actual_width,
                        "height": actual_height,
                        "frame_count": actual_frames,
                        "fps": actual_fps,
                        "duration_seconds": duration,
                    },
                    "output_normalization": normalization,
                    "profile": profile.name,
                    "disclosure": settings.wangp.disclosure,
                },
            )
        except Exception as exc:
            logger.error("Wan2GP LTX video generation failed: %s", exc, exc_info=True)
            return VideoResult(
                request_id=request_id,
                error=str(exc),
                generation_time_seconds=round(time.time() - start, 2),
            )

    async def _extract_audio(self, video_path: str, output_dir: Path) -> str:
        audio_path = str((output_dir / "native_audio.aac").resolve())
        rc, _, _ = await asyncio.to_thread(
            _run_ffcmd,
            ["ffmpeg", "-y", "-i", video_path, "-vn", "-acodec", "aac", "-b:a", "128k", audio_path],
            60,
        )
        if rc == 0 and Path(audio_path).exists() and Path(audio_path).stat().st_size > 1000:
            return audio_path
        return ""

    async def _extract_last_frame(self, video_path: str, output_dir: Path) -> str:
        last_frame_path = str((output_dir / "last_frame.png").resolve())
        rc, _, _ = await asyncio.to_thread(
            _run_ffcmd,
            ["ffmpeg", "-y", "-sseof", "-0.1", "-i", video_path, "-frames:v", "1", "-q:v", "2", last_frame_path],
            60,
        )
        if rc == 0 and Path(last_frame_path).exists():
            return last_frame_path
        return ""

    async def _normalize_output_dimensions(
        self,
        *,
        output_path: str,
        output_dir: Path,
        target_width: int,
        target_height: int,
        probe: dict[str, float | int | bool],
    ) -> str:
        actual_width = int(probe["width"]) if probe.get("width") else 0
        actual_height = int(probe["height"]) if probe.get("height") else 0
        if actual_width <= 0 or actual_height <= 0:
            return output_path
        if actual_width == target_width and actual_height == target_height:
            return output_path
        if actual_width > target_width or actual_height > target_height:
            return output_path

        padded_output = str((output_dir / f"{Path(output_path).stem}_normalized.mp4").resolve())
        success, error = await asyncio.to_thread(
            _pad_video_to_resolution,
            output_path,
            target_width,
            target_height,
            padded_output,
        )
        if success:
            return padded_output

        logger.warning(
            "Could not normalize Wan2GP output dimensions for %s -> %dx%d: %s",
            output_path,
            target_width,
            target_height,
            error,
        )
        return output_path

    async def _probe_output_video(self, video_path: str) -> dict[str, float | int | bool]:
        rc, stdout, stderr = await asyncio.to_thread(
            _run_ffcmd,
            ["ffmpeg", "-hide_banner", "-i", video_path, "-f", "null", os.devnull],
            120,
        )
        text = "\n".join(part for part in [stdout, stderr] if part)
        if rc not in {0, 1} or not text.strip():
            return {
                "width": 0,
                "height": 0,
                "fps": 0.0,
                "frame_count": 0,
                "duration_seconds": 0.0,
                "has_audio": False,
            }
        return _parse_output_video_stats(text)

