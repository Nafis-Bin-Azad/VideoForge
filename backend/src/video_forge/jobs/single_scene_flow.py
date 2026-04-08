from __future__ import annotations

import asyncio
import json
import logging
import shutil
import time as _time
from datetime import datetime
from pathlib import Path
from typing import Any

from video_forge.assets.lora_manager import LoRAManager
from video_forge.config import get_settings
from video_forge.core.schemas.audio import MuxRequest
from video_forge.core.schemas.generation import ImageRequest, VideoRequest
from video_forge.database import get_db_session
from video_forge.generation.audio.muxer import FFmpegMuxer
from video_forge.generation.audio.subtitle import SubtitleGenerator
from video_forge.generation.image.wangp_image import WanGPImageGenerator
from video_forge.generation.video.ltx_video import LTXVideoGenerator
from video_forge.jobs.artifact_index import build_artifact_file_map, upsert_artifact_index
from video_forge.jobs.event_bus import PipelineEvent, get_event_bus
from video_forge.qc.checker import QualityChecker
from video_forge.qc.video_analyzer import ReviewMode, VideoAnalyzer
from video_forge.scene_specs import FPS, MAX_CLIP_SECONDS, seconds_to_frame_count

logger = logging.getLogger(__name__)


def _safe_copy(src: str | Path, dst: str | Path, *, retries: int = 7) -> None:
    """Copy a file with retries and exponential backoff for Windows file-lock errors."""
    src, dst = Path(src), Path(dst)
    dst.parent.mkdir(parents=True, exist_ok=True)
    delays = [0.5, 1.0, 2.0, 4.0, 8.0, 12.0, 16.0]
    for attempt in range(retries):
        try:
            shutil.copy2(str(src), str(dst))
            return
        except (PermissionError, OSError) as exc:
            if attempt >= retries - 1:
                raise
            delay = delays[min(attempt, len(delays) - 1)]
            logger.warning(
                "File copy blocked (attempt %d/%d, retrying in %.1fs): %s -> %s — %s",
                attempt + 1, retries, delay, src.name, dst.name, exc,
            )
            _time.sleep(delay)


def _safe_move(src: str | Path, dst: str | Path, *, retries: int = 7) -> None:
    """Move a file with retries.  Falls back to copy+delete if cross-device."""
    src, dst = Path(src), Path(dst)
    dst.parent.mkdir(parents=True, exist_ok=True)
    delays = [1.0, 2.0, 4.0, 6.0, 10.0, 14.0, 18.0]
    for attempt in range(retries):
        try:
            shutil.move(str(src), str(dst))
            return
        except (PermissionError, OSError) as exc:
            if attempt >= retries - 1:
                _safe_copy(src, dst)
                try:
                    src.unlink()
                except OSError:
                    pass
                return
            delay = delays[min(attempt, len(delays) - 1)]
            logger.warning(
                "File move blocked (attempt %d/%d, retrying in %.1fs): %s -> %s — %s",
                attempt + 1, retries, delay, src.name, dst.name, exc,
            )
            _time.sleep(delay)


def _base():
    from video_forge.jobs import handlers as base

    return base


def _read_layout_json(ctx: Any, subdir: str, filename: str) -> Any:
    layout = getattr(ctx, "scene_layout", None)
    if layout is None:
        return None
    path = layout.root / subdir / filename
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None


def _persist_clip_progress(ctx: Any) -> None:
    layout = getattr(ctx, "scene_layout", None)
    if layout is None:
        return
    layout.save_json(
        "shots",
        "clip_progress.json",
        {
            "image_outputs": dict(getattr(ctx, "image_outputs", {}) or {}),
            "video_outputs": dict(getattr(ctx, "video_outputs", {}) or {}),
            "last_frame_paths": dict(getattr(ctx, "last_frame_paths", {}) or {}),
            "audio_outputs": dict(getattr(ctx, "audio_outputs", {}) or {}),
            "audio_timeline": list(getattr(ctx, "audio_timeline", []) or []),
            "rendered_shot_ids": list(getattr(ctx, "rendered_shot_ids", []) or []),
            "clip_plan": list(getattr(ctx, "clip_plan", []) or []),
        },
    )


async def handle_still_generation(job_id: str, job: Any) -> dict[str, Any]:
    base = _base()
    await base._free_ollama_for_generation()

    ctx = base._ctx(job_id)
    settings = get_settings()
    generator = WanGPImageGenerator()
    _pc_mod = __import__(
        "video_forge.planning.prompt_compiler",
        fromlist=["PromptCompiler"],
    )
    from video_forge.core.enums import VideoStyle as _VS
    _style_str = getattr(ctx, "style", "realistic")
    _style = _VS(_style_str) if _style_str in ("realistic", "animation") else _VS.REALISTIC
    compiler = _pc_mod.PromptCompiler(_style)

    vision_verifier = None
    try:
        from video_forge.qc.vision_verifier import VisionVerifier

        vision_verifier = VisionVerifier()
        if not await vision_verifier.is_available():
            vision_verifier = None
    except Exception:
        vision_verifier = None
    if vision_verifier is None:
        base._record_degraded(ctx, "image_review_unavailable")

    target_clips = [clip for clip in ctx.clip_plan if str(clip.get("start_mode", "new_anchor")) == "new_anchor"]
    target_shots = [dict(clip.get("source_shot") or {}) for clip in target_clips]
    artifacts: list[dict[str, Any]] = []
    prompts_used: list[dict[str, Any]] = []

    is_fast = getattr(ctx, "fast_path", False)

    # Skip location pack generation for short fast-path videos.
    if not is_fast:
        location_artifacts, location_prompts = await base._generate_location_pack(
            ctx,
            generator,
            compiler,
            vision_verifier,
            target_shots,
        )
        artifacts.extend(location_artifacts)
        prompts_used.extend(location_prompts)

    ctx.image_outputs = dict(ctx.image_outputs or {})
    persisted_progress = _read_layout_json(ctx, "shots", "clip_progress.json") or {}
    for clip_id, path in dict(persisted_progress.get("image_outputs", {}) or {}).items():
        if path and Path(path).exists():
            ctx.image_outputs[str(clip_id)] = str(path)

    still_bus = get_event_bus()
    total_target_clips = len(target_clips)

    for idx, clip in enumerate(target_clips):
        clip_id = str(clip.get("clip_id", f"clip_{idx+1:03d}"))
        shot = dict(clip.get("source_shot") or {})
        shot_type = str(shot.get("shot_type", "medium_two_shot") or "medium_two_shot")
        existing_anchor = str(
            ctx.image_outputs.get(clip_id)
            or clip.get("anchor_path", "")
            or dict(clip.get("artifact_paths", {}) or {}).get("anchor", "")
            or ""
        )
        if existing_anchor and Path(existing_anchor).exists():
            clip["anchor_path"] = existing_anchor
            clip["artifact_paths"] = {
                **dict(clip.get("artifact_paths", {}) or {}),
                "anchor": existing_anchor,
            }
            continue

        ref_paths: list[str] = []

        # For fast-path, use registered character stills as reference images
        # (no location pack is generated).
        if is_fast:
            for char_paths in (ctx.character_stills or {}).values():
                for p in char_paths:
                    if p not in ref_paths and Path(p).exists():
                        ref_paths.append(p)
        else:
            location_ref = base._select_location_reference_for_shot(ctx, shot_type)
            if location_ref and Path(location_ref).exists():
                ref_paths.append(location_ref)
            for char_ref in base._character_reference_paths(ctx, shot):
                if char_ref not in ref_paths:
                    ref_paths.append(char_ref)
        continuation_source = str(clip.get("continuation_source_clip_id", "") or "")
        continuation_frame = ctx.last_frame_paths.get(continuation_source, "")
        if continuation_frame and Path(continuation_frame).exists() and continuation_frame not in ref_paths:
            ref_paths.append(continuation_frame)

        # Fast-path clip plans use "prompt" / "negative_prompt"; full bible plans may use
        # "image_prompt" / "image_negative_prompt". Prefer image_* when set.
        prompt = str(
            clip.get("image_prompt", "")
            or clip.get("prompt", "")
            or ""
        )
        neg_prompt = str(
            clip.get("image_negative_prompt", "")
            or clip.get("negative_prompt", "")
            or ""
        )
        if ctx.scene_bible and not prompt:
            prompt, neg_prompt = compiler.compile_image_prompt(
                shot,
                ctx.scene_bible,
                source_role="clip_anchor",
            )
        if ctx.scene_bible and not prompt:
            prompt, neg_prompt = compiler.compile_shot_prompt(
                shot,
                ctx.scene_bible,
                concept=str(getattr(ctx, "concept", "") or ""),
            )
        if not prompt.strip():
            from video_forge.planning.prompt_builder import StillPromptBuilder
            concept = str(getattr(ctx, "concept", "") or "").strip()
            char_cards = list((ctx.character_registry or {}).values()) or None
            prompt, neg_prompt = StillPromptBuilder().build(concept, char_cards)
            logger.warning(
                "Clip %s had no image prompt after compilation — built Animagine tags from concept",
                clip_id,
            )
        if not neg_prompt.strip():
            neg_prompt = str(shot.get("negative_prompt", "") or "")

        img_meta: dict[str, Any] = {}
        if ctx.scene_layout:
            still_subdir = ctx.scene_layout.stills_dir / clip_id
            still_subdir.mkdir(parents=True, exist_ok=True)
            img_meta["wangp_output_dir"] = str(still_subdir)

        # Resolve character LoRA files and trigger words from registered character cards.
        req_lora_ids: list[str] = []
        req_lora_strengths: dict[str, float] = {}
        lora_paths_map: dict[str, str] = {}
        if ctx.character_registry:
            lora_manager = LoRAManager()
            async with get_db_session() as session:
                for card in ctx.character_registry.values():
                    if not card.lora_id:
                        continue
                    lora_entry = await lora_manager.get(session, card.lora_id)
                    if lora_entry and Path(lora_entry.path).exists():
                        req_lora_ids.append(lora_entry.lora_id)
                        req_lora_strengths[lora_entry.lora_id] = card.lora_strength
                        lora_paths_map[lora_entry.lora_id] = lora_entry.path
                        for word in lora_entry.trigger_words or []:
                            if word and word not in prompt:
                                prompt = f"{word}, {prompt}"
                        logger.info(
                            "Still generation: applying LoRA '%s' (strength=%.2f) for character '%s'",
                            lora_entry.name, card.lora_strength, card.name,
                        )
        if lora_paths_map:
            img_meta["lora_paths"] = lora_paths_map

        from video_forge.planning.prompt_builder import validate_and_enhance_prompt
        prompt, img_fixes = validate_and_enhance_prompt(prompt, "image")
        if img_fixes:
            logger.info("Image prompt quality gate fixes for %s: %s", clip_id, "; ".join(img_fixes))

        request = ImageRequest(
            prompt=prompt,
            negative_prompt=neg_prompt,
            width=int(ctx.render_specs.get("width") or settings.image.default_width),
            height=int(ctx.render_specs.get("height") or settings.image.default_height),
            steps=settings.image.default_steps,
            cfg_scale=settings.image.default_cfg_scale,
            sampler=settings.image.default_sampler,
            scheduler=settings.image.default_scheduler,
            seed=-1,
            reference_image_paths=ref_paths,
            lora_ids=req_lora_ids,
            lora_strengths=req_lora_strengths,
            workflow_template=settings.image.still_workflow_template,
            metadata=img_meta,
        )

        _still_clip_id = clip_id

        def _still_progress(step: int, total: int, line: str) -> None:
            base_frac = idx / max(total_target_clips, 1)
            step_frac = step / max(total, 1) / max(total_target_clips, 1)
            still_bus.emit_sync(PipelineEvent(
                job_id=job_id,
                event_type="video_progress",
                data={
                    "clip_id": _still_clip_id,
                    "step": step,
                    "total_steps": total,
                    "percentage": round((base_frac + step_frac) * 100, 1),
                    "detail": f"Still {idx + 1}/{total_target_clips}: step {step}/{total}",
                    "stage": "still_generation",
                },
            ))

        result = await generator.generate(request, progress_callback=_still_progress)
        if result.error or not result.output_paths:
            logger.error("Anchor generation failed for %s: %s", clip_id, result.error)
            continue

        anchor_path = result.output_paths[0]
        if vision_verifier:
            try:
                review = await vision_verifier.review_image(
                    anchor_path,
                    intended_prompt=prompt,
                    scene_location=ctx.scene_bible.location.prompt_description if ctx.scene_bible else "",
                    intended_emotion=shot.get("emotional_beat", ""),
                    intended_shot_type=shot_type,
                )
                if not review.passed:
                    base._record_degraded(ctx, "anchor_review_soft_fail")
            except Exception:
                pass

        original_path = Path(anchor_path)
        meaningful_name = f"{clip_id}_{base._slugify(shot_type, max_words=3, max_len=25)}_{ctx.scene_slug}.png"
        renamed_path = original_path.parent / meaningful_name
        try:
            shutil.move(str(original_path), str(renamed_path))
        except Exception:
            renamed_path = original_path

        clip["anchor_path"] = str(renamed_path)
        clip["artifact_paths"] = {**dict(clip.get("artifact_paths", {}) or {}), "anchor": str(renamed_path)}
        ctx.image_outputs[clip_id] = str(renamed_path)
        ctx.last_frame_paths[clip_id] = str(renamed_path)
        _persist_clip_progress(ctx)

        await still_bus.emit_artifact(job_id, "scene_keyframe", str(renamed_path), name=meaningful_name, role=f"Clip anchor for {clip_id}")

        artifacts.append(
            {
                "name": meaningful_name,
                "path": str(renamed_path),
                "type": "scene_keyframe",
                "role": f"Clip anchor ({clip.get('anchor_strategy', 'character_ref_plus_location')})",
                "shot_id": clip_id,
                "clip_id": clip_id,
                "prompt": prompt[:220],
            }
        )
        prompts_used.append(
            {
                "clip_id": clip_id,
                "clip_number": idx + 1,
                "shot_type": shot_type,
                "prompt": prompt[:300],
                "negative": neg_prompt[:180],
            }
        )

    ctx.artifacts.extend(artifacts)
    ctx.prompts_used.extend(prompts_used)
    if ctx.scene_layout:
        ctx.scene_layout.save_json("location-pack", "location_pack.json", ctx.location_pack)
        ctx.scene_layout.save_json(
            "shots",
            "clip_asset_map.json",
            {
                clip.get("clip_id", f"clip_{idx}"): {
                    "start_mode": clip.get("start_mode", "new_anchor"),
                    "anchor_strategy": clip.get("anchor_strategy", "character_ref_plus_location"),
                    "anchor_path": ctx.image_outputs.get(clip.get("clip_id", ""), ""),
                    "background_reference": base._select_location_reference_for_shot(
                        ctx,
                        (clip.get("source_shot") or {}).get("shot_type", "medium_two_shot"),
                    ),
                    "character_reference_paths": base._character_reference_paths(
                        ctx,
                        dict(clip.get("source_shot") or {}),
                    ),
                }
                for idx, clip in enumerate(ctx.clip_plan)
            },
        )

    if target_clips and not ctx.image_outputs:
        return {"error": "Still generation failed: no fresh anchor stills were produced for the clip plan."}

    return {
        "summary": f"Generated {len(ctx.image_outputs)}/{len(target_clips)} clip anchor still(s)",
        "images_generated": len(ctx.image_outputs),
        "anchors_required": len(target_clips),
        "story_driven_multi_clip": ctx.story_driven_multi_clip,
        "render_specs": dict(ctx.render_specs),
        "image_outputs": dict(ctx.image_outputs),
        "location_pack": dict(ctx.location_pack),
        "clip_plan": ctx.clip_plan,
        "artifacts": artifacts,
        "prompts_used": prompts_used,
        "output_dir": str(ctx.scene_layout.root) if ctx.scene_layout else "",
        "fallback_used": ctx.is_degraded,
        "fallback_reason": ", ".join(ctx.degraded_reasons),
    }


async def handle_video_generation(job_id: str, job: Any) -> dict[str, Any]:
    base = _base()
    await base._free_ollama_for_generation()

    ctx = base._ctx(job_id)
    if not ctx.clip_plan:
        return {"error": "Video generation cannot proceed because the clip plan is empty."}

    generator = LTXVideoGenerator()
    review_mode_name = str(ctx.scene_input.get("validation_mode", "balanced") or "balanced").lower()
    try:
        analyzer = VideoAnalyzer(review_mode=ReviewMode(review_mode_name))
    except Exception:
        analyzer = VideoAnalyzer(review_mode=ReviewMode.BALANCED)

    persisted_progress = _read_layout_json(ctx, "shots", "clip_progress.json") or {}
    ctx.video_outputs = {
        **dict(persisted_progress.get("video_outputs", {}) or {}),
        **dict(ctx.video_outputs or {}),
    }
    ctx.last_frame_paths = {
        **dict(persisted_progress.get("last_frame_paths", {}) or {}),
        **dict(ctx.last_frame_paths or {}),
    }
    ctx.audio_outputs = {
        **dict(persisted_progress.get("audio_outputs", {}) or {}),
        **dict(ctx.audio_outputs or {}),
    }
    ctx.audio_timeline = list(persisted_progress.get("audio_timeline", []) or ctx.audio_timeline or [])
    ctx.rendered_shot_ids = list(persisted_progress.get("rendered_shot_ids", []) or ctx.rendered_shot_ids or [])
    artifacts: list[dict[str, Any]] = []
    prompts_used: list[dict[str, Any]] = []
    validation_entries: list[dict[str, Any]] = []
    cumulative_time = sum(float(entry.get("duration", 0.0) or 0.0) for entry in ctx.audio_timeline)

    bus = get_event_bus()
    total_clips = len(ctx.clip_plan)

    for idx, clip in enumerate(ctx.clip_plan):
        clip_id = str(clip.get("clip_id", f"clip_{idx+1:03d}"))
        shot = dict(clip.get("source_shot") or {})
        shot_type = str(shot.get("shot_type", "medium_two_shot") or "medium_two_shot")
        start_mode = str(clip.get("start_mode", "new_anchor") or "new_anchor")
        continuation_source = str(clip.get("continuation_source_clip_id", "") or "")
        existing_video = str(
            ctx.video_outputs.get(clip_id)
            or dict(clip.get("artifact_paths", {}) or {}).get("video", "")
            or ""
        )
        if existing_video and Path(existing_video).exists():
            if clip_id not in ctx.rendered_shot_ids:
                ctx.rendered_shot_ids.append(clip_id)
            continue

        await bus.emit_progress(
            job_id, 0.0,
            stage="video_generation",
            detail=f"Generating clip {idx + 1}/{total_clips}: {clip_id}",
        )
        # ── Resolve source image: ALWAYS image-to-video ──
        # Clip 1: anchor still (text-to-image from prompt, generated in still_generation).
        # Clip 2+: last frame extracted from the previous clip's video output.
        # If neither is available the clip cannot proceed — never fall back to text-to-video.
        source_image_path = ""
        if start_mode == "continue_from_last_frame":
            source_image_path = str(ctx.last_frame_paths.get(continuation_source, "") or "")
        if not source_image_path or not Path(source_image_path).exists():
            source_image_path = str(ctx.image_outputs.get(clip_id, "") or clip.get("anchor_path", "") or "")
        if not source_image_path or not Path(source_image_path).exists():
            # Skip this clip rather than aborting the entire job.  Logging a degraded
            # reason lets the caller know what happened while allowing other clips to render.
            reason = (
                f"clip_{clip_id}_missing_source_image"
            )
            base._record_degraded(ctx, reason)
            logger.warning(
                "Clip %s: no source image found — skipping clip. "
                "clip_1 needs an anchor still, subsequent clips need the last frame from the prior clip.",
                clip_id,
            )
            continue

        target_seconds = MAX_CLIP_SECONDS
        video_meta: dict[str, Any] = {
            "model_type": get_settings().wangp.video_model_type,
            "quality_preset": ctx.quality_preset,
            "resolution": ctx.resolution,
            "aspect_ratio": ctx.aspect_ratio,
            "video_length": ctx.video_length,
            "output_width": int(ctx.render_specs.get("width") or 1280),
            "output_height": int(ctx.render_specs.get("height") or 720),
            "audio_guidance_scale": 7.0,
            "native_audio": True,
            "clip_id": clip_id,
            "current_clip_index": idx + 1,
            "current_clip_total": len(ctx.clip_plan),
            "start_mode": start_mode,
            "text_to_video": False,
        }
        if ctx.scene_layout:
            vdir = ctx.scene_layout.videos_dir / clip_id
            vdir.mkdir(parents=True, exist_ok=True)
            video_meta["wangp_output_dir"] = str(vdir)

        logger.info(
            "Clip %s: image-to-video with source_image=%s (start_mode=%s)",
            clip_id, Path(source_image_path).name, start_mode,
        )
        from video_forge.planning.prompt_builder import validate_and_enhance_prompt
        vid_prompt = str(clip.get("prompt", "") or shot.get("prompt", ""))
        vid_prompt, vid_fixes = validate_and_enhance_prompt(vid_prompt, "video", target_seconds)
        if vid_fixes:
            logger.info("Video prompt quality gate notes for %s: %s", clip_id, "; ".join(vid_fixes))

        request = VideoRequest(
            input_image_path=source_image_path,
            prompt=vid_prompt,
            negative_prompt=str(clip.get("negative_prompt", "") or shot.get("negative_prompt", "")),
            shot_type=shot_type,
            acting_intensity=float(shot.get("acting_intensity", 0.5) or 0.5),
            width=int(ctx.render_specs.get("width") or 1280),
            height=int(ctx.render_specs.get("height") or 720),
            fps=int(ctx.render_specs.get("fps") or FPS),
            num_frames=seconds_to_frame_count(target_seconds, fps=int(ctx.render_specs.get("fps") or FPS)),
            metadata=video_meta,
        )

        best_result = None
        metadata = dict(request.metadata)
        preset = {"steps": 8, "num_frames": request.num_frames}
        clip_failed = False
        max_clip_attempts = 5

        _vid_clip_id = clip_id
        _vid_idx = idx

        def _video_progress(step: int, total: int, line: str) -> None:
            base_frac = _vid_idx / max(total_clips, 1)
            step_frac = step / max(total, 1) / max(total_clips, 1)
            bus.emit_sync(PipelineEvent(
                job_id=job_id,
                event_type="video_progress",
                data={
                    "clip_id": _vid_clip_id,
                    "step": step,
                    "total_steps": total,
                    "percentage": round((base_frac + step_frac) * 100, 1),
                    "detail": f"Clip {_vid_idx + 1}/{total_clips}: step {step}/{total}",
                    "stage": "video_generation",
                },
            ))

        for attempt in range(max_clip_attempts):
            result = await generator.generate(request, progress_callback=_video_progress)
            if result.error or not result.output_path:
                if attempt < max_clip_attempts - 1:
                    # Escalate only inference steps / cfg — NEVER change width,
                    # height, or num_frames.  All clips must share the same
                    # resolution so FFmpeg stream-copy concatenation works.
                    request, metadata = base._escalate_video_request_on_failure(
                        request, metadata, min(attempt, 3), preset
                    )
                    # Restore original dimensions in case _escalate changed them.
                    orig_w = int(ctx.render_specs.get("width") or 1280)
                    orig_h = int(ctx.render_specs.get("height") or 720)
                    if request.width != orig_w or request.height != orig_h:
                        metadata["output_width"] = orig_w
                        metadata["output_height"] = orig_h
                        request = base._make_retry_video_request(
                            request,
                            prompt=request.prompt,
                            negative_prompt=request.negative_prompt,
                            metadata=metadata,
                            num_frames=request.num_frames,
                            width=orig_w,
                            height=orig_h,
                        )
                    logger.warning(
                        "Clip %s attempt %d/%d failed: %s — retrying",
                        clip_id, attempt + 1, max_clip_attempts, result.error,
                    )
                    continue
                logger.warning(
                    "Clip %s failed after %d attempts: %s — skipping",
                    clip_id, max_clip_attempts, result.error,
                )
                clip_failed = True
                break
            analysis = await analyzer.analyze(result.output_path, expected_duration=target_seconds)
            validation_entries.append(
                {
                    "clip_id": clip_id,
                    "path": result.output_path,
                    "basic_qc": "pass" if analysis.passed else "fail",
                    "video_analysis_passed": analysis.passed,
                    "video_analysis_score": analysis.score,
                    "rejection_reasons": analysis.rejection_reasons,
                    "suggestions": analysis.suggestions,
                    "start_mode": start_mode,
                }
            )
            best_result = result
            if analysis.passed:
                clip["review_state"] = "approved"
                break
            if attempt < max_clip_attempts - 1:
                request, metadata = base._adjust_video_request(
                    request, metadata, analysis, min(attempt, 2), preset
                )
        if clip_failed or best_result is None or not best_result.output_path:
            base._record_degraded(ctx, f"clip_{clip_id}_skipped")
            continue

        original_path = Path(best_result.output_path)
        meaningful_name = (
            f"{clip_id}_{base._slugify(shot_type, max_words=3, max_len=25)}_"
            f"{ctx.scene_slug}_{base._timestamp_tag()}.mp4"
        )
        renamed_path = original_path.parent / meaningful_name
        try:
            shutil.move(str(original_path), str(renamed_path))
        except Exception:
            renamed_path = original_path

        last_frame_path = best_result.last_frame_path
        if not last_frame_path or not Path(last_frame_path).exists():
            inferred = str(renamed_path.parent / f"{renamed_path.stem}_last_frame.png")
            if await base._extract_last_frame_ffmpeg(str(renamed_path), inferred):
                last_frame_path = inferred

        # Determine whether a subsequent clip depends on this clip's last frame.
        next_clips_need_last_frame = any(
            str(c.get("continuation_source_clip_id", "") or "") == clip_id
            and str(c.get("start_mode", "") or "") == "continue_from_last_frame"
            for c in ctx.clip_plan
        )

        if not last_frame_path or not Path(last_frame_path).exists():
            if next_clips_need_last_frame:
                # The continuation chain is broken. Try a near-end seek (sseof)
                # to grab a frame close to the video's last second.
                near_end_path = str(renamed_path.parent / f"{renamed_path.stem}_nearend_frame.png")
                near_end_cmd = [
                    "ffmpeg", "-y",
                    "-sseof", "-1.0",
                    "-i", str(renamed_path),
                    "-frames:v", "1",
                    "-update", "1",
                    near_end_path,
                ]
                from video_forge.generation.audio.muxer import _run_ffmpeg as _mux_ffmpeg
                rc_ne, _, _ = await asyncio.to_thread(_mux_ffmpeg, near_end_cmd, 30)
                if rc_ne == 0 and Path(near_end_path).exists():
                    last_frame_path = near_end_path
                    logger.warning(
                        "Clip %s: primary last-frame extraction failed; using near-end frame "
                        "as continuation source for subsequent clips.",
                        clip_id,
                    )
                else:
                    base._record_degraded(ctx, f"clip_{clip_id}_last_frame_missing")
                    logger.error(
                        "Clip %s: could not extract last frame via any method — "
                        "continuation clips depending on this clip will fall back to text-to-video.",
                        clip_id,
                    )
            else:
                logger.info("Clip %s: last frame not extracted (no continuation clips depend on it).", clip_id)

        native_audio = str((best_result.backend_info or {}).get("audio_path", "") or "")
        if native_audio and Path(native_audio).exists():
            ctx.audio_outputs[clip_id] = native_audio
        else:
            base._record_degraded(ctx, "native_audio_unavailable")

        ctx.video_outputs[clip_id] = str(renamed_path)
        if last_frame_path and Path(last_frame_path).exists():
            ctx.last_frame_paths[clip_id] = last_frame_path
        ctx.rendered_shot_ids.append(clip_id)
        clip["artifact_paths"] = {
            **dict(clip.get("artifact_paths", {}) or {}),
            "video": str(renamed_path),
            "last_frame": last_frame_path,
            "audio": native_audio,
        }
        _persist_clip_progress(ctx)

        await bus.emit_clip_completed(job_id, clip_id, str(renamed_path), last_frame_path=last_frame_path or "")
        await bus.emit_artifact(job_id, "video_segment", str(renamed_path), name=meaningful_name, role=f"Story clip {idx + 1}")
        if last_frame_path:
            await bus.emit_artifact(job_id, "continuation_frame", last_frame_path, name=Path(last_frame_path).name, role=f"Last frame for {clip_id}")
        clip_progress = (idx + 1) / total_clips
        await bus.emit_progress(job_id, clip_progress, stage="video_generation", detail=f"Completed clip {idx + 1}/{total_clips}")

        duration = float(best_result.duration_seconds or target_seconds)
        ctx.audio_timeline.append(
            {
                "shot_id": clip_id,
                "clip_id": clip_id,
                "start_time": cumulative_time,
                "end_time": cumulative_time + duration,
                "duration": duration,
                "audio_line": str(clip.get("audio_line", "") or ""),
                "dialogue_line": str(clip.get("audio_line", "") or ""),
                "speaker": str(clip.get("speaker", "") or ""),
                "native_audio_path": native_audio,
                "source_image_path": source_image_path,
            }
        )
        cumulative_time += duration

        artifacts.append(
            {
                "name": meaningful_name,
                "path": str(renamed_path),
                "type": "video_segment",
                "role": f"Story clip {idx + 1}",
                "shot_id": clip_id,
                "clip_id": clip_id,
                "duration": duration,
                "start_mode": start_mode,
            }
        )
        if last_frame_path:
            artifacts.append(
                {
                    "name": Path(last_frame_path).name,
                    "path": last_frame_path,
                    "type": "continuation_frame",
                    "role": f"Last frame for {clip_id}",
                    "shot_id": clip_id,
                    "clip_id": clip_id,
                }
            )
        prompts_used.append(
            {
                "clip_id": clip_id,
                "clip_number": idx + 1,
                "shot_type": shot_type,
                "start_mode": start_mode,
                "prompt": request.prompt[:320],
                "negative": request.negative_prompt[:220],
            }
        )

    ctx.artifacts.extend(artifacts)
    ctx.prompts_used.extend(prompts_used)
    if ctx.scene_layout:
        ctx.scene_layout.save_json("json-flow", "clip_plan.json", ctx.clip_plan)
        ctx.scene_layout.save_json("shots", "last_frame_paths.json", ctx.last_frame_paths)

    generated_count = len(ctx.video_outputs)
    if generated_count == 0 and len(ctx.clip_plan) > 0:
        reasons = ", ".join(ctx.degraded_reasons) or "unknown"
        return {
            "error": f"All {len(ctx.clip_plan)} clip(s) failed after {max_clip_attempts} attempts each — {reasons}",
            "generated": 0,
            "clip_plan": ctx.clip_plan,
            "fallback_used": True,
            "fallback_reason": reasons,
        }

    return {
        "summary": f"Generated {generated_count} story clip(s) with Wan2GP LTX native audio",
        "generated": generated_count,
        "clip_plan": ctx.clip_plan,
        "video_outputs": dict(ctx.video_outputs),
        "last_frame_paths": dict(ctx.last_frame_paths),
        "audio_timeline": list(ctx.audio_timeline),
        "native_audio": True,
        "current_clip_total": len(ctx.clip_plan),
        "story_driven_multi_clip": ctx.story_driven_multi_clip,
        "render_specs": dict(ctx.render_specs),
        "artifacts": artifacts,
        "prompts_used": prompts_used,
        "validation": validation_entries,
        "fallback_used": ctx.is_degraded,
        "fallback_reason": ", ".join(ctx.degraded_reasons),
    }


async def handle_video_verification(job_id: str, job: Any) -> dict[str, Any]:
    base = _base()
    ctx = base._ctx(job_id)
    if not ctx.video_outputs:
        return {"summary": "No videos to verify", "verified": 0}

    checker = QualityChecker()
    review_mode_name = str(ctx.scene_input.get("validation_mode", "balanced") or "balanced").lower()
    try:
        analyzer = VideoAnalyzer(review_mode=ReviewMode(review_mode_name))
    except Exception:
        analyzer = VideoAnalyzer(review_mode=ReviewMode.BALANCED)

    issues: list[dict[str, Any]] = []
    results: list[dict[str, Any]] = []
    for clip in ctx.clip_plan:
        clip_id = str(clip.get("clip_id", "") or "")
        path = ctx.video_outputs.get(clip_id, "")
        if not path:
            continue
        vid_issues = await checker.check_video(path)
        if vid_issues:
            issues.extend([{"clip_id": clip_id, **issue.to_dict()} for issue in vid_issues])
        analysis = await analyzer.analyze(path, expected_duration=float(clip.get("target_duration_seconds") or 0))
        entry = {
            "clip_id": clip_id,
            "path": path,
            "basic_qc": "pass" if not vid_issues else "fail",
            "basic_issues": len(vid_issues),
            "video_analysis_passed": analysis.passed,
            "video_analysis_score": analysis.score,
            "checks": analysis.checks,
            "start_mode": clip.get("start_mode", "new_anchor"),
        }
        if not analysis.passed:
            entry["rejection_reasons"] = analysis.rejection_reasons
            entry["suggestions"] = analysis.suggestions
            for reason in analysis.rejection_reasons:
                issues.append(
                    {
                        "clip_id": clip_id,
                        "check_type": "video_analysis",
                        "path": path,
                        "message": reason,
                        "severity": "error",
                    }
                )
        results.append(entry)

    passed = sum(1 for result in results if result.get("basic_qc") == "pass" and result.get("video_analysis_passed", True))
    return {
        "summary": f"Verified {len(results)} story clip(s): {passed} passed",
        "verified": len(results),
        "passed": passed,
        "failed": len(results) - passed,
        "clips_planned": len(ctx.clip_plan),
        "rendered_clips": len(ctx.video_outputs),
        "issues_found": len(issues),
        "issues": issues[:20],
        "validation": results,
        "story_driven_multi_clip": ctx.story_driven_multi_clip,
        "fallback_used": ctx.is_degraded,
        "fallback_reason": ", ".join(ctx.degraded_reasons),
    }


async def handle_subtitle_generation(job_id: str, job: Any) -> dict[str, Any]:
    base = _base()
    ctx = base._ctx(job_id)
    if not ctx.audio_timeline:
        return {"subtitles_generated": 0}

    generator = SubtitleGenerator()
    if ctx.scene_bible:
        track = generator.generate_from_scene_timeline(ctx.audio_timeline, ctx.scene_bible)
    else:
        track = generator.generate_from_timeline(ctx.audio_timeline)
    if not track or not track.entries:
        return {"subtitles_generated": 0}

    subtitle_target = (
        ctx.scene_layout.artifact_path("subtitles", f"{ctx.scene_slug or job_id}_scene.srt")
        if ctx.scene_layout
        else Path(get_settings().storage.output_dir) / "subtitles" / f"{job_id}.srt"
    )
    subtitle_target.parent.mkdir(parents=True, exist_ok=True)
    subtitle_target.write_text(track.to_srt(), encoding="utf-8")
    ctx.subtitle_path = str(subtitle_target)
    if ctx.scene_layout:
        ctx.scene_layout.save_json(
            "subtitles",
            "subtitle_track.json",
            {
                "path": ctx.subtitle_path,
                "entries": [entry.model_dump() for entry in track.entries],
            },
        )
    return {"subtitles_generated": len(track.entries), "path": ctx.subtitle_path}


def _scan_for_video_files(search_root: Path) -> list[str]:
    """Return absolute paths to any video files found under *search_root*, newest first."""
    video_exts = {".mp4", ".mkv", ".webm"}
    found: list[tuple[float, str]] = []
    try:
        for p in search_root.rglob("*"):
            if p.is_file() and p.suffix.lower() in video_exts:
                found.append((p.stat().st_mtime, str(p)))
    except Exception:
        pass
    found.sort(key=lambda x: x[0], reverse=True)
    return [path for _, path in found]


async def handle_muxing(job_id: str, job: Any) -> dict[str, Any]:
    base = _base()
    ctx = base._ctx(job_id)
    muxer = FFmpegMuxer()
    ordered_clip_ids = [
        str(clip.get("clip_id", "") or "")
        for clip in ctx.clip_plan
        if str(clip.get("clip_id", "") or "") in ctx.video_outputs
    ]
    video_paths = [ctx.video_outputs[clip_id] for clip_id in ordered_clip_ids]
    if not video_paths:
        # Fallback: scan ONLY the current job's pipeline folder so we never
        # accidentally pick up files from a different job run.
        found_videos: list[str] = []
        if ctx.scene_layout and ctx.scene_layout.root.exists():
            found_videos = _scan_for_video_files(ctx.scene_layout.root)
        if found_videos:
            logger.warning(
                "handle_muxing: ctx.video_outputs was empty — found %d video file(s) in job folder; "
                "using the newest one as base_video.",
                len(found_videos),
            )
            video_paths = [found_videos[0]]
            ctx.video_outputs["clip_001"] = found_videos[0]
        else:
            return {"error": "No video clips produced; muxing cannot proceed."}

    if ctx.scene_layout:
        working_dir = ctx.scene_layout.final_dir
        working_dir.mkdir(parents=True, exist_ok=True)
    else:
        working_dir = Path(video_paths[0]).resolve().parent if video_paths else Path(get_settings().storage.output_dir)
        working_dir.mkdir(parents=True, exist_ok=True)

    # For a single clip, skip the concat step entirely (avoids re-encode and
    # reduces the chance of WinError 32 file-lock failures on Windows).
    if len(video_paths) == 1:
        base_video = await muxer.ensure_mp4(video_paths[0])
    else:
        concat_target = str(working_dir / f"{job_id}_story_concat.mp4")
        concat_result = await muxer.concatenate_videos(video_paths, concat_target)
        if concat_result.error or not concat_result.output_path:
            return {"error": concat_result.error or "Could not concatenate story clips."}
        base_video = concat_result.output_path

    has_native_audio = bool(ctx.audio_outputs)

    if ctx.subtitle_path and Path(ctx.subtitle_path).exists():
        mux_target = str(working_dir / f"{job_id}_story_final.mp4")
        mux_result = await muxer.mux(
            MuxRequest(
                video_path=base_video,
                subtitle_path=ctx.subtitle_path,
                output_path=mux_target,
                output_format="mp4",
            )
        )
        if mux_result.error:
            ctx.mux_output = base_video
            return {
                "output_path": ctx.mux_output,
                "has_audio": has_native_audio,
                "has_subtitles": False,
                "mux_error": mux_result.error,
            }
        ctx.mux_output = mux_result.output_path
        return {"output_path": ctx.mux_output, "has_audio": has_native_audio, "has_subtitles": True}

    ctx.mux_output = base_video
    return {"output_path": ctx.mux_output, "has_audio": has_native_audio, "has_subtitles": False}


async def handle_qc(job_id: str, job: Any) -> dict[str, Any]:
    base = _base()
    ctx = base._ctx(job_id)
    checker = QualityChecker()
    all_issues = []
    for path in ctx.image_outputs.values():
        issues = await checker.check_image(path)
        all_issues.extend([issue.to_dict() for issue in issues])
    for path in ctx.video_outputs.values():
        issues = await checker.check_video(path)
        all_issues.extend([issue.to_dict() for issue in issues])
    if ctx.mux_output:
        issues = await checker.check_video(ctx.mux_output)
        all_issues.extend([issue.to_dict() for issue in issues])
    ctx.qc_results = all_issues
    return {
        "total_issues": len(all_issues),
        "issues": all_issues[:20],
        "story_driven_multi_clip": ctx.story_driven_multi_clip,
        "fallback_used": ctx.is_degraded,
        "fallback_reason": ", ".join(ctx.degraded_reasons),
    }


async def handle_finalization(job_id: str, job: Any) -> dict[str, Any]:
    base = _base()
    ctx = base._ctx(job_id)
    settings = get_settings()
    layout = ctx.scene_layout
    if layout is None:
        from video_forge.jobs.scene_layout import SceneOutputLayout

        layout = SceneOutputLayout(
            settings.storage.output_dir,
            ctx.scene_slug or job_id[:8],
            concept=ctx.concept or None,
        )
        ctx.scene_layout = layout

    await asyncio.sleep(2.0)

    # Copy individual clip files to short-scenes/ BEFORE moving mux_output.
    # For a single-clip run, ctx.mux_output == ctx.video_outputs["clip_001"]
    # (same file), so if we moved first the source would already be gone and
    # the copy would fail silently.
    for path in ctx.video_outputs.values():
        src = Path(path)
        if src.exists():
            _safe_copy(src, layout.artifact_path("short-scenes", src.name))

    if ctx.mux_output and Path(ctx.mux_output).exists():
        final_name = f"scene_{ctx.scene_slug}_{base._timestamp_tag()}.mp4"
        final_dest = layout.artifact_path("final-output", final_name)
        _safe_move(ctx.mux_output, str(final_dest))
        ctx.mux_output = str(final_dest)
    elif not ctx.mux_output or not Path(ctx.mux_output).exists():
        # Fallback: use the largest available clip from video_outputs.
        best_candidate: Path | None = None
        best_size = 0
        for candidate in ctx.video_outputs.values():
            p = Path(candidate)
            if p.exists() and p.stat().st_size > best_size:
                best_candidate = p
                best_size = p.stat().st_size
        if best_candidate is None:
            # Last resort: scan the short-scenes folder.
            for candidate in _scan_for_video_files(layout.root):
                p = Path(candidate)
                if "final-output" not in str(p) and p.stat().st_size > best_size:
                    best_candidate = p
                    best_size = p.stat().st_size
        if best_candidate is not None:
            final_name = f"scene_{ctx.scene_slug}_{base._timestamp_tag()}.mp4"
            final_dest = layout.artifact_path("final-output", final_name)
            _safe_copy(best_candidate, final_dest)
            ctx.mux_output = str(final_dest)
            logger.warning(
                "handle_finalization: mux_output was absent — "
                "using largest available clip as final output: %s (%d KB)",
                best_candidate.name, best_size // 1024,
            )

    for path in ctx.image_outputs.values():
        src = Path(path)
        if src.exists():
            _safe_copy(src, layout.artifact_path("stills", src.name))
    for paths in ctx.character_stills.values():
        for path in paths:
            src = Path(path)
            if src.exists():
                _safe_copy(src, layout.artifact_path("characters", src.name))
    for path in ctx.location_pack.values():
        src = Path(path)
        if src.exists():
            _safe_copy(src, layout.artifact_path("location-pack", src.name))
    for path in ctx.audio_outputs.values():
        src = Path(path)
        if src.exists():
            _safe_copy(src, layout.artifact_path("audio", src.name))
    if ctx.subtitle_path and Path(ctx.subtitle_path).exists():
        _safe_copy(ctx.subtitle_path, layout.artifact_path("subtitles", Path(ctx.subtitle_path).name))

    if ctx.scene_bible:
        layout.save_json(
            "scripts",
            "scene_bible.json",
            ctx.scene_bible.model_dump() if hasattr(ctx.scene_bible, "model_dump") else {},
        )
    if ctx.expanded_story:
        layout.save_json("scripts", "expanded_story.json", {"story": ctx.expanded_story, "genre_tags": ctx.genre_tags})
    if ctx.shots:
        layout.save_json("json-flow", "shot_plans.json", ctx.shots)
    if ctx.clip_plan:
        layout.save_json("json-flow", "clip_plan.json", ctx.clip_plan)
    if ctx.render_specs:
        layout.save_json("json-flow", "render_specs.json", ctx.render_specs)
    if ctx.qc_results:
        layout.save_json("reviews", "qc_results.json", ctx.qc_results)
    if ctx.location_pack:
        layout.save_json("location-pack", "location_pack.json", ctx.location_pack)

    manifest = {
        "job_id": job_id,
        "scene_slug": ctx.scene_slug,
        "concept": ctx.concept,
        "scene_input": ctx.scene_input,
        "resolution": ctx.resolution,
        "aspect_ratio": ctx.aspect_ratio,
        "video_length": ctx.video_length,
        "render_specs": ctx.render_specs,
        "story_driven_multi_clip": ctx.story_driven_multi_clip,
        "target_duration": ctx.target_duration,
        "planned_shots": len(ctx.shots),
        "planned_clips": len(ctx.clip_plan),
        "rendered_clips": len(ctx.video_outputs),
        "rendered_clip_ids": list(ctx.rendered_shot_ids),
        "images": dict(ctx.image_outputs),
        "character_stills": dict(ctx.character_stills),
        "location_pack": dict(ctx.location_pack),
        "videos": dict(ctx.video_outputs),
        "audio": dict(ctx.audio_outputs),
        "subtitles": ctx.subtitle_path,
        "final_output": ctx.mux_output,
        "clip_plan": ctx.clip_plan,
        "degraded": ctx.is_degraded,
        "degraded_reasons": ctx.degraded_reasons,
        "validated": (not ctx.is_degraded) and len(ctx.qc_results) == 0,
        "qc_issues": len(ctx.qc_results),
        "all_artifacts": ctx.artifacts,
    }
    manifest_path = layout.root / "manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    artifact_map = build_artifact_file_map(manifest, manifest_path.parent)
    upsert_artifact_index(settings.storage.output_dir, job_id, artifact_map)

    run_report = {
        "job_id": job_id,
        "scene_slug": ctx.scene_slug,
        "concept": ctx.concept,
        "resolution": ctx.resolution,
        "aspect_ratio": ctx.aspect_ratio,
        "video_length": ctx.video_length,
        "target_duration": ctx.target_duration,
        "planned_shots": len(ctx.shots),
        "planned_clips": len(ctx.clip_plan),
        "clips_generated": len(ctx.video_outputs),
        "images_generated": len(ctx.image_outputs),
        "characters_generated": sum(len(values) for values in ctx.character_stills.values()),
        "location_pack_generated": len(ctx.location_pack),
        "qc_issues": len(ctx.qc_results),
        "degraded": ctx.is_degraded,
        "degraded_reasons": ctx.degraded_reasons,
        "final_output": ctx.mux_output,
        "output_dir": str(layout.root),
        "stage_timings": ctx._stage_timings,
        "completed_at": datetime.now().strftime("%Y-%m-%dT%H:%M:%S"),
    }
    layout.save_json("diagnostics", "run_report.json", run_report)

    if ctx._scene_log_handler:
        from video_forge.logging_config import detach_scene_log

        try:
            detach_scene_log(ctx._scene_log_handler)
        except Exception:
            pass

    return {
        "summary": f"Finalized scene '{ctx.scene_slug}' with {len(ctx.video_outputs)} clip(s)",
        "manifest_path": str(manifest_path),
        "output_dir": str(layout.root),
        "final_output": ctx.mux_output,
        "total_artifacts": len(ctx.artifacts),
        "run_report_path": str(layout.diagnostics_dir / "run_report.json"),
        "degraded": ctx.is_degraded,
        "degraded_reasons": ctx.degraded_reasons,
        "validated": (not ctx.is_degraded) and len(ctx.qc_results) == 0,
    }
