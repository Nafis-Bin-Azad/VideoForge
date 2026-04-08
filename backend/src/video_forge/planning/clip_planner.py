from __future__ import annotations

import math
from typing import Any

from video_forge.scene_specs import MAX_CLIP_SECONDS

MIN_CLIP_SECONDS = 5.0


def _normalize_shot_type(value: Any) -> str:
    raw = str(value or "medium_two_shot").strip()
    if raw.lower().startswith("shottype."):
        raw = raw.split(".", 1)[1]
    return raw.lower()


def _shot_family(shot_type: str) -> str:
    if shot_type in {"dialogue_closeup", "over_shoulder", "reaction", "emotional_closeup"}:
        return "dialogue"
    if shot_type in {"action_wide", "tracking_run", "dramatic_zoom", "speed_line"}:
        return "action"
    if shot_type in {"aerial", "pan_across", "establishing", "transition"}:
        return "establishing"
    return "character"


def _anchor_strategy(shot: dict[str, Any]) -> str:
    characters = list(shot.get("characters", []) or [])
    shot_type = str(shot.get("shot_type", "medium_two_shot") or "medium_two_shot")
    if not characters or shot_type == "establishing":
        return "location_ref_only"
    if len(characters) > 1 or shot_type in {"medium_two_shot", "over_shoulder", "action_wide", "pan_across"}:
        return "composite_anchor"
    return "character_ref_plus_location"


def _location_key_for_shot(shot_type: str) -> str:
    if shot_type == "establishing":
        return "establishing"
    if shot_type in {"dialogue_closeup", "reaction", "emotional_closeup", "character_intro", "silhouette"}:
        return "closeup_bg"
    if shot_type == "over_shoulder":
        return "ots_bg"
    if shot_type == "insert":
        return "insert_bg"
    return "side_angle"


def build_story_clip_plan(
    shots: list[dict[str, Any]],
    *,
    scene_timeline: Any | None,
    max_clip_seconds: float = MAX_CLIP_SECONDS,
    target_seconds: float | None = None,
) -> list[dict[str, Any]]:
    if not shots:
        return []

    timeline_segments = list(getattr(scene_timeline, "segments", []) or [])
    clip_plan: list[dict[str, Any]] = []
    current: dict[str, Any] | None = None

    def flush_current() -> None:
        nonlocal current
        if current is None:
            return
        current["target_duration_seconds"] = round(float(current["target_duration_seconds"]), 2)
        clip_plan.append(current)
        current = None

    for index, shot in enumerate(shots):
        shot_id = str(shot.get("shot_id", f"shot_{index+1:03d}"))
        shot_type = _normalize_shot_type(shot.get("shot_type", "medium_two_shot"))
        shot_family = _shot_family(shot_type)
        location_key = _location_key_for_shot(shot_type)
        segment = timeline_segments[index] if index < len(timeline_segments) else None
        segment_ids = [getattr(segment, "segment_id", f"seg_{index+1:03d}")]
        duration_seconds = float(
            getattr(segment, "duration", 0.0)
            or shot.get("duration_seconds")
            or 4.0
        )
        duration_seconds = max(MIN_CLIP_SECONDS, min(duration_seconds, max_clip_seconds))
        location_change = bool(getattr(segment, "location_change", False))
        continuation = bool(getattr(segment, "continuation_from_previous", index > 0))
        characters = list(shot.get("characters", []) or [])
        previous_visual_reset = False
        if current is not None:
            previous_shot_type = _normalize_shot_type((current.get("shot_types") or [shot_type])[-1] or shot_type)
            soft_reframe = (
                current.get("shot_family") in {"character", "dialogue"}
                and shot_family in {"character", "dialogue"}
            )
            previous_visual_reset = (
                (
                    not soft_reframe
                    and (
                        current.get("shot_family") != shot_family
                        or current.get("location_key") != location_key
                    )
                )
                or shot_type in {"establishing", "transition", "aerial", "pan_across"}
                or previous_shot_type in {"establishing", "transition", "aerial", "pan_across"}
            )
        new_anchor_needed = (
            index == 0
            or location_change
            or not continuation
            or previous_visual_reset
            or shot_type in {"establishing", "transition", "aerial", "pan_across"}
        )

        if current is not None:
            mergeable_families = current.get("shot_family") in {"character", "dialogue"} and shot_family in {"character", "dialogue"}
            same_visual_moment = (
                not new_anchor_needed
                and current["target_duration_seconds"] + duration_seconds <= max_clip_seconds
                and (
                    (current["shot_family"] == shot_family and current["location_key"] == location_key)
                    or mergeable_families
                )
            )
            if same_visual_moment:
                current["timeline_segment_ids"].extend(segment_ids)
                current["target_duration_seconds"] += duration_seconds
                current["characters"] = sorted(set(current["characters"] + characters))
                current["source_shot_ids"].append(shot_id)
                current["shot_types"].append(shot_type)
                current["dialogue_lines"].extend(
                    [line for line in [shot.get("dialogue_line", "")] if str(line).strip()]
                )
                continue
            flush_current()

        continuation_source = clip_plan[-1]["clip_id"] if clip_plan and not new_anchor_needed else ""
        current = {
            "clip_id": f"clip_{len(clip_plan) + 1:03d}",
            "timeline_segment_ids": segment_ids,
            "target_duration_seconds": duration_seconds,
            "shot_family": shot_family,
            "location_key": location_key,
            "characters": characters,
            "start_mode": "new_anchor" if new_anchor_needed else "continue_from_last_frame",
            "anchor_strategy": _anchor_strategy(shot),
            "continuation_source_clip_id": continuation_source,
            "review_state": "pending",
            "retry_count": 0,
            "artifact_paths": {},
            "source_shot_ids": [shot_id],
            "source_shot_id": shot_id,
            "shot_types": [shot_type],
            "dialogue_lines": [line for line in [shot.get("dialogue_line", "")] if str(line).strip()],
            "audio_line": str(shot.get("audio_line", "") or shot.get("dialogue_line", "") or "").strip(),
            "speaker": str(shot.get("speaker", "") or "").strip(),
            "source_shot": dict(shot),
            "prompt": "",
            "negative_prompt": "",
            "image_prompt": "",
            "image_negative_prompt": "",
        }

    flush_current()

    merged: list[dict[str, Any]] = []
    for clip in clip_plan:
        if (
            merged
            and clip["target_duration_seconds"] < MIN_CLIP_SECONDS
            and merged[-1]["target_duration_seconds"] + clip["target_duration_seconds"] <= max_clip_seconds
        ):
            prev = merged[-1]
            prev["timeline_segment_ids"].extend(clip.get("timeline_segment_ids", []))
            prev["target_duration_seconds"] += clip["target_duration_seconds"]
            prev["characters"] = sorted(set(prev["characters"] + clip.get("characters", [])))
            prev["source_shot_ids"].extend(clip.get("source_shot_ids", []))
            prev["shot_types"].extend(clip.get("shot_types", []))
            prev["dialogue_lines"].extend(clip.get("dialogue_lines", []))
            continue
        merged.append(clip)

    # ── Consolidate clips to match the target duration ───────────────────────
    # When a story produces more clips than ceil(target_seconds / max_clip_seconds),
    # greedily re-pack shots into the correct number of clips so a 60s video always
    # yields ≤3 clips, a 2-min video ≤6 clips, etc.
    if target_seconds and target_seconds > 0:
        target_clip_count = max(1, math.ceil(target_seconds / max_clip_seconds))
        if len(merged) > target_clip_count:
            merged = _repack_clips(merged, target_clip_count, max_clip_seconds)

    for idx, clip in enumerate(merged):
        clip["clip_id"] = f"clip_{idx + 1:03d}"
        if idx > 0 and clip.get("start_mode") == "continue_from_last_frame":
            clip["continuation_source_clip_id"] = merged[idx - 1]["clip_id"]

    return merged


def _repack_clips(
    clips: list[dict[str, Any]],
    target_count: int,
    max_clip_seconds: float,
) -> list[dict[str, Any]]:
    """Greedy bin-packing: merge clips into exactly target_count bins.

    Strategy:
    - Greedily fill each bin up to max_clip_seconds.
    - Once only one bin slot remains, stop flushing (absorb everything into it).
    - Video generation will cap any oversized bin at max_clip_seconds.
    - The first clip in each bin becomes a new-anchor clip.
    """
    if len(clips) <= target_count:
        return clips

    repacked: list[dict[str, Any]] = []
    current: dict[str, Any] | None = None

    def _start_bin(clip: dict[str, Any]) -> dict[str, Any]:
        bin_clip = dict(clip)
        bin_clip["start_mode"] = "new_anchor"
        bin_clip["continuation_source_clip_id"] = repacked[-1]["clip_id"] if repacked else ""
        bin_clip["timeline_segment_ids"] = list(clip.get("timeline_segment_ids", []))
        bin_clip["characters"] = list(clip.get("characters", []))
        bin_clip["source_shot_ids"] = list(clip.get("source_shot_ids", []))
        bin_clip["shot_types"] = list(clip.get("shot_types", []))
        bin_clip["dialogue_lines"] = list(clip.get("dialogue_lines", []))
        return bin_clip

    def _merge_into(bin_clip: dict[str, Any], clip: dict[str, Any]) -> None:
        bin_clip["target_duration_seconds"] = (
            float(bin_clip.get("target_duration_seconds") or 0)
            + float(clip.get("target_duration_seconds") or 0)
        )
        bin_clip["timeline_segment_ids"].extend(clip.get("timeline_segment_ids", []))
        bin_clip["characters"] = sorted(set(bin_clip["characters"] + list(clip.get("characters", []))))
        bin_clip["source_shot_ids"].extend(clip.get("source_shot_ids", []))
        bin_clip["shot_types"].extend(clip.get("shot_types", []))
        bin_clip["dialogue_lines"].extend(clip.get("dialogue_lines", []))
        if clip.get("audio_line") and not bin_clip.get("audio_line"):
            bin_clip["audio_line"] = clip["audio_line"]
        # Merge source_shot by combining characters and picking the longest dialogue line.
        # This ensures prompt compilation covers the full merged clip content.
        existing_shot = dict(bin_clip.get("source_shot") or {})
        incoming_shot = dict(clip.get("source_shot") or {})
        if incoming_shot:
            merged_chars = sorted(set(
                list(existing_shot.get("characters", [])) + list(incoming_shot.get("characters", []))
            ))
            merged_dialogue = (
                incoming_shot.get("dialogue_line", "")
                if len(str(incoming_shot.get("dialogue_line", ""))) > len(str(existing_shot.get("dialogue_line", "")))
                else existing_shot.get("dialogue_line", "")
            )
            existing_shot.update({
                "characters": merged_chars,
                "dialogue_line": merged_dialogue,
                "audio_line": existing_shot.get("audio_line") or incoming_shot.get("audio_line", ""),
            })
            bin_clip["source_shot"] = existing_shot

    for clip in clips:
        dur = float(clip.get("target_duration_seconds") or max_clip_seconds)
        if current is None:
            current = _start_bin(clip)
            continue

        current_dur = float(current.get("target_duration_seconds") or 0)
        bins_used = len(repacked)
        bins_remaining = target_count - bins_used  # includes `current`

        # Flush current bin if adding this clip would overflow AND we still have
        # room for more bins.
        if current_dur + dur > max_clip_seconds and bins_remaining > 1:
            repacked.append(current)
            current = _start_bin(clip)
        else:
            _merge_into(current, clip)

    if current is not None:
        repacked.append(current)

    return repacked
