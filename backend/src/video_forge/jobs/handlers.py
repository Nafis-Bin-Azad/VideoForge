from __future__ import annotations

import asyncio
import json
import logging
import re
import shutil
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any

from video_forge.assets.character_manager import CharacterManager
from video_forge.config import BACKEND_DIR, get_settings
from video_forge.core.enums import JobStage, JobStatus, ModelRole, ReportType, ShotType, VideoStyle
from video_forge.core.schemas.asset import CharacterCard, CharacterRefImage
from video_forge.core.schemas.audio import AudioRequest, SpeakerSlotMap
from video_forge.core.schemas.generation import ImageRequest, VideoRequest
from video_forge.core.schemas.project import ShotPlan
from video_forge.core.schemas.report import ReportRequest
from video_forge.core.schemas.research import ResearchRequest
from video_forge.core.schemas.scene import (
    CharacterBible,
    DialogueLine,
    LocationBible,
    SceneBible,
    WardrobeChoice,
)
from video_forge.core.schemas.story import StoryCommitteeRequest
from video_forge.database import get_db_session
from video_forge.jobs.artifact_index import build_artifact_file_map, upsert_artifact_index
from video_forge.jobs.event_bus import get_event_bus
from video_forge.jobs.executor import JobExecutor
from video_forge.planning.prompt_builder import (
    FAST_PLANNER_SYSTEM_PROMPT,
    StillPromptBuilder,
    FastPlannerLLMCaller,
    LTXVideoPromptBuilder,
    build_char_fragment,
    get_fast_planner_system_prompt,
)
from video_forge.providers.llm.base import LLMMessage
from video_forge.providers.llm.registry import get_llm_registry

logger = logging.getLogger(__name__)


def _safe_copy(src: str | Path, dst: str | Path, *, retries: int = 7) -> None:
    """Copy a file with retries and exponential backoff for Windows file-lock errors."""
    import time as _time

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
    import time as _time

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


def _resolve_character_image_path(api_or_fs_path: str) -> str:
    """Resolve a character image path to an absolute filesystem path.

    Character images are stored in the DB as API URLs
    (``/api/assets/characters/{id}/images/{filename}``), but the physical
    files live at ``BACKEND_DIR/data/characters/{id}/{filename}``.
    Returns an empty string if the path cannot be resolved to an existing file.
    """
    p = str(api_or_fs_path or "").strip()
    if not p:
        return ""
    prefix = "/api/assets/characters/"
    if p.startswith(prefix):
        rest = p[len(prefix):]
        # rest is "{character_id}/images/{filename}" — strip the "/images/" segment
        parts = rest.split("/")
        if len(parts) >= 3 and parts[1] == "images":
            char_id, filename = parts[0], parts[2]
            fs_path = BACKEND_DIR / "data" / "characters" / char_id / filename
            return str(fs_path) if fs_path.exists() else ""
        return ""
    resolved = Path(p)
    return str(resolved) if resolved.exists() else ""


def _slugify(text: str, max_words: int = 5, max_len: int = 40) -> str:
    """Convert freeform text to a short filesystem-safe slug."""
    text = text.lower().strip()
    text = re.sub(r"[^a-z0-9\s-]", "", text)
    words = text.split()[:max_words]
    slug = "-".join(words)
    return slug[:max_len].rstrip("-") or "scene"


def _timestamp_tag() -> str:
    return datetime.now().strftime("%Y-%m-%d_%H-%M-%S")


def _extract_json(text: str) -> dict:
    """Parse a JSON object from LLM output, handling markdown fences and empty responses.

    Raises ValueError if the text is empty or contains no parseable JSON object,
    so outer except blocks in handlers can activate their fallback logic.
    """
    if not text or not text.strip():
        raise ValueError("LLM returned empty content")
    cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", text.strip(), flags=re.MULTILINE).strip()
    try:
        return json.loads(cleaned)
    except json.JSONDecodeError:
        start = cleaned.find("{")
        end = cleaned.rfind("}") + 1
        if start >= 0 and end > start:
            return json.loads(cleaned[start:end])
        raise ValueError(f"No valid JSON in LLM response: {cleaned[:200]!r}")


def _resolve_scene_length(params: dict[str, Any]) -> str:
    scene_length = str(params.get("scene_length", "") or "").strip()
    if scene_length:
        return scene_length
    return str(params.get("duration_profile", "short") or "short")


def _resolve_render_scope(params: dict[str, Any]) -> str:
    render_scope = str(params.get("render_scope", "validation_segment") or "validation_segment").strip()
    return render_scope if render_scope in {"validation_segment", "full_scene"} else "validation_segment"


def _normalize_scene_backend(raw_backend: Any) -> str:
    backend = str(raw_backend or "wangp_ltx23").strip().lower()
    aliases = {
        "wan": "wangp_ltx23",
        "wangp": "wangp_ltx23",
        "wangp_ltx": "wangp_ltx23",
        "wangp_ltx23": "wangp_ltx23",
        "ltx": "wangp_ltx23",
        "ltx23": "wangp_ltx23",
    }
    return aliases.get(backend, "wangp_ltx23")


def _normalize_scene_request(params: dict[str, Any]) -> dict[str, Any]:
    from video_forge.scene_specs import resolve_scene_render_spec

    scene_mode = params.get("scene_mode", "ai_assisted")
    concept = str(params.get("concept", "") or "").strip()
    director_notes = str(params.get("director_notes", "") or "").strip()
    premise = str(params.get("premise", "") or "").strip()
    mood = str(params.get("mood", "") or "").strip()
    location_hint = str(params.get("location_hint", "") or "").strip()
    rough_dialogue = str(params.get("rough_dialogue", "") or "").strip()
    character_names = list(params.get("character_names", []) or [])
    character_mentions = list(params.get("character_mentions", []) or [])

    # Use the structured token parser to extract @char(id) tokens and any
    # legacy bare @mention_handle patterns from the concept text.
    from video_forge.assets.token_parser import TokenParser as _TP
    _parse_result = _TP().parse(concept)
    char_tokens = [t for t in _parse_result.tokens if t.token_type == "char"]
    for t in char_tokens:
        if t.asset_id not in character_mentions:
            character_mentions.append(t.asset_id)
    # Also capture legacy bare @mention_handle patterns not matched by the full token syntax.
    parsed_mentions = re.findall(r"@([a-zA-Z0-9_-]+)(?!\()", concept)
    if parsed_mentions:
        character_mentions = [*character_mentions, *parsed_mentions]

    pieces = []
    if concept:
        # Use the parser's cleaned_text (tokens stripped) for the normalized concept.
        cleaned_concept = _parse_result.cleaned_text
        # Further strip any remaining bare @mention_handle patterns.
        cleaned_concept = re.sub(r"@([a-zA-Z0-9_-]+)", r"\1", cleaned_concept)
        pieces.append(cleaned_concept)
    if premise and premise.lower() not in concept.lower():
        pieces.append(f"Premise: {premise}")
    if location_hint:
        pieces.append(f"Location: {location_hint}")
    if mood:
        pieces.append(f"Mood: {mood}")
    if director_notes:
        pieces.append(f"Director notes: {director_notes}")
    if character_names:
        pieces.append(f"Use these named characters: {', '.join(character_names)}")
    if rough_dialogue:
        pieces.append(f'Dialogue to preserve: "{rough_dialogue}"')

    normalized = ". ".join(piece for piece in pieces if piece).strip()
    render_spec = resolve_scene_render_spec(
        resolution=str(params.get("resolution", "") or "").strip() or None,
        aspect_ratio=str(params.get("aspect_ratio", "") or "").strip() or None,
        video_length=str(params.get("video_length", "") or "").strip() or None,
        legacy_scene_length=_resolve_scene_length(params),
    )
    return {
        "scene_mode": scene_mode,
        "concept": normalized or concept or premise or "One coherent cinematic scene",
        "style": str(params.get("style", "realistic") or "realistic").strip(),
        "premise": premise,
        "mood": mood,
        "location_hint": location_hint,
        "rough_dialogue": rough_dialogue,
        "character_names": character_names,
        "character_mentions": character_mentions,
        "character_ids": list(params.get("character_ids", []) or []),
        "director_notes": director_notes,
        "render_scope": "full_scene",
        "scene_length": render_spec.video_length,
        "duration_profile": render_spec.video_length,
        "resolution": render_spec.resolution,
        "aspect_ratio": render_spec.aspect_ratio,
        "video_length": render_spec.video_length,
        "story_driven_multi_clip": render_spec.story_driven_multi_clip,
        "render_specs": {
            "resolution": render_spec.resolution,
            "aspect_ratio": render_spec.aspect_ratio,
            "video_length": render_spec.video_length,
            "width": render_spec.width,
            "height": render_spec.height,
            "fps": render_spec.fps,
            "target_seconds": render_spec.target_seconds,
        },
        "validation_mode": str(params.get("validation_mode", "balanced") or "balanced"),
        "scene_builder": dict(params.get("scene_builder", {}) or {}),
    }


def _record_degraded(ctx: "_SharedContext", reason: str) -> None:
    if reason not in ctx.degraded_reasons:
        ctx.degraded_reasons.append(reason)
    ctx.is_degraded = True


def _parse_rough_dialogue_lines(
    rough_dialogue: str,
    speaker_names: list[str],
) -> list[DialogueLine]:
    cleaned = (rough_dialogue or "").strip()
    if not cleaned:
        return []

    normalized = (
        cleaned.replace("“", '"')
        .replace("”", '"')
        .replace("’", "'")
    )
    chunks = [
        chunk.strip()
        for chunk in re.split(r"[\r\n]+|(?<=[.!?\"])\s+(?=[A-Za-z][^:]{0,32}:)", normalized)
        if chunk.strip()
    ]

    parsed: list[DialogueLine] = []
    speaker_index = 0
    fallback_names = speaker_names or ["Narrator"]
    for chunk in chunks:
        speaker = fallback_names[speaker_index % len(fallback_names)]
        text = chunk

        if ":" in chunk:
            maybe_speaker, maybe_text = chunk.split(":", 1)
            maybe_speaker = maybe_speaker.strip().strip("-")
            maybe_text = maybe_text.strip()
            if maybe_speaker and maybe_text:
                speaker = maybe_speaker
                text = maybe_text

        text = text.strip().strip('"').strip()
        if not text:
            continue

        parsed.append(
            DialogueLine(
                speaker=speaker,
                text=text,
                subtitle_text=text,
                voice_direction="natural conversational delivery",
            )
        )
        speaker_index += 1

    return parsed


def _character_card_to_bible(card: CharacterCard) -> CharacterBible:
    outfit = ""
    if card.default_outfits:
        outfit = card.default_outfits[0].description or card.default_outfits[0].name
    return CharacterBible(
        character_id=card.character_id,
        name=card.name,
        appearance=card.description,
        outfit=outfit,
        hairstyle=card.hairstyle,
        eye_color=card.eye_color,
        emotional_baseline=", ".join(card.personality_tags[:2]) or "calm",
        voice_id=card.default_voice_style or "default",
        reference_image_paths=[img.path for img in card.images],
        personality_tags=list(card.personality_tags),
        outfit_variants=[item.name for item in card.default_outfits + card.alternate_outfits],
        expression_pack=[item.name for item in card.expression_pack],
        pose_pack=[item.name for item in card.pose_pack],
        registry_tags=list(card.registry_tags),
    )


async def _load_character_cards(params: dict[str, Any]) -> list[CharacterCard]:
    char_ids = set(params.get("character_ids", []) or [])
    char_names = {str(name).lower() for name in (params.get("character_names", []) or []) if str(name).strip()}
    char_mentions = [str(token) for token in (params.get("character_mentions", []) or []) if str(token).strip()]
    if not char_ids and not char_names:
        if not char_mentions:
            return []

    mgr = CharacterManager()
    async with get_db_session() as session:
        if char_mentions:
            mention_cards = await mgr.resolve_mentions(session, char_mentions)
            for card in mention_cards:
                char_ids.add(card.character_id)
                char_names.add(card.name.lower())
        cards = await mgr.list_all(session)
    matched = []
    for card in cards:
        if card.character_id in char_ids or card.name.lower() in char_names:
            matched.append(card)
    return matched


class _SharedContext:
    """Mutable shared context passed between handlers within a single job run."""

    @property
    def video_style(self) -> VideoStyle:
        s = getattr(self, "style", "realistic")
        return VideoStyle(s) if s in ("realistic", "animation") else VideoStyle.REALISTIC

    def __init__(self) -> None:
        self.research_result: dict[str, Any] = {}
        self.concepts: list[dict[str, Any]] = []
        self.selected_concept: dict[str, Any] = {}
        self.project_brief: dict[str, Any] = {}
        self.shots: list[dict[str, Any]] = []
        self.image_outputs: dict[str, str] = {}
        self.video_outputs: dict[str, str] = {}
        self.last_frame_paths: dict[str, str] = {}
        self.audio_outputs: dict[str, str] = {}
        self.audio_timeline: list[dict[str, Any]] = []
        self.subtitle_path: str = ""
        self.mux_output: str = ""
        self.qc_results: list[dict[str, Any]] = []
        self.scene_bible: Any = None
        self.style: str = "realistic"
        self.scene_backend: str = "ltx23"
        self.quality_preset: str = "scene_safe_test"
        self.concept: str = ""
        self.scene_input: dict[str, Any] = {}
        self.scene_slug: str = ""
        self.resolution: str = "720p"
        self.aspect_ratio: str = "16:9"
        self.video_length: str = "20_sec"
        self.render_specs: dict[str, Any] = {}
        self.story_driven_multi_clip: bool = False
        self.clip_plan: list[dict[str, Any]] = []
        self.expanded_story: str = ""
        self.genre_tags: list[str] = []
        self.character_stills: dict[str, list[str]] = {}
        self.character_registry: dict[str, CharacterCard] = {}
        self.location_pack: dict[str, str] = {}
        self.action_beats: list[dict[str, Any]] = []
        self.dialogue_enriched: list[dict[str, Any]] = []
        self.compiled_prompts: dict[str, dict[str, str]] = {}
        self.composite_outputs: dict[str, str] = {}
        self.prompts_used: list[dict[str, Any]] = []
        self.artifacts: list[dict[str, Any]] = []
        self.is_degraded: bool = False
        self.degraded_reasons: list[str] = []
        self.target_duration: float = 60.0
        self.scene_length: str = "short"
        self.duration_profile: str = "short"
        self.render_scope: str = "validation_segment"
        self.validation_shot_id: str = ""
        self.rendered_shot_ids: list[str] = []
        self.scene_layout: Any = None
        self._scene_log_handler: Any = None
        self._pipeline_start_time: float = 0.0
        self._stage_timings: dict[str, float] = {}
        self.scene_timeline: Any = None
        self.fast_path: bool = False
        self.compiled_shot_package: Any = None  # CompiledShotPackage from ShotCompiler
        self.speaker_slots: SpeakerSlotMap | None = None


_job_contexts: dict[str, _SharedContext] = {}


def _ctx(job_id: str) -> _SharedContext:
    if job_id not in _job_contexts:
        _job_contexts[job_id] = _SharedContext()
    return _job_contexts[job_id]


def _cleanup_ctx(job_id: str) -> None:
    _job_contexts.pop(job_id, None)


def _completed_stage_outputs(job: Any) -> dict[str, dict[str, Any]]:
    outputs: dict[str, dict[str, Any]] = {}
    for stage_result in getattr(job, "stages", []) or []:
        if getattr(stage_result, "status", None) == JobStatus.COMPLETED:
            outputs[stage_result.stage.value] = dict(stage_result.outputs or {})
    return outputs


def _restore_degraded_state(ctx: _SharedContext, stage_outputs: dict[str, dict[str, Any]]) -> None:
    ctx.is_degraded = False
    ctx.degraded_reasons = []
    for outputs in stage_outputs.values():
        reasons: list[str] = []
        raw_reason = str(outputs.get("fallback_reason", "") or "").strip()
        if raw_reason:
            reasons.extend(part.strip() for part in raw_reason.split(",") if part.strip())
        for reason in outputs.get("degraded_reasons", []) or []:
            if str(reason).strip():
                reasons.append(str(reason).strip())
        if outputs.get("degraded") or outputs.get("fallback_used") or reasons:
            if not reasons:
                reasons = ["fallback_used"]
            for reason in reasons:
                _record_degraded(ctx, reason)


def _parse_scene_bible_summary(summary: str) -> SceneBible | None:
    text = (summary or "").strip()
    if not text:
        return None

    title = "Recovered Scene"
    location_name = "Recovered Location"
    location_description = ""
    emotional_tone = "dramatic"
    scene_type = "dialogue"
    style_notes = "cinematic style"
    characters: list[CharacterBible] = []
    dialogue_plan: list[DialogueLine] = []
    section = ""

    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        if line.startswith("Title: "):
            title = line.removeprefix("Title: ").strip() or title
            continue
        if line.startswith("Location: "):
            payload = line.removeprefix("Location: ").strip()
            parts = re.split(r"\s+[—-]\s+", payload, maxsplit=1)
            location_name = parts[0].strip() or location_name
            if len(parts) > 1:
                location_description = parts[1].strip()
            continue
        if line.startswith("Tone: "):
            tone_payload = line.removeprefix("Tone: ").strip()
            tone_bits = tone_payload.split("| Type:", 1)
            emotional_tone = tone_bits[0].strip() or emotional_tone
            if len(tone_bits) > 1:
                scene_type = tone_bits[1].strip() or scene_type
            continue
        if line.startswith("Style: "):
            style_notes = line.removeprefix("Style: ").strip() or style_notes
            continue
        if line.startswith("Characters:"):
            section = "characters"
            continue
        if line.startswith("Dialogue:"):
            section = "dialogue"
            continue
        if not line.startswith("- "):
            continue

        content = line[2:].strip()
        if section == "characters":
            name, _, appearance = content.partition(":")
            if name.strip():
                characters.append(CharacterBible(name=name.strip(), appearance=appearance.strip()))
        elif section == "dialogue":
            speaker, _, remainder = content.partition(":")
            dialogue_text = remainder.strip().strip('"').strip()
            if speaker.strip() and dialogue_text:
                dialogue_plan.append(
                    DialogueLine(
                        speaker=speaker.strip(),
                        text=dialogue_text,
                        subtitle_text=dialogue_text,
                    )
                )

    return SceneBible(
        title=title,
        summary=text,
        location=LocationBible(name=location_name, description=location_description),
        characters=characters,
        emotional_tone=emotional_tone,
        scene_type=scene_type,
        dialogue_plan=dialogue_plan,
        style_notes=style_notes,
    )


def _dialogue_lines_from_enriched(entries: list[dict[str, Any]]) -> list[DialogueLine]:
    restored: list[DialogueLine] = []
    for entry in entries or []:
        speaker = str(entry.get("speaker", "") or "").strip()
        text = str(entry.get("text", "") or "").strip()
        if not speaker or not text:
            continue
        restored.append(
            DialogueLine(
                speaker=speaker,
                text=text,
                subtitle_text=text,
                voice_direction=str(entry.get("voice_direction", "") or "").strip(),
            )
        )
    return restored


def _scene_timeline_from_summary(summary: dict[str, Any] | None) -> Any:
    if not summary:
        return None

    try:
        from video_forge.planning.timeline import SceneTimeline, TimelineSegment

        segments = []
        for idx, segment in enumerate(summary.get("segments", []) or []):
            duration = float(segment.get("duration", 0) or 0)
            segments.append(
                TimelineSegment(
                    segment_id=str(segment.get("id", f"seg_{idx + 1:03d}")),
                    start_time=float(segment.get("start", 0) or 0),
                    end_time=float(segment.get("end", 0) or 0),
                    shot_type=str(segment.get("shot_type", "medium_two_shot")),
                    intended_motion="",
                    intended_emotion="",
                    camera_move="",
                    dialogue_line=(segment.get("dialogue") or "") or None,
                    speaker=(segment.get("speaker") or "") or None,
                    action_description="",
                    continuation_from_previous=bool(segment.get("continuation", False)),
                    target_frame_count=max(1, int(round(duration * 24))),
                    characters=[],
                    location_change=False,
                    notes="",
                )
            )
        return SceneTimeline(
            segments=segments,
            total_duration=float(summary.get("total_duration", 0) or 0),
            scene_title=str(summary.get("scene_title", "") or ""),
        )
    except Exception:
        return None


def _extract_location_pack_from_artifacts(artifacts: list[dict[str, Any]]) -> dict[str, str]:
    location_pack: dict[str, str] = {}
    for artifact in artifacts or []:
        if artifact.get("type") != "location_pack":
            continue
        role = str(artifact.get("role", "") or "")
        name = str(artifact.get("name", "") or "")
        if ":" in role:
            view_key = role.split(":", 1)[1].strip()
        else:
            match = re.match(r"location_(.+?)_[^.]+(?:\.[a-z0-9]+)?$", name)
            view_key = match.group(1) if match else ""
        if view_key:
            location_pack[view_key] = str(artifact.get("path", "") or "")
    return location_pack


def _extract_artifact_map(
    artifacts: list[dict[str, Any]],
    asset_type: str,
    *,
    key_field: str = "shot_id",
) -> dict[str, str]:
    restored: dict[str, str] = {}
    for artifact in artifacts or []:
        if artifact.get("type") != asset_type:
            continue
        key = str(artifact.get(key_field, "") or "").strip()
        path = str(artifact.get("path", "") or "").strip()
        if key and path:
            restored[key] = path
    return restored


def _score_validation_shot(
    ctx: _SharedContext,
    shot: dict[str, Any],
    *,
    require_render_source: bool,
) -> float:
    shot_id = str(shot.get("shot_id", "") or "").strip()
    shot_type = str(shot.get("shot_type", "medium_two_shot") or "medium_two_shot")
    has_composite = shot_id in ctx.composite_outputs
    has_keyframe = shot_id in ctx.image_outputs
    if require_render_source and not (has_composite or has_keyframe):
        return float("-inf")

    score = 0.0
    if has_composite:
        score += 6.0
    elif has_keyframe:
        score += 3.0

    char_count = len(list(shot.get("characters", []) or []))
    if 1 <= char_count <= 2:
        score += 2.0
    elif char_count > 2:
        score -= 1.0

    dialogue = str(
        shot.get("dialogue_line")
        or shot.get("audio_line")
        or shot.get("subtitle_line")
        or ""
    ).strip()
    if dialogue:
        score += 3.0

    emotional_beat = str(shot.get("emotional_beat", "") or "").strip().lower()
    story_purpose = str(shot.get("story_purpose", "") or "").strip().lower()
    if emotional_beat:
        score += 1.5
    if any(keyword in story_purpose for keyword in ("emotional", "confession", "response", "reveal", "beat")):
        score += 1.0

    shot_type_scores = {
        "dialogue_closeup": 5.0,
        "emotional_closeup": 5.0,
        "over_shoulder": 4.0,
        "medium_two_shot": 4.0,
        "reaction": 3.5,
        "insert": 1.5,
        "transition": 1.0,
        "establishing": -4.0,
        "aerial": -4.0,
        "pan_across": -3.0,
    }
    score += shot_type_scores.get(shot_type, 2.0)

    if str(ctx.validation_shot_id or "") == shot_id:
        score += 0.25

    return score


def _select_validation_shot_id(
    ctx: _SharedContext,
    *,
    require_render_source: bool,
) -> str:
    best_shot_id = ""
    best_score = float("-inf")
    for shot in ctx.shots:
        shot_id = str(shot.get("shot_id", "") or "").strip()
        if not shot_id:
            continue
        score = _score_validation_shot(ctx, shot, require_render_source=require_render_source)
        if score > best_score:
            best_score = score
            best_shot_id = shot_id

    if best_shot_id:
        return best_shot_id

    if ctx.composite_outputs:
        return next(iter(ctx.composite_outputs.keys()))
    if ctx.image_outputs:
        return next(iter(ctx.image_outputs.keys()))
    return ""


def _build_render_queue(ctx: _SharedContext) -> list[dict[str, str]]:
    queue: list[dict[str, str]] = []
    seen: set[str] = set()

    for shot in ctx.shots:
        shot_id = str(shot.get("shot_id", "") or "").strip()
        if not shot_id or shot_id in seen:
            continue
        if shot_id in ctx.composite_outputs:
            queue.append({
                "shot_id": shot_id,
                "source_image_path": ctx.composite_outputs[shot_id],
                "source_mode": "composite",
            })
            seen.add(shot_id)
            continue
        if shot_id in ctx.image_outputs:
            queue.append({
                "shot_id": shot_id,
                "source_image_path": ctx.image_outputs[shot_id],
                "source_mode": "keyframe",
            })
            seen.add(shot_id)

    for shot_id, path in ctx.composite_outputs.items():
        if shot_id in seen:
            continue
        queue.append({
            "shot_id": shot_id,
            "source_image_path": path,
            "source_mode": "composite",
        })
        seen.add(shot_id)

    for shot_id, path in ctx.image_outputs.items():
        if shot_id in seen:
            continue
        queue.append({
            "shot_id": shot_id,
            "source_image_path": path,
            "source_mode": "keyframe",
        })
        seen.add(shot_id)

    return queue


def _target_shots_for_scope(ctx: _SharedContext) -> list[dict[str, Any]]:
    if ctx.render_scope != "validation_segment":
        return list(ctx.shots)

    ctx.validation_shot_id = ctx.validation_shot_id or _select_validation_shot_id(
        ctx,
        require_render_source=False,
    )
    if ctx.validation_shot_id:
        selected = next(
            (shot for shot in ctx.shots if str(shot.get("shot_id", "") or "").strip() == ctx.validation_shot_id),
            None,
        )
        if selected is not None:
            return [selected]

    return list(ctx.shots[:1])


def _find_existing_scene_layout_root(base_output_dir: str, scene_slug: str) -> str:
    """Resolve a prior run folder by manifest ``scene_slug`` (supports legacy ``pipeline-*_scene-*`` names)."""
    base = Path(base_output_dir)
    if not base.exists():
        return ""

    found: list[tuple[float, Path]] = []
    skip_root_names = {"projects", "reports", "subtitles", "final"}
    for sub in base.iterdir():
        if not sub.is_dir():
            continue
        if sub.name.lower() in skip_root_names:
            continue
        mf = sub / "manifest.json"
        if not mf.is_file():
            continue
        try:
            data = json.loads(mf.read_text(encoding="utf-8"))
            if data.get("scene_slug") == scene_slug:
                found.append((mf.stat().st_mtime, sub))
        except Exception:
            continue

    for path in base.glob(f"pipeline-*_scene-{scene_slug}"):
        if path.is_dir():
            found.append((path.stat().st_mtime, path))

    legacy_projects = base / "projects"
    if legacy_projects.is_dir():
        for sub in legacy_projects.iterdir():
            if not sub.is_dir():
                continue
            mf = sub / "manifest.json"
            if not mf.is_file():
                continue
            try:
                data = json.loads(mf.read_text(encoding="utf-8"))
                if data.get("scene_slug") == scene_slug:
                    found.append((mf.stat().st_mtime, sub))
            except Exception:
                continue

    if not found:
        return ""
    found.sort(key=lambda x: x[0], reverse=True)
    return str(found[0][1])


async def rehydrate_job_context(job_id: str, job: Any) -> _SharedContext:
    from video_forge.jobs.scene_layout import SceneOutputLayout
    from video_forge.scene_specs import resolve_scene_render_spec

    ctx = _ctx(job_id)
    params = job.parameters or {}
    stage_outputs = _completed_stage_outputs(job)

    scene_plan = stage_outputs.get(JobStage.SCENE_PLANNING.value, {})
    prompt_data = stage_outputs.get(JobStage.PROMPT_COMPILATION.value, {})
    still_data = stage_outputs.get(JobStage.STILL_GENERATION.value, {})
    composite_data = stage_outputs.get(JobStage.COMPOSITE_GENERATION.value, {})
    video_data = stage_outputs.get(JobStage.VIDEO_GENERATION.value, {})
    frame_data = stage_outputs.get(JobStage.FRAME_EXTRACTION.value, {})
    audio_data = stage_outputs.get(JobStage.AUDIO_GENERATION.value, {})
    subtitle_data = stage_outputs.get(JobStage.SUBTITLE_GENERATION.value, {})
    mux_data = stage_outputs.get(JobStage.MUXING.value, {})
    qc_data = stage_outputs.get(JobStage.QC.value, {})

    scene_input = dict(scene_plan.get("scene_input") or _normalize_scene_request(params))
    ctx.scene_input = scene_input
    ctx.concept = str(scene_input.get("concept") or params.get("concept") or ctx.concept or "").strip()
    ctx.scene_slug = str(
        scene_plan.get("scene_slug")
        or ctx.scene_slug
        or _slugify(ctx.concept or job_id[:8])
    )
    ctx.scene_backend = _normalize_scene_backend(
        scene_plan.get("backend") or params.get("backend") or ctx.scene_backend or "wangp_ltx23"
    )
    render_spec = resolve_scene_render_spec(
        resolution=str(scene_plan.get("resolution") or scene_input.get("resolution") or params.get("resolution") or "").strip() or None,
        aspect_ratio=str(scene_plan.get("aspect_ratio") or scene_input.get("aspect_ratio") or params.get("aspect_ratio") or "").strip() or None,
        video_length=str(scene_plan.get("video_length") or scene_input.get("video_length") or params.get("video_length") or "").strip() or None,
        legacy_scene_length=_resolve_scene_length(params),
    )
    ctx.quality_preset = str(scene_plan.get("quality_preset") or ctx.quality_preset or "scene_story")
    ctx.resolution = render_spec.resolution
    ctx.aspect_ratio = render_spec.aspect_ratio
    ctx.video_length = render_spec.video_length
    ctx.render_specs = dict(scene_plan.get("render_specs") or scene_input.get("render_specs") or {
        "resolution": render_spec.resolution,
        "aspect_ratio": render_spec.aspect_ratio,
        "video_length": render_spec.video_length,
        "width": render_spec.width,
        "height": render_spec.height,
        "fps": render_spec.fps,
        "target_seconds": render_spec.target_seconds,
    })
    ctx.story_driven_multi_clip = bool(
        scene_plan.get("story_driven_multi_clip")
        or scene_input.get("story_driven_multi_clip")
        or render_spec.story_driven_multi_clip
    )
    ctx.scene_length = render_spec.video_length
    ctx.duration_profile = render_spec.video_length
    ctx.render_scope = "full_scene"
    ctx.target_duration = float(scene_plan.get("target_duration_seconds") or render_spec.target_seconds)

    settings = get_settings()
    layout_root = str(scene_plan.get("output_dir") or "").strip()
    if not layout_root:
        layout_root = _find_existing_scene_layout_root(settings.storage.output_dir, ctx.scene_slug)
    if layout_root:
        ctx.scene_layout = SceneOutputLayout.from_existing(layout_root)

    if not ctx.character_registry:
        selected_cards = await _load_character_cards(scene_input)
        ctx.character_registry = {card.name: card for card in selected_cards}

    ctx.character_stills = {
        name: list(paths)
        for name, paths in (stage_outputs.get(JobStage.CHARACTER_GENERATION.value, {}).get("character_reference_map", {}) or {}).items()
    }

    scene_bible_payload = scene_plan.get("scene_bible")
    if isinstance(scene_bible_payload, dict) and scene_bible_payload:
        try:
            ctx.scene_bible = SceneBible(**scene_bible_payload)
        except Exception:
            ctx.scene_bible = None
    if ctx.scene_bible is None:
        ctx.scene_bible = _parse_scene_bible_summary(str(scene_plan.get("bible_summary", "") or ""))

    if ctx.scene_bible is not None:
        enriched_dialogue = _dialogue_lines_from_enriched(
            stage_outputs.get(JobStage.DIALOGUE_PLANNING.value, {}).get("dialogue_enriched", []) or []
        )
        if enriched_dialogue:
            ctx.scene_bible.dialogue_plan = enriched_dialogue
        for name, paths in ctx.character_stills.items():
            character = ctx.scene_bible.character_by_name(name)
            if character is None:
                ctx.scene_bible.characters.append(
                    CharacterBible(name=name, reference_image_paths=list(paths))
                )
                continue
            character.reference_image_paths = list(paths)

    ctx.scene_timeline = _scene_timeline_from_summary(
        scene_plan.get("scene_timeline") if isinstance(scene_plan.get("scene_timeline"), dict) else None
    )
    ctx.expanded_story = str(
        stage_outputs.get(JobStage.SCENE_EXPANSION.value, {}).get("expanded_story", "") or ""
    )
    ctx.genre_tags = list(
        stage_outputs.get(JobStage.SCENE_EXPANSION.value, {}).get("genre_tags", []) or []
    )
    ctx.action_beats = list(
        stage_outputs.get(JobStage.ACTION_PLANNING.value, {}).get("action_beats", []) or []
    )
    ctx.dialogue_enriched = list(
        stage_outputs.get(JobStage.DIALOGUE_PLANNING.value, {}).get("dialogue_enriched", []) or []
    )

    ctx.compiled_prompts = {
        str(shot_id): dict(prompt_data)
        for shot_id, prompt_data in (prompt_data.get("compiled_prompts", {}) or {}).items()
    }
    ctx.shots = [dict(shot) for shot in (prompt_data.get("shot_plans", []) or scene_plan.get("shot_plans", []) or [])]
    ctx.clip_plan = [dict(clip) for clip in (prompt_data.get("clip_plan", []) or scene_plan.get("clip_plan", []) or [])]
    for idx, shot in enumerate(ctx.shots):
        shot_id = str(shot.get("shot_id", f"shot_{idx}"))
        compiled = ctx.compiled_prompts.get(shot_id, {})
        if compiled:
            shot.setdefault("prompt", compiled.get("prompt", ""))
            shot.setdefault("negative_prompt", compiled.get("negative", ""))
            shot.setdefault("image_prompt", compiled.get("image_prompt", ""))
            shot.setdefault("image_negative_prompt", compiled.get("image_negative", ""))

    still_artifacts = still_data.get("artifacts", []) or []
    composite_artifacts = composite_data.get("artifacts", []) or []
    video_artifacts = video_data.get("artifacts", []) or []

    ctx.location_pack = _extract_location_pack_from_artifacts(still_artifacts)
    ctx.image_outputs = _extract_artifact_map(still_artifacts, "scene_keyframe")
    if not ctx.image_outputs:
        ctx.image_outputs = dict(still_data.get("image_outputs", {}) or {})
    ctx.composite_outputs = _extract_artifact_map(composite_artifacts, "shot_composite")
    ctx.video_outputs = dict(video_data.get("video_outputs", {}) or {}) or _extract_artifact_map(
        video_artifacts, "video_segment"
    )
    ctx.rendered_shot_ids = list(ctx.video_outputs.keys())
    ctx.last_frame_paths = dict(video_data.get("last_frame_paths", {}) or frame_data.get("last_frame_paths", {}) or {})
    for shot_id, video_path in ctx.video_outputs.items():
        inferred_frame = Path(video_path).with_name(f"{Path(video_path).stem}_last_frame.png")
        if shot_id not in ctx.last_frame_paths and inferred_frame.exists():
            ctx.last_frame_paths[shot_id] = str(inferred_frame)
    for shot_id, still_path in ctx.image_outputs.items():
        ctx.last_frame_paths.setdefault(shot_id, still_path)

    ctx.audio_outputs = dict(video_data.get("audio_outputs", {}) or audio_data.get("audio_outputs", {}) or {})
    ctx.audio_timeline = list(video_data.get("audio_timeline", []) or audio_data.get("audio_timeline", []) or [])
    ctx.validation_shot_id = str(
        video_data.get("validation_shot_id")
        or scene_plan.get("validation_shot_id")
        or ctx.validation_shot_id
        or ""
    )
    ctx.subtitle_path = str(subtitle_data.get("path", "") or "")
    ctx.mux_output = str(mux_data.get("output_path", "") or "")
    ctx.qc_results = list(qc_data.get("issues", []) or [])

    ctx.prompts_used = []
    ctx.artifacts = []
    for stage_name in (
        JobStage.CHARACTER_GENERATION.value,
        JobStage.STILL_GENERATION.value,
        JobStage.COMPOSITE_GENERATION.value,
        JobStage.VIDEO_GENERATION.value,
    ):
        outputs = stage_outputs.get(stage_name, {})
        ctx.prompts_used.extend(outputs.get("prompts_used", []) or [])
        ctx.artifacts.extend(outputs.get("artifacts", []) or [])

    for shot in ctx.shots:
        shot_id = str(shot.get("shot_id", "") or "")
        if not shot_id:
            continue
        if shot_id in ctx.image_outputs:
            shot.setdefault("image_path", ctx.image_outputs[shot_id])
        if shot_id in ctx.composite_outputs:
            shot["composite_path"] = ctx.composite_outputs[shot_id]
        shot.setdefault("background_reference", _select_location_reference_for_shot(ctx, shot.get("shot_type", "medium_two_shot")))
        shot["character_reference_paths"] = _character_reference_paths(ctx, shot)

    if not ctx.validation_shot_id:
        ctx.validation_shot_id = _select_validation_shot_id(ctx, require_render_source=bool(ctx.image_outputs or ctx.composite_outputs))

    # Restore the SpeakerSlotMap from disk if it exists (written during scene planning).
    if ctx.speaker_slots is None and ctx.scene_layout is not None:
        try:
            from video_forge.jobs.scene_layout import SceneOutputLayout  # already imported above, local avoids circular ref
            slot_path = ctx.scene_layout.root / "json-flow" / "speaker_slots.json"
            if slot_path.exists():
                import json as _json
                ctx.speaker_slots = SpeakerSlotMap(**_json.loads(slot_path.read_text(encoding="utf-8")))
        except Exception as exc:
            logger.debug("Could not restore speaker_slots from disk: %s", exc)

    _restore_degraded_state(ctx, stage_outputs)
    return ctx


async def _free_ollama_for_generation() -> None:
    """Scene generation is Wan2GP-only; there is no separate local LLM unload step."""
    return None


async def _handle_trend_collection(job_id: str, job: Any) -> dict[str, Any]:
    from video_forge.research.engine import get_research_engine

    engine = get_research_engine()
    params = job.parameters or {}
    request = ResearchRequest(
        max_trends=params.get("max_trends", 50),
        regions=params.get("regions", ["US"]),
        sources=params.get("sources"),
    )
    result = await engine.scan_trends(request)
    ctx = _ctx(job_id)
    ctx.research_result = result.model_dump()
    return {
        "total_raw_trends": result.total_raw_trends,
        "total_clusters": result.total_clusters,
        "sources_queried": result.total_sources_queried,
    }


async def _handle_trend_enrichment(job_id: str, job: Any) -> dict[str, Any]:
    from video_forge.research.engine import get_research_engine

    engine = get_research_engine()
    ctx = _ctx(job_id)
    clusters = ctx.research_result.get("top_clusters", [])

    enriched = []
    for cluster in clusters[:5]:
        topic = cluster.get("canonical_topic", "") if isinstance(cluster, dict) else str(cluster)
        if topic:
            try:
                insight = await engine.research_topic(topic)
                enriched.append(insight)
            except Exception as exc:
                logger.warning("Enrichment failed for %s: %s", topic, exc)

    ctx.research_result["enrichments"] = enriched
    return {"enriched_topics": len(enriched)}


async def _handle_idea_generation(job_id: str, job: Any) -> dict[str, Any]:
    from video_forge.core.enums import StoryGenerationMode
    from video_forge.core.schemas.story import InsightBrief
    from video_forge.story.committee import StoryCommittee

    ctx = _ctx(job_id)
    params = job.parameters or {}
    user_idea = params.get("user_idea")

    insight_brief = _build_insight_brief(ctx.research_result) if ctx.research_result else None

    if user_idea and insight_brief:
        mode = StoryGenerationMode.HYBRID
    elif user_idea:
        mode = StoryGenerationMode.USER_IDEA
    else:
        mode = StoryGenerationMode.TREND_TO_STORY

    logger.info("Idea generation mode: %s (user_idea=%s, has_research=%s)",
                mode.value, bool(user_idea), bool(insight_brief))

    committee = StoryCommittee()
    request = StoryCommitteeRequest(
        insight_brief=insight_brief,
        user_idea=user_idea,
        mode=mode,
        num_concepts=params.get("num_concepts", 3),
    )
    result = await committee.run(request)

    ctx.concepts = [c.model_dump() for c in result.concepts]
    ctx.selected_concept = result.selected_concept.model_dump() if result.selected_concept else {}

    return {
        "concepts_generated": len(result.concepts),
        "selected_title": result.selected_concept.title if result.selected_concept else None,
        "mode": mode.value,
    }


def _build_insight_brief(research_result: dict[str, Any]) -> "InsightBrief | None":
    """Convert raw research_result dict into an InsightBrief for the story committee."""
    from video_forge.core.schemas.story import InsightBrief

    clusters = research_result.get("top_clusters", [])
    if not clusters:
        return None

    cluster_ids = []
    themes = []
    visual_opps = []
    for cluster in clusters[:10]:
        if isinstance(cluster, dict):
            cid = cluster.get("cluster_id", cluster.get("canonical_topic", ""))
            cluster_ids.append(cid)
            topic = cluster.get("canonical_topic", "")
            if topic:
                themes.append(topic)
            for motif in cluster.get("visual_motifs", []):
                visual_opps.append(motif)

    enrichments = research_result.get("enrichments", [])
    emotional_hooks = []
    for enr in enrichments:
        if isinstance(enr, dict):
            for hook in enr.get("emotional_hooks", []):
                emotional_hooks.append(hook)
        elif isinstance(enr, str):
            emotional_hooks.append(enr)

    summary_parts = [f"Trending topics: {', '.join(themes[:5])}"]
    if emotional_hooks:
        summary_parts.append(f"Emotional hooks: {', '.join(emotional_hooks[:3])}")

    return InsightBrief(
        cluster_ids=cluster_ids,
        summary=". ".join(summary_parts),
        key_themes=themes[:10],
        emotional_hooks=emotional_hooks[:5],
        visual_opportunities=visual_opps[:5],
    )


async def _handle_story_judging(job_id: str, job: Any) -> dict[str, Any]:
    ctx = _ctx(job_id)
    evaluations = []
    for concept in ctx.concepts:
        scores = concept.get("scores", {})
        evaluations.append({
            "title": concept.get("title", ""),
            "overall_score": scores.get("weighted_total", 0) if isinstance(scores, dict) else 0,
        })
    return {"evaluations": evaluations}


async def _handle_concept_selection(job_id: str, job: Any) -> dict[str, Any]:
    ctx = _ctx(job_id)
    if not ctx.selected_concept and ctx.concepts:
        best = max(ctx.concepts, key=lambda c: c.get("scores", {}).get("weighted_total", 0))
        ctx.selected_concept = best
    return {"selected": ctx.selected_concept.get("title", "none")}


async def _handle_project_planning(job_id: str, job: Any) -> dict[str, Any]:
    from video_forge.core.schemas.story import ConceptCandidate
    from video_forge.planning.project_planner import ProjectPlanner

    ctx = _ctx(job_id)
    params = job.parameters or {}

    concept_data = ctx.selected_concept or params.get("concept", {})
    concept = ConceptCandidate(**concept_data) if concept_data else None

    if concept is None:
        return {"error": "No concept available for planning"}

    planner = ProjectPlanner()
    brief = await planner.create_brief(concept, project_name=params.get("project_name", concept.title))

    ctx.project_brief = brief.model_dump()
    ctx.shots = []
    for scene in brief.scenes:
        for shot in scene.shots:
            ctx.shots.append(shot.model_dump())

    return {
        "project_name": brief.title,
        "total_scenes": len(brief.scenes),
        "total_shots": len(ctx.shots),
    }


def _build_fallback_shots(bible: SceneBible) -> list[ShotPlan]:
    """Return a minimal 3-shot sequence built directly from the SceneBible,
    used when ShotPlanner fails so the pipeline can continue."""
    scene_id = str(uuid.uuid4())
    char_names = [c.name for c in bible.characters[:2]]
    primary = char_names[0] if char_names else "character"
    secondary = char_names[1] if len(char_names) > 1 else primary
    location = bible.location.name

    fallback_defs = [
        {
            "shot_type": ShotType.ESTABLISHING,
            "purpose": "establish location",
            "prompt": f"wide establishing shot, {location}, cinematic, {bible.style_notes}",
            "duration": 4.0,
        },
        {
            "shot_type": ShotType.MEDIUM_TWO_SHOT,
            "purpose": "introduce characters",
            "prompt": f"{primary}, {secondary}, medium two-shot, {bible.emotional_tone}, {location}, {bible.style_notes}",
            "duration": 5.0,
        },
        {
            "shot_type": ShotType.DIALOGUE_CLOSEUP,
            "purpose": "emotional close-up",
            "prompt": f"{primary}, close-up, {bible.emotional_tone} expression, talking, {bible.style_notes}",
            "duration": 5.0,
        },
    ]

    neg = (
        "morphing faces, identity change, slideshow, no motion, blurry, "
        "low quality, extra limbs, deformed hands, nsfw"
    )

    shots: list[ShotPlan] = []
    for i, d in enumerate(fallback_defs):
        shots.append(ShotPlan(
            shot_id=str(uuid.uuid4()),
            scene_id=scene_id,
            sequence_index=i,
            shot_type=d["shot_type"],
            acting_intensity=0.5,
            prompt=d["prompt"],
            negative_prompt=neg,
            story_purpose=d["purpose"],
            camera_language="cinematic",
            motion_guidance="natural character movement",
            duration_seconds=d["duration"],
            characters=char_names,
        ))
    return shots


# FAST_PLANNER_SYSTEM_PROMPT, StillPromptBuilder, LTXVideoPromptBuilder,
# FastPlannerLLMCaller, and build_char_fragment are all imported from
# video_forge.planning.prompt_builder at the top of this module.


def _extract_dialogue_from_prompt(prompt: str) -> list[dict[str, str]]:
    """Extract quoted dialogue lines from a video prompt paragraph."""
    import re
    lines: list[dict[str, str]] = []
    for match in re.finditer(r'"([^"]{3,})"', prompt):
        text = match.group(1).strip()
        if text and not text.startswith("http"):
            lines.append({"speaker": "", "text": text})
    return lines


def _build_fast_clip_plan(
    *,
    video_prompt: str,
    image_prompt: str,
    negative_prompt: str,
    ctx: Any,
    max_clip_seconds: float,
) -> list[dict[str, Any]]:
    """Build a clip plan list for the fast path (1 clip for ≤20 s videos)."""
    clip_duration = max(5.0, min(ctx.target_duration, max_clip_seconds))
    dialogue_lines = _extract_dialogue_from_prompt(video_prompt)
    audio_line = " ".join(d["text"] for d in dialogue_lines) if dialogue_lines else ""
    speaker = dialogue_lines[0]["speaker"] if dialogue_lines else ""
    return [
        {
            "clip_id": "clip_001",
            "prompt": video_prompt,
            "image_prompt": image_prompt,
            "negative_prompt": negative_prompt,
            "target_duration_seconds": clip_duration,
            "start_mode": "new_anchor",
            "continuation_source_clip_id": "",
            "audio_line": audio_line,
            "speaker": speaker,
            "source_shot": {
                "shot_type": "medium_two_shot",
                "prompt": video_prompt,
                "negative_prompt": negative_prompt,
                "acting_intensity": 0.5,
            },
            "anchor_strategy": "image_to_video",
            "artifact_paths": {},
        }
    ]


def _persist_clip_plan(ctx: Any, scene_input: dict) -> None:
    """Persist clip_plan and scene_input to the scene layout json-flow directory."""
    if ctx.scene_layout:
        ctx.scene_layout.save_json("json-flow", "clip_plan.json", ctx.clip_plan)
        ctx.scene_layout.save_json("json-flow", "scene_input.json", scene_input)


async def _handle_fast_scene_planning(
    job_id: str, job: Any, ctx: Any, scene_input: dict, concept: str,
    *,
    character_cards: list[Any] | None = None,
) -> dict[str, Any]:
    """Lightweight planning for short (<=20s) videos: expand prompt to LTX paragraphs, skip full bible."""
    from video_forge.scene_specs import MAX_CLIP_SECONDS

    bus = get_event_bus()
    logger.info("FAST PATH: Short video planning for concept='%s' (%.0fs)", concept, ctx.target_duration)

    await bus.emit_progress(job_id, 0.0, stage="scene_planning", detail="Building deterministic prompt fallbacks…")

    style_str = ctx.style if hasattr(ctx, "style") else scene_input.get("style", "realistic")
    style = VideoStyle(style_str) if style_str in ("realistic", "animation") else VideoStyle.REALISTIC
    ctx.style = style.value

    char_fragment = build_char_fragment(character_cards)

    fallback_video_prompt, negative_prompt = LTXVideoPromptBuilder(style).build(
        concept, ctx.target_duration, character_cards
    )
    fallback_image_prompt, _ = StillPromptBuilder(style).build(concept, character_cards)

    await bus.emit_progress(job_id, 0.0, stage="scene_planning", detail="Calling LLM for scene plan…")

    model_used = "fast_planner_fallback"
    video_prompt, image_prompt, llm_negative = await FastPlannerLLMCaller(style=style).call(
        concept, ctx.target_duration, char_fragment, job_id
    )
    if video_prompt:
        model_used = "fast_planner"
        await bus.emit_progress(job_id, 0.0, stage="scene_planning", detail="LLM returned prompt — parsing…")
    else:
        video_prompt = fallback_video_prompt
        await bus.emit_progress(job_id, 0.0, stage="scene_planning", detail="LLM unavailable — using deterministic fallback")

    if not image_prompt:
        image_prompt = fallback_image_prompt

    if llm_negative:
        negative_prompt = llm_negative

    await bus.emit_progress(job_id, 0.0, stage="scene_planning", detail="Building clip plan…")

    clip_plan = _build_fast_clip_plan(
        video_prompt=video_prompt,
        image_prompt=image_prompt,
        negative_prompt=negative_prompt,
        ctx=ctx,
        max_clip_seconds=MAX_CLIP_SECONDS,
    )

    ctx.clip_plan = clip_plan
    ctx.shots = [clip.get("source_shot", {}) for clip in clip_plan]

    await bus.emit_progress(job_id, 0.0, stage="scene_planning", detail="Writing clip plan and scene input…")
    _persist_clip_plan(ctx, scene_input)

    return {
        "summary": f"Fast path: {len(clip_plan)} clip(s), {ctx.target_duration:.0f}s total",
        "scene_slug": ctx.scene_slug,
        "scene_mode": scene_input.get("scene_mode", "fast_path"),
        "fast_path": True,
        "clips_planned": len(clip_plan),
        "prompts": [video_prompt],
        "negative_prompt": negative_prompt,
        "backend": ctx.scene_backend,
        "resolution": ctx.resolution,
        "aspect_ratio": ctx.aspect_ratio,
        "video_length": ctx.video_length,
        "render_specs": dict(ctx.render_specs),
        "story_driven_multi_clip": len(clip_plan) > 1,
        "render_strategy": "fast_path_direct",
        "target_duration_seconds": ctx.target_duration,
        "model_used": model_used,
        "clip_plan": clip_plan,
        "scene_input": scene_input,
        "output_dir": str(ctx.scene_layout.root) if ctx.scene_layout else "",
    }


async def _handle_scene_planning(job_id: str, job: Any) -> dict[str, Any]:
    from video_forge.jobs.scene_layout import SceneOutputLayout
    from video_forge.planning.clip_planner import build_story_clip_plan
    from video_forge.planning.scene_bible_planner import SceneBiblePlanner
    from video_forge.planning.shot_planner import ShotPlanner
    from video_forge.scene_specs import resolve_scene_render_spec

    ctx = _ctx(job_id)
    params = job.parameters or {}
    scene_input = _normalize_scene_request(params)
    concept = scene_input["concept"] or "Two people confront each other in a hallway"
    ctx.scene_input = scene_input
    ctx.concept = concept
    ctx.scene_slug = _slugify(concept)
    style_str = scene_input.get("style", "realistic")
    ctx.style = style_str if style_str in ("realistic", "animation") else "realistic"
    ctx.scene_backend = _normalize_scene_backend(params.get("backend", "ltx23"))
    render_spec = resolve_scene_render_spec(
        resolution=scene_input.get("resolution"),
        aspect_ratio=scene_input.get("aspect_ratio"),
        video_length=scene_input.get("video_length"),
    )
    ctx.resolution = render_spec.resolution
    ctx.aspect_ratio = render_spec.aspect_ratio
    ctx.video_length = render_spec.video_length
    ctx.render_specs = {
        "resolution": render_spec.resolution,
        "aspect_ratio": render_spec.aspect_ratio,
        "video_length": render_spec.video_length,
        "width": render_spec.width,
        "height": render_spec.height,
        "fps": render_spec.fps,
        "target_seconds": render_spec.target_seconds,
    }
    ctx.story_driven_multi_clip = render_spec.story_driven_multi_clip
    ctx.quality_preset = "scene_story"
    ctx.render_scope = "full_scene"
    ctx.scene_length = render_spec.video_length
    ctx.duration_profile = render_spec.video_length
    ctx.target_duration = render_spec.target_seconds
    selected_cards = await _load_character_cards(scene_input)
    ctx.character_registry = {card.name: card for card in selected_cards}

    settings = get_settings()
    ctx.scene_layout = SceneOutputLayout(
        settings.storage.output_dir, ctx.scene_slug, concept=concept
    )
    logger.info("Scene output folder: %s", ctx.scene_layout.root)

    from video_forge.logging_config import attach_scene_log
    try:
        ctx._scene_log_handler = attach_scene_log(ctx.scene_layout.logs_dir)
        logger.info("Per-scene log attached: %s", ctx.scene_layout.logs_dir / "pipeline.log")
    except Exception as exc:
        logger.warning("Could not attach per-scene log: %s", exc)

    is_fast_path = ctx.target_duration <= 20.0
    ctx.fast_path = is_fast_path

    if is_fast_path:
        # For short videos, character cards enrich the prompt rather than
        # triggering the full bible/character-generation pipeline.
        # Image paths may be stored as API URLs; resolve them to filesystem paths.
        if selected_cards:
            for card in selected_cards:
                existing_refs = []
                for img in card.images:
                    fs_path = _resolve_character_image_path(img.path)
                    if fs_path and fs_path not in existing_refs:
                        existing_refs.append(fs_path)
                if existing_refs:
                    ctx.character_stills[card.name] = existing_refs
                    logger.info(
                        "Character '%s': %d reference image(s) resolved to filesystem paths",
                        card.name, len(existing_refs),
                    )
        return await _handle_fast_scene_planning(
            job_id, job, ctx, scene_input, concept,
            character_cards=selected_cards,
        )

    bus = get_event_bus()
    logger.info(
        "Scene planning: concept='%s', backend=%s, %s %s, target=%.0fs",
        concept,
        ctx.scene_backend,
        ctx.resolution,
        ctx.aspect_ratio,
        ctx.target_duration,
    )

    await bus.emit_progress(job_id, 0.0, stage="scene_planning", detail="Calling LLM to create scene bible…")

    model_used = ""
    planner = SceneBiblePlanner()
    bible = await planner.create_scene_bible(concept, target_duration=ctx.target_duration)
    planner_meta = getattr(planner, "last_llm_meta", {}) or {}
    if planner_meta.get("fallback_used"):
        _record_degraded(ctx, f"scene_planner_fallback:{planner_meta.get('fallback_reason', 'unknown')}")

    if scene_input.get("location_hint"):
        location_hint = scene_input["location_hint"]
        if location_hint.lower() not in bible.location.description.lower():
            bible.location.description = f"{location_hint}. {bible.location.description}".strip(". ")
        if not bible.location.name or bible.location.name.lower() == "unknown location":
            bible.location.name = location_hint

    if scene_input.get("mood") and scene_input["mood"].lower() not in bible.emotional_tone.lower():
        bible.emotional_tone = scene_input["mood"]

    if scene_input.get("rough_dialogue"):
        speaker_pool = [card.name for card in selected_cards] or [char.name for char in bible.characters]
        parsed_rough_dialogue = _parse_rough_dialogue_lines(
            scene_input["rough_dialogue"],
            speaker_pool,
        )
        existing_lines = " ".join(line.text for line in bible.dialogue_plan).lower()
        parsed_text = " ".join(line.text for line in parsed_rough_dialogue).lower()
        if parsed_rough_dialogue and (not bible.dialogue_plan or parsed_text not in existing_lines):
            bible.dialogue_plan = parsed_rough_dialogue

    if selected_cards:
        requested_bibles = [_character_card_to_bible(card) for card in selected_cards[:4]]
        rename_map: dict[str, str] = {}
        for idx, existing_char in enumerate(bible.characters):
            if idx >= len(requested_bibles):
                break
            rename_map[existing_char.name] = requested_bibles[idx].name

        bible.characters = requested_bibles
        for idx, line in enumerate(bible.dialogue_plan):
            if line.speaker in rename_map:
                line.speaker = rename_map[line.speaker]
            elif idx < len(requested_bibles):
                line.speaker = requested_bibles[min(idx, len(requested_bibles) - 1)].name

        if not bible.wardrobe_choices:
            bible.wardrobe_choices = []
            for card in selected_cards:
                if card.default_outfits:
                    outfit = card.default_outfits[0]
                    bible.wardrobe_choices.append(WardrobeChoice(
                        character_name=card.name,
                        outfit_name=outfit.name,
                        description=outfit.description,
                        tags=outfit.tags,
                    ))

    ctx.scene_bible = bible

    await bus.emit_progress(job_id, 0.0, stage="scene_planning", detail=f"Scene bible created: '{bible.title}' — building timeline…")

    try:
        from video_forge.planning.timeline import TimelineBuilder

        ctx.scene_timeline = TimelineBuilder(
            fps=24, target_duration=ctx.target_duration,
        ).build_from_bible(bible)
    except Exception as exc:
        logger.warning("Timeline build failed (%s) — proceeding without scene_timeline", exc)
        ctx.scene_timeline = None

    try:
        model_used = planner_meta.get("actual_model") or planner_meta.get("preferred_model") or "fallback"
    except Exception:
        model_used = "fallback"

    await bus.emit_progress(job_id, 0.0, stage="scene_planning", detail="Planning shot sequence…")

    shot_planner = ShotPlanner()
    shot_plan_fallback = False
    shot_plan_fallback_reason = ""
    try:
        shots = await shot_planner.plan_scene_shots(
            bible,
            ctx.quality_preset,
            target_duration=ctx.target_duration,
            scene_timeline=ctx.scene_timeline,
        )
    except Exception as exc:
        logger.warning(
            "Shot planning failed (%s) — using built-in fallback shots. "
            "The scene will still proceed with a basic 3-shot sequence.",
            exc,
        )
        shots = _build_fallback_shots(bible)
        shot_plan_fallback = True
        shot_plan_fallback_reason = str(exc)

    await bus.emit_progress(job_id, 0.0, stage="scene_planning", detail=f"Building clip plan from {len(shots)} shots…")

    ctx.shots = [s.model_dump() for s in shots]
    ctx.clip_plan = build_story_clip_plan(
        ctx.shots,
        scene_timeline=ctx.scene_timeline,
        target_seconds=ctx.target_duration,
    )
    ctx.validation_shot_id = _select_validation_shot_id(ctx, require_render_source=False)

    # Build a stable SpeakerSlotMap from the scene bible characters. Each
    # character is assigned a deterministic slot index based on order of
    # appearance. The slot map is reused across all subsequent stages.
    slot_map = ctx.speaker_slots or SpeakerSlotMap()
    for char in bible.characters:
        card = ctx.character_registry.get(char.name)
        char_id = card.character_id if card else char.character_id or ""
        voice_id = (card.voice_id if card else "") or char.voice_id or ""
        slot_map.get_or_assign(
            character_name=char.name,
            character_id=char_id,
            voice_id=voice_id,
        )
    ctx.speaker_slots = slot_map

    logger.info(
        "Scene bible created: '%s' with %d characters, %d dialogue lines, %d shots, %d clips",
        bible.title,
        len(bible.characters),
        len(bible.dialogue_plan),
        len(ctx.shots),
        len(ctx.clip_plan),
    )

    char_summaries = "\n".join(f"  - {c.name}: {c.appearance}" for c in bible.characters)
    dialogue_summaries = "\n".join(f"  - {d.speaker}: \"{d.text}\"" for d in bible.dialogue_plan)
    bible_summary = (
        f"Title: {bible.title}\n"
        f"Location: {bible.location.name} — {bible.location.description}\n"
        f"Tone: {bible.emotional_tone} | Type: {bible.scene_type}\n"
        f"Style: {bible.style_notes}\n"
        f"Characters:\n{char_summaries}\n"
        f"Dialogue:\n{dialogue_summaries}"
    )

    timeline_summary = None
    if ctx.scene_timeline is not None and hasattr(ctx.scene_timeline, "summary"):
        try:
            timeline_summary = ctx.scene_timeline.summary()
        except Exception:
            timeline_summary = None

    await bus.emit_progress(
        job_id, 0.0, stage="scene_planning",
        detail=f"Writing plan files — {len(ctx.clip_plan)} clip(s), {len(ctx.shots)} shot(s)…",
    )

    if ctx.scene_layout:
        ctx.scene_layout.save_json("scripts", "scene_bible.json", bible.model_dump())
        ctx.scene_layout.save_json("json-flow", "shot_plans.json", ctx.shots)
        ctx.scene_layout.save_json("json-flow", "clip_plan.json", ctx.clip_plan)
        ctx.scene_layout.save_json("json-flow", "scene_input.json", scene_input)
        ctx.scene_layout.save_json("json-flow", "speaker_slots.json", ctx.speaker_slots.model_dump())
        if timeline_summary is not None:
            ctx.scene_layout.save_json("json-flow", "scene_timeline.json", timeline_summary)

    return {
        "summary": f"Scene bible '{bible.title}' with {len(ctx.clip_plan)} story-driven clip(s)",
        "scene_title": bible.title,
        "scene_slug": ctx.scene_slug,
        "scene_mode": scene_input["scene_mode"],
        "selected_characters": [card.name for card in selected_cards],
        "character_mentions": scene_input.get("character_mentions", []),
        "bible_summary": bible_summary,
        "dialogue_lines": len(bible.dialogue_plan),
        "shots_planned": len(ctx.shots),
        "clips_planned": len(ctx.clip_plan),
        "shot_types": [s.get("shot_type", "unknown") for s in ctx.shots],
        "emotional_tone": bible.emotional_tone,
        "scene_type": bible.scene_type,
        "backend": ctx.scene_backend,
        "resolution": ctx.resolution,
        "aspect_ratio": ctx.aspect_ratio,
        "video_length": ctx.video_length,
        "render_specs": dict(ctx.render_specs),
        "story_driven_multi_clip": ctx.story_driven_multi_clip,
        "render_strategy": "story_driven_clip_plan",
        "composition_strategy": "anchor_or_continuation_per_clip",
        "scene_length": ctx.video_length,
        "duration_profile": ctx.video_length,
        "target_duration_seconds": ctx.target_duration,
        "model_used": model_used,
        "llm_meta": planner_meta,
        "scene_timeline": timeline_summary,
        "scene_bible": bible.model_dump(),
        "shot_plans": ctx.shots,
        "clip_plan": ctx.clip_plan,
        "scene_input": scene_input,
        "output_dir": str(ctx.scene_layout.root) if ctx.scene_layout else "",
        "fallback_used": shot_plan_fallback,
        "fallback_reason": shot_plan_fallback_reason if shot_plan_fallback else "",
    }


async def _handle_scene_expansion(job_id: str, job: Any) -> dict[str, Any]:
    ctx = _ctx(job_id)
    bible = ctx.scene_bible
    if bible is None:
        return {"summary": "No scene bible available — skipping expansion", "expanded": False}

    system_prompt = (
        "You are a video story expander. Given a scene bible summary, write a vivid, "
        "detailed narrative expansion (3-5 paragraphs) that brings the scene to life. "
        "Describe the environment, the characters' internal states, the tension or emotion, "
        "and the key dramatic beats. Also provide 3-5 genre tags. "
        "Return JSON: {\"expanded_story\": \"...\", \"genre_tags\": [\"...\"]}. "
        "IMPORTANT: Write expanded_story as plain flowing prose only. "
        "Do not use markdown, bullet points, dashes, numbered lists, headers, asterisks, or any formatting symbols. "
        "No hyphens at the start of lines. No bold or italic markers. Pure narrative sentences only."
    )
    user_prompt = (
        f"Scene: {bible.title}\n"
        f"Location: {bible.location.name} — {bible.location.description}\n"
        f"Characters: {', '.join(c.name + ' (' + c.appearance[:60] + ')' for c in bible.characters)}\n"
        f"Tone: {bible.emotional_tone}\n"
        f"Type: {bible.scene_type}\n"
        f"Dialogue lines: {len(bible.dialogue_plan)}\n\n"
        f"Original concept: {ctx.concept}\n\n"
        "Expand this into a rich narrative and provide genre tags."
    )

    model_used = "fallback"
    logger.info("[EXPANSION] Sending prompt to LLM (%d chars): %s...", len(user_prompt), user_prompt[:300])
    try:
        registry = get_llm_registry()
        messages = [LLMMessage(role="user", content=user_prompt)]
        response, llm_meta = await registry.generate_for_role(
            ModelRole.WRITER,
            messages,
            system_prompt=system_prompt,
            job_id=job_id,
        )
        model_used = response.model or llm_meta.get("actual_model", "fallback")
        logger.info(
            "[EXPANSION] LLM response: model=%s, content_len=%d, finish=%s",
            model_used, len(response.content), response.finish_reason,
        )
        if llm_meta.get("fallback_used"):
            _record_degraded(ctx, f"scene_expansion_fallback:{llm_meta.get('fallback_reason', 'unknown')}")

        data = _extract_json(response.content)
        ctx.expanded_story = data.get("expanded_story", response.content[:2000])
        ctx.genre_tags = data.get("genre_tags", [])
        logger.info(
            "[EXPANSION] Parsed: story_len=%d, tags=%s",
            len(ctx.expanded_story), ctx.genre_tags,
        )
    except Exception as exc:
        logger.warning("Scene expansion LLM call failed (%s) — using concept as-is", exc, exc_info=True)
        ctx.expanded_story = f"Scene: {bible.title}. {bible.location.description}. {bible.emotional_tone} atmosphere."
        ctx.genre_tags = [bible.scene_type, "video"]

    if ctx.scene_layout and ctx.expanded_story:
        ctx.scene_layout.save_json(
            "scripts",
            "expanded_story.json",
            {"story": ctx.expanded_story, "genre_tags": ctx.genre_tags},
        )

    return {
        "summary": f"Expanded scene into {len(ctx.expanded_story)} chars with {len(ctx.genre_tags)} genre tags",
        "expanded_story": ctx.expanded_story,
        "genre_tags": ctx.genre_tags,
        "model_used": model_used,
    }


async def _handle_character_generation(job_id: str, job: Any) -> dict[str, Any]:
    await _free_ollama_for_generation()
    from video_forge.generation.image.wangp_image import WanGPImageGenerator
    from video_forge.planning.prompt_compiler import PromptCompiler

    ctx = _ctx(job_id)
    bible = ctx.scene_bible
    if bible is None or not bible.characters:
        return {"summary": "No characters to generate", "characters_generated": 0}

    settings = get_settings()
    generator = WanGPImageGenerator()
    compiler = PromptCompiler(ctx.video_style)

    generated = 0
    artifacts: list[dict[str, Any]] = []

    view_specs = _character_view_specs_for_context(ctx)

    for char in bible.characters:
        char_name_slug = _slugify(char.name, max_words=2, max_len=20)
        registry_card = next(
            (card for name, card in ctx.character_registry.items() if name.lower() == char.name.lower()),
            None,
        )

        existing_paths = []
        if registry_card:
            existing_paths = [
                img.path for img in registry_card.images
                if Path(img.path).exists()
            ]

        if existing_paths:
            ctx.character_stills[char.name] = list(existing_paths)
            char.reference_image_paths = list(existing_paths)
            for idx, path in enumerate(existing_paths):
                artifacts.append({
                    "name": Path(path).name,
                    "path": path,
                    "type": "character_still",
                    "role": f"Registered character reference {idx + 1} for {char.name}",
                })
            logger.info("[CHARGEN] Reusing %d registered references for '%s'", len(existing_paths), char.name)
            continue

        generated_paths: list[str] = []
        for view_name, view_tags in view_specs:
            prompt, neg_prompt = compiler.compile_image_prompt(
                {
                    "shot_type": "character_intro",
                    "characters": [char.name],
                    "character_action": view_tags,
                    "camera_language": view_tags,
                    "emotional_beat": char.emotional_baseline,
                },
                bible,
                source_role="character_sheet",
                character_override=char,
            )
            logger.info("[CHARGEN] Generating %s for '%s': %s...", view_name, char.name, prompt[:150])

            request = ImageRequest(
                prompt=prompt,
                negative_prompt=neg_prompt,
                width=settings.image.char_still_width,
                height=settings.image.char_still_height,
                steps=settings.image.default_steps,
                cfg_scale=settings.image.default_cfg_scale,
                sampler=settings.image.default_sampler,
                scheduler=settings.image.default_scheduler,
                seed=-1,
            )
            result = await generator.generate(request)
            if result.error:
                logger.error("Character still generation failed for %s (%s): %s", char.name, view_name, result.error)
                continue

            if not result.output_paths:
                continue

            original_path = Path(result.output_paths[0])
            meaningful_name = f"char_{char_name_slug}_{view_name}.png"
            renamed_path = original_path.parent / meaningful_name
            try:
                shutil.move(str(original_path), str(renamed_path))
            except Exception:
                renamed_path = original_path

            generated_paths.append(str(renamed_path))
            artifacts.append({
                "name": meaningful_name,
                "path": str(renamed_path),
                "type": "character_still",
                "role": f"{view_name.replace('_', ' ')} reference for {char.name}",
                "prompt": prompt[:200],
            })
            logger.info("Character still saved: %s", renamed_path)

        if generated_paths:
            ctx.character_stills[char.name] = generated_paths
            char.reference_image_paths = generated_paths
            generated += len(generated_paths)

    ctx.artifacts.extend(artifacts)
    return {
        "summary": (
            f"Prepared character references for {len(bible.characters)} character(s); "
            f"generated {generated} new still(s) using {len(view_specs)} reference view(s) per generated character"
        ),
        "characters_generated": generated,
        "total_characters": len(bible.characters),
        "reference_views_per_character": len(view_specs),
        "reference_strategy": "minimal_validation_refs" if ctx.render_scope == "validation_segment" else "full_character_sheet",
        "artifacts": artifacts,
        "character_reference_map": ctx.character_stills,
    }


async def _handle_action_planning(job_id: str, job: Any) -> dict[str, Any]:
    ctx = _ctx(job_id)
    bible = ctx.scene_bible
    if bible is None or not ctx.shots:
        return {"summary": "No scene data for action planning", "beats_planned": 0}

    shot_descriptions = []
    for i, shot in enumerate(ctx.shots):
        shot_descriptions.append(
            f"Shot {i+1} [{shot.get('shot_type', 'medium')}]: "
            f"purpose={shot.get('story_purpose', 'scene progression')}, "
            f"characters={shot.get('characters', [])}"
        )

    system_prompt = (
        "You are a video action choreographer. Plan specific physical action beats "
        "for each shot in the scene. For each shot, describe the key motion, blocking, "
        "character positions, and emotional energy level (0.0-1.0). "
        "Return JSON: {\"beats\": [{\"shot_index\": 0, \"motion\": \"...\", "
        "\"blocking\": \"...\", \"energy\": 0.5, \"key_action\": \"...\"}]}. "
        "IMPORTANT: All string values must be plain prose sentences only. "
        "Do not use markdown, bullet points, dashes at line starts, numbered lists, headers, or formatting symbols."
    )
    user_prompt = (
        f"Scene: {bible.title}\n"
        f"Tone: {bible.emotional_tone}\n"
        f"Type: {bible.scene_type}\n\n"
        f"Shots:\n" + "\n".join(shot_descriptions) + "\n\n"
        "Plan action beats for each shot."
    )

    model_used = "fallback"
    logger.info("[ACTION] Sending prompt to LLM (%d chars): %s...", len(user_prompt), user_prompt[:300])
    try:
        registry = get_llm_registry()
        messages = [LLMMessage(role="user", content=user_prompt)]
        response, llm_meta = await registry.generate_for_role(
            ModelRole.PLANNER,
            messages,
            system_prompt=system_prompt,
            job_id=job_id,
        )
        model_used = response.model or llm_meta.get("actual_model", "fallback")
        logger.info(
            "[ACTION] LLM response: model=%s, content_len=%d, finish=%s",
            model_used, len(response.content), response.finish_reason,
        )
        if llm_meta.get("fallback_used"):
            _record_degraded(ctx, f"action_planner_fallback:{llm_meta.get('fallback_reason', 'unknown')}")

        data = _extract_json(response.content)
        beats = data.get("beats", [])
        ctx.action_beats = beats
        logger.info("[ACTION] Parsed %d beats, first=%s", len(beats), str(beats[0])[:200] if beats else "none")

        for beat in beats:
            idx = beat.get("shot_index", -1)
            if 0 <= idx < len(ctx.shots):
                ctx.shots[idx]["motion_guidance"] = beat.get("motion", "")
                ctx.shots[idx]["acting_intensity"] = beat.get("energy", 0.5)
                ctx.shots[idx]["key_action"] = beat.get("key_action", "")
    except Exception as exc:
        logger.warning("Action planning LLM call failed (%s) — using defaults", exc, exc_info=True)
        ctx.action_beats = [
            {"shot_index": i, "motion": "natural movement", "energy": 0.5}
            for i in range(len(ctx.shots))
        ]

    beats_text = "\n".join(
        f"Shot {b.get('shot_index', '?')}: {b.get('key_action', b.get('motion', 'natural movement'))} (energy={b.get('energy', 0.5)})"
        for b in ctx.action_beats
    )
    if ctx.scene_layout and ctx.action_beats:
        ctx.scene_layout.save_json("scripts", "action_beats.json", ctx.action_beats)
    return {
        "summary": f"Planned {len(ctx.action_beats)} action beats across {len(ctx.shots)} shots",
        "beats_planned": len(ctx.action_beats),
        "beats_text": beats_text,
        "action_beats": ctx.action_beats,
        "model_used": model_used,
    }


async def _handle_dialogue_planning(job_id: str, job: Any) -> dict[str, Any]:
    ctx = _ctx(job_id)
    bible = ctx.scene_bible
    if bible is None or not bible.dialogue_plan:
        return {"summary": "No dialogue to plan", "lines_planned": 0}

    system_prompt = (
        "You are a video dialogue director. Enrich each dialogue line with delivery "
        "timing (seconds), emotional intensity (0.0-1.0), voice direction, and subtitle "
        "display timing. Return JSON: {\"lines\": [{\"speaker\": \"...\", \"text\": \"...\", "
        "\"delivery_seconds\": 2.5, \"intensity\": 0.7, \"voice_direction\": \"...\", "
        "\"subtitle_start\": 0.0, \"subtitle_end\": 2.5}]}. "
        "IMPORTANT: All string values must be plain prose only. "
        "Do not use markdown, bullet points, dashes at line starts, numbered lists, headers, or formatting symbols."
    )
    dialogue_text = "\n".join(
        f"  {d.speaker}: \"{d.text}\" [{d.emotion}] ({d.action})"
        for d in bible.dialogue_plan
    )
    user_prompt = (
        f"Scene: {bible.title}\n"
        f"Tone: {bible.emotional_tone}\n\n"
        f"Dialogue:\n{dialogue_text}\n\n"
        "Enrich each line with timing and delivery details."
    )

    model_used = "fallback"
    logger.info("[DIALOGUE] Sending prompt to LLM (%d chars): %s...", len(user_prompt), user_prompt[:300])
    try:
        registry = get_llm_registry()
        messages = [LLMMessage(role="user", content=user_prompt)]
        response, llm_meta = await registry.generate_for_role(
            ModelRole.PLANNER,
            messages,
            system_prompt=system_prompt,
            job_id=job_id,
        )
        model_used = response.model or llm_meta.get("actual_model", "fallback")
        logger.info(
            "[DIALOGUE] LLM response: model=%s, content_len=%d, finish=%s",
            model_used, len(response.content), response.finish_reason,
        )
        if llm_meta.get("fallback_used"):
            _record_degraded(ctx, f"dialogue_planner_fallback:{llm_meta.get('fallback_reason', 'unknown')}")

        data = _extract_json(response.content)
        ctx.dialogue_enriched = data.get("lines", [])
        logger.info("[DIALOGUE] Parsed %d enriched lines", len(ctx.dialogue_enriched))
    except Exception as exc:
        logger.warning("Dialogue planning LLM call failed (%s) — using raw dialogue", exc, exc_info=True)
        cumulative = 0.0
        for d in bible.dialogue_plan:
            dur = max(1.5, len(d.text) * 0.08)
            ctx.dialogue_enriched.append({
                "speaker": d.speaker, "text": d.text,
                "delivery_seconds": round(dur, 1),
                "intensity": 0.5,
                "voice_direction": d.emotion,
                "subtitle_start": round(cumulative, 1),
                "subtitle_end": round(cumulative + dur, 1),
            })
            cumulative += dur

    dialogue_text = "\n".join(
        f"{line.get('speaker', '?')}: \"{line.get('text', '')}\" "
        f"[{line.get('voice_direction', '')}] ({line.get('delivery_seconds', 0)}s)"
        for line in ctx.dialogue_enriched
    )
    if ctx.scene_layout and ctx.dialogue_enriched:
        ctx.scene_layout.save_json("scripts", "dialogue_plan.json", ctx.dialogue_enriched)
    return {
        "summary": f"Planned {len(ctx.dialogue_enriched)} dialogue lines with timing",
        "lines_planned": len(ctx.dialogue_enriched),
        "dialogue_text": dialogue_text,
        "dialogue_enriched": ctx.dialogue_enriched,
        "model_used": model_used,
    }


async def _handle_prompt_compilation(job_id: str, job: Any) -> dict[str, Any]:
    from video_forge.assets.shot_compiler import get_shot_compiler
    from video_forge.planning.prompt_compiler import PromptCompiler

    ctx = _ctx(job_id)
    if not ctx.clip_plan or ctx.scene_bible is None:
        return {"summary": "No story clips to compile prompts for", "prompts_compiled": 0}

    compiler = PromptCompiler(ctx.video_style)
    compiled_prompts: list[dict[str, Any]] = []
    ctx.compiled_prompts = {}

    # Pre-compile a shot package for the overall scene concept so we can inject
    # asset-derived prompt fragments and image refs into every clip.
    scene_concept = str(ctx.concept or "")
    extra_char_ids = list(ctx.character_registry.keys()) if ctx.character_registry else []
    shot_pkg = None
    if scene_concept or extra_char_ids:
        try:
            shot_compiler = get_shot_compiler()
            async with get_db_session() as _pkg_session:
                shot_pkg = await shot_compiler.compile(
                    _pkg_session, scene_concept, extra_character_ids=extra_char_ids
                )
            ctx.compiled_shot_package = shot_pkg
        except Exception as _pkg_exc:
            logger.warning("ShotCompiler could not compile scene package: %s", _pkg_exc)

    for idx, clip in enumerate(ctx.clip_plan):
        clip_id = str(clip.get("clip_id", f"clip_{idx+1:03d}"))
        shot = dict(clip.get("source_shot") or {})
        shot_type = str(shot.get("shot_type", "medium_two_shot") or "medium_two_shot")
        prompt, neg_prompt = compiler.compile_shot_prompt(
            shot,
            ctx.scene_bible,
            prev_shot_summary=str(ctx.clip_plan[idx - 1].get("prompt", ""))[:240] if idx > 0 else "",
            backend=ctx.scene_backend,
            concept=str(ctx.concept or ""),
            compiled_package=shot_pkg,
        )
        image_prompt, image_neg_prompt = compiler.compile_image_prompt(
            shot,
            ctx.scene_bible,
            source_role="clip_anchor",
            compiled_package=shot_pkg,
        )

        # Inject asset image refs from the compiled package into the clip metadata
        # so still/video generation can pick them up as reference images.
        if shot_pkg and shot_pkg.image_refs:
            existing_refs = clip.get("image_refs") or []
            merged_refs = list(existing_refs)
            for ref in shot_pkg.image_refs:
                if ref not in merged_refs:
                    merged_refs.append(ref)
            clip["image_refs"] = merged_refs

        if shot_pkg and shot_pkg.lora_refs:
            clip.setdefault("lora_refs", shot_pkg.lora_refs)

        clip["prompt"] = prompt
        clip["negative_prompt"] = neg_prompt
        clip["image_prompt"] = image_prompt
        clip["image_negative_prompt"] = image_neg_prompt
        ctx.compiled_prompts[clip_id] = {
            "prompt": prompt,
            "negative": neg_prompt,
            "image_prompt": image_prompt,
            "image_negative": image_neg_prompt,
        }
        compiled_prompts.append({
            "clip_id": clip_id,
            "clip_number": idx + 1,
            "shot_type": shot_type,
            "start_mode": clip.get("start_mode", "new_anchor"),
            "prompt": prompt,
            "negative": neg_prompt,
            "image_prompt": image_prompt,
            "image_negative": image_neg_prompt,
        })
        logger.info("Compiled prompt for clip %d [%s]: %s...", idx + 1, shot_type, prompt[:100])

    if ctx.scene_layout:
        ctx.scene_layout.save_json("json-flow", "compiled_prompts.json", ctx.compiled_prompts)
        ctx.scene_layout.save_json("json-flow", "clip_plan.json", ctx.clip_plan)

    return {
        "summary": f"Compiled {len(compiled_prompts)} prompt packs for the story clip plan",
        "prompts_compiled": len(compiled_prompts),
        "prompts_used": compiled_prompts,
        "compiled_prompts": ctx.compiled_prompts,
        "clip_plan": ctx.clip_plan,
        "output_dir": str(ctx.scene_layout.root) if ctx.scene_layout else "",
    }


def _validation_target_shot(ctx: _SharedContext) -> dict[str, Any] | None:
    target_shot_id = str(ctx.validation_shot_id or "").strip()
    if not target_shot_id:
        return None
    return next(
        (shot for shot in ctx.shots if str(shot.get("shot_id", "") or "").strip() == target_shot_id),
        None,
    )


def _character_view_specs_for_context(ctx: _SharedContext) -> list[tuple[str, str]]:
    base_specs = [
        ("front_neutral", "full body, front view, neutral pose"),
        ("three_quarter_focus", "three quarter view, calm focused expression, full body"),
        ("profile_soft", "profile view, relaxed pose, clean silhouette"),
    ]
    # For full_scene runs with no user-registered characters, generate only 1 view
    # to avoid spending 15+ minutes on LLM-invented characters that aren't critical.
    if ctx.render_scope != "validation_segment":
        has_user_characters = bool(ctx.character_registry)
        return base_specs if has_user_characters else [base_specs[1]]

    validation_shot = _validation_target_shot(ctx) or {}
    shot_type = str(validation_shot.get("shot_type", "") or "").strip()
    if shot_type in {"action_wide", "tracking_run", "character_intro", "power_up", "pan_across", "aerial"}:
        return base_specs[:2]
    return [base_specs[1]]


def _location_pack_spec_catalog() -> dict[str, tuple[str, str, str]]:
    return {
        "establishing": ("establishing", "establishing", "empty environment overview"),
        "reverse_angle": ("reverse_angle", "over_shoulder", "reverse angle background framing"),
        "side_angle": ("side_angle", "medium_two_shot", "side angle environment framing"),
        "closeup_bg": ("closeup_bg", "dialogue_closeup", "close-up compatible background crop"),
        "ots_bg": ("ots_bg", "over_shoulder", "over the shoulder compatible background crop"),
        "insert_bg": ("insert_bg", "insert", "insert-shot prop framing"),
    }


def _location_pack_view_for_shot_type(shot_type: str) -> str:
    if shot_type == "establishing":
        return "establishing"
    if shot_type in {"dialogue_closeup", "reaction", "emotional_closeup", "character_intro", "silhouette"}:
        return "closeup_bg"
    if shot_type == "over_shoulder":
        return "ots_bg"
    if shot_type == "insert":
        return "insert_bg"
    return "side_angle"


def _location_pack_specs_for_target_shots(
    target_shots: list[dict[str, Any]],
    *,
    render_scope: str,
    has_user_characters: bool = False,
) -> list[tuple[str, str, str]]:
    catalog = _location_pack_spec_catalog()
    if not target_shots:
        return [catalog["establishing"]]

    needed_keys: list[str] = []
    for shot in target_shots:
        shot_type = str(shot.get("shot_type", "medium_two_shot") or "medium_two_shot")
        view_key = _location_pack_view_for_shot_type(shot_type)
        if view_key not in needed_keys:
            needed_keys.append(view_key)

    if render_scope != "validation_segment" and "establishing" not in needed_keys:
        needed_keys.insert(0, "establishing")

    # Without user-registered characters, limit to the 2 most useful views to save
    # generation time. Side-angle covers medium shots; establishing covers wide shots.
    if not has_user_characters and render_scope != "validation_segment":
        priority_keys = ["establishing", "side_angle"]
        needed_keys = [k for k in needed_keys if k in priority_keys] or needed_keys[:2]

    return [catalog[key] for key in needed_keys if key in catalog]


def _select_location_reference_for_shot(ctx: _SharedContext, shot_type: str) -> str:
    preferred_key = _location_pack_view_for_shot_type(shot_type)
    fallback_order = [
        preferred_key,
        "side_angle",
        "establishing",
        "closeup_bg",
        "ots_bg",
        "reverse_angle",
        "insert_bg",
    ]
    for key in fallback_order:
        path = ctx.location_pack.get(key, "")
        if path:
            return path
    return next(iter(ctx.location_pack.values()), "")


def _character_reference_paths(ctx: _SharedContext, shot: dict[str, Any]) -> list[str]:
    refs: list[str] = []
    for name in shot.get("characters", []) or []:
        for path in ctx.character_stills.get(name, []):
            if Path(path).exists() and path not in refs:
                refs.append(path)
    return refs


async def _generate_location_pack(
    ctx: _SharedContext,
    generator: Any,
    compiler: Any,
    vision_verifier: Any,
    target_shots: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    if ctx.scene_bible is None or ctx.location_pack:
        return [], []

    settings = get_settings()
    artifacts: list[dict[str, Any]] = []
    prompts: list[dict[str, Any]] = []
    chain_reference = ""

    for view_key, shot_type, action_text in _location_pack_specs_for_target_shots(
        target_shots,
        render_scope=ctx.render_scope,
        has_user_characters=bool(ctx.character_registry),
    ):
        shot_data = {
            "shot_type": shot_type,
            "characters": [],
            "character_action": action_text,
            "camera_language": shot_type.replace("_", " "),
            "emotional_beat": ctx.scene_bible.visual_tone or ctx.scene_bible.emotional_tone,
        }
        prompt, neg_prompt = compiler.compile_image_prompt(
            shot_data,
            ctx.scene_bible,
            source_role="location_pack",
        )
        reference_paths = [chain_reference] if chain_reference and Path(chain_reference).exists() else []
        request = ImageRequest(
            prompt=prompt,
            negative_prompt=neg_prompt,
            width=settings.image.default_width,
            height=settings.image.default_height,
            steps=settings.image.default_steps,
            cfg_scale=settings.image.default_cfg_scale,
            sampler=settings.image.default_sampler,
            scheduler=settings.image.default_scheduler,
            reference_image_paths=reference_paths,
            seed=-1,
        )
        result = await generator.generate(request)
        if result.error or not result.output_paths:
            logger.warning("Location pack view %s failed: %s", view_key, result.error)
            continue

        candidate_path = result.output_paths[0]
        review_passed = True
        if vision_verifier:
            review = await vision_verifier.review_image(
                candidate_path,
                intended_prompt=prompt,
                scene_location=ctx.scene_bible.location.prompt_description,
                intended_shot_type=shot_type,
            )
            review_passed = review.passed
            if not review.passed:
                logger.warning("Location pack review failed for %s: %s", view_key, "; ".join(review.rejection_reasons[:2]))
        else:
            _record_degraded(ctx, "image_review_unavailable")

        original_path = Path(candidate_path)
        meaningful_name = f"location_{view_key}_{ctx.scene_slug}.png"
        renamed_path = original_path.parent / meaningful_name
        try:
            shutil.move(str(original_path), str(renamed_path))
        except Exception:
            renamed_path = original_path

        ctx.location_pack[view_key] = str(renamed_path)
        chain_reference = str(renamed_path)
        artifacts.append({
            "name": meaningful_name,
            "path": str(renamed_path),
            "type": "location_pack",
            "role": f"Location pack view: {view_key}",
            "prompt": prompt[:220],
            "review_passed": review_passed,
        })
        prompts.append({
            "shot_id": f"location:{view_key}",
            "shot_type": shot_type,
            "prompt": prompt[:300],
            "negative": neg_prompt[:180],
        })

    return artifacts, prompts


def _should_generate_composite_for_shot(ctx: _SharedContext, shot: dict[str, Any]) -> bool:
    shot_type = str(shot.get("shot_type", "medium_two_shot") or "medium_two_shot")
    char_count = len(list(shot.get("characters", []) or []))

    if ctx.render_scope == "validation_segment":
        return shot_type in {"medium_two_shot", "over_shoulder", "action_wide"} and char_count > 1

    if char_count > 1:
        return True
    return shot_type in {"medium_two_shot", "over_shoulder", "action_wide", "pan_across", "aerial"}


async def _handle_still_generation(job_id: str, job: Any) -> dict[str, Any]:
    await _free_ollama_for_generation()

    from video_forge.continuity.manager import ContinuityManager
    from video_forge.generation.image.wangp_image import WanGPImageGenerator

    ctx = _ctx(job_id)
    settings = get_settings()
    generator = WanGPImageGenerator()

    try:
        continuity = ContinuityManager()
    except Exception as exc:
        logger.warning("ContinuityManager init failed (%s) — proceeding without continuity", exc)
        continuity = None

    vision_verifier = None
    try:
        from video_forge.qc.vision_verifier import VisionVerifier
        vision_verifier = VisionVerifier()
        if not await vision_verifier.is_available():
            vision_verifier = None
            logger.info("No vision model available — image review disabled for still generation")
    except Exception:
        pass
    if vision_verifier is None:
        _record_degraded(ctx, "image_review_unavailable")

    generated = 0
    prev_last_frame: str = ""
    artifacts: list[dict[str, Any]] = []
    prompts_used: list[dict[str, Any]] = []
    max_retries = 4
    target_shots = _target_shots_for_scope(ctx)

    from video_forge.planning.prompt_compiler import PromptCompiler
    compiler = PromptCompiler(ctx.video_style)
    location_artifacts, location_prompts = await _generate_location_pack(
        ctx, generator, compiler, vision_verifier, target_shots,
    )
    artifacts.extend(location_artifacts)
    prompts_used.extend(location_prompts)

    for idx, shot in enumerate(target_shots):
        shot_id = shot.get("shot_id", f"shot_{idx}")
        shot_type = shot.get("shot_type", "medium_two_shot")
        logger.info("Generating keyframe for shot %s [%s] (%d/%d)",
                     shot_id, shot_type, idx + 1, len(target_shots))

        ref_paths: list[str] = []
        location_ref = _select_location_reference_for_shot(ctx, shot_type)
        if location_ref and Path(location_ref).exists():
            ref_paths.append(location_ref)

        for char_ref in _character_reference_paths(ctx, shot):
            if char_ref not in ref_paths:
                ref_paths.append(char_ref)

        if prev_last_frame and Path(prev_last_frame).exists():
            if prev_last_frame not in ref_paths:
                ref_paths.append(prev_last_frame)

        if continuity:
            try:
                cont_inputs = continuity.prepare_shot_inputs(job_id, shot)
                for ref in cont_inputs.get("reference_image_paths", []):
                    if ref not in ref_paths and Path(ref).exists():
                        ref_paths.append(ref)
            except Exception as exc:
                logger.warning("Continuity prepare_shot_inputs failed for %s: %s", shot_id, exc)

        prompt = shot.get("image_prompt", "")
        neg_prompt = shot.get("image_negative_prompt", "")
        if ctx.scene_bible and not prompt:
            prompt, neg_prompt = compiler.compile_image_prompt(
                shot, ctx.scene_bible, source_role="shot_anchor",
            )
        shot["background_reference"] = location_ref
        shot["character_reference_paths"] = _character_reference_paths(ctx, shot)

        prompts_used.append({
            "shot_id": shot_id,
            "shot_number": idx + 1,
            "shot_type": shot_type,
            "prompt": prompt[:300],
            "negative": neg_prompt[:150],
        })

        request = ImageRequest(
            prompt=prompt,
            negative_prompt=neg_prompt,
            width=settings.image.default_width,
            height=settings.image.default_height,
            steps=settings.image.default_steps,
            cfg_scale=settings.image.default_cfg_scale,
            sampler=settings.image.default_sampler,
            scheduler=settings.image.default_scheduler,
            seed=shot.get("seed") if shot.get("seed") is not None else -1,
            reference_image_paths=ref_paths,
            workflow_template=settings.image.still_workflow_template,
        )

        best_path: str = ""
        best_score: float = -1.0

        for attempt in range(max_retries):
            result = await generator.generate(request)
            if result.error:
                logger.error("Image gen failed for shot %s (attempt %d/%d): %s",
                             shot_id, attempt + 1, max_retries, result.error)
                if attempt < max_retries - 1:
                    request = _escalate_image_request_on_failure(request, attempt, settings)
                continue
            if not result.output_paths:
                continue

            candidate_path = result.output_paths[0]

            if vision_verifier:
                char_desc = ""
                scene_loc = ""
                if ctx.scene_bible:
                    chars = shot.get("characters", [])
                    if chars and ctx.scene_bible.characters:
                        matched = ctx.scene_bible.character_by_name(chars[0] if isinstance(chars[0], str) else "")
                        char_desc = matched.prompt_description if matched else ""
                    scene_loc = ctx.scene_bible.location.prompt_description

                review = await vision_verifier.review_image(
                    candidate_path,
                    intended_prompt=prompt,
                    character_description=char_desc,
                    scene_location=scene_loc,
                    intended_emotion=shot.get("emotional_beat", ""),
                    intended_shot_type=shot_type,
                )

                if review.passed:
                    best_path = candidate_path
                    logger.info("Shot %s passed review (score=%.1f) on attempt %d",
                                shot_id, review.score, attempt + 1)
                    break

                if review.score > best_score:
                    best_score = review.score
                    best_path = candidate_path

                logger.warning(
                    "Shot %s review FAILED (attempt %d/%d, score=%.1f): %s",
                    shot_id, attempt + 1, max_retries, review.score,
                    "; ".join(review.rejection_reasons[:3]),
                )

                request = _adjust_image_request(request, review.rejection_reasons, review.suggestions, attempt)
            else:
                best_path = candidate_path
                break

        if best_path:
            original_path = Path(best_path)
            shot_type_slug = _slugify(shot_type, max_words=3, max_len=25)
            meaningful_name = f"shot_{idx+1:02d}_{shot_type_slug}_{ctx.scene_slug}.png"
            renamed_path = original_path.parent / meaningful_name
            try:
                shutil.move(str(original_path), str(renamed_path))
            except Exception:
                renamed_path = original_path

            ctx.image_outputs[shot_id] = str(renamed_path)
            ctx.last_frame_paths[shot_id] = str(renamed_path)
            prev_last_frame = str(renamed_path)
            generated += 1

            artifacts.append({
                "name": meaningful_name,
                "path": str(renamed_path),
                "type": "scene_keyframe",
                "role": f"Shot {idx+1} keyframe ({shot_type})",
                "shot_id": shot_id,
                "prompt": prompt[:220],
            })
            logger.info("Keyframe saved: %s", renamed_path)

            if continuity:
                try:
                    continuity.update_after_generation(job_id, shot, str(renamed_path), seed_used=-1)
                except Exception as exc:
                    logger.warning("Continuity update failed for %s: %s", shot_id, exc)

    ctx.artifacts.extend(artifacts)
    ctx.prompts_used.extend(prompts_used)

    if ctx.scene_layout:
        ctx.scene_layout.save_json("location-pack", "location_pack.json", ctx.location_pack)
        ctx.scene_layout.save_json(
            "shots",
            "shot_asset_map.json",
            {
                shot.get("shot_id", f"shot_{idx}"): {
                    "background_reference": shot.get("background_reference", ""),
                    "character_reference_paths": shot.get("character_reference_paths", []),
                    "image_path": ctx.image_outputs.get(shot.get("shot_id", ""), ""),
                }
                for idx, shot in enumerate(ctx.shots)
            },
        )

    if generated == 0:
        error_msg = (
            f"Still generation failed — 0 of {len(target_shots)} target shot(s) produced output. "
            "Check Wan2GP model availability, prompt constraints, and output logs."
        )
        logger.error(error_msg)
        return {"error": error_msg}

    return {
        "summary": (
            f"Generated {generated}/{len(target_shots)} anchor still(s) "
            f"with {len(ctx.location_pack)} required location reference(s)"
        ),
        "images_generated": generated,
        "total_shots": len(target_shots),
        "location_pack_generated": len(ctx.location_pack),
        "generation_strategy": "anchor_image_first",
        "location_strategy": "required_views_only",
        "image_outputs": dict(ctx.image_outputs),
        "location_pack": dict(ctx.location_pack),
        "artifacts": artifacts,
        "prompts_used": prompts_used,
        "output_dir": str(ctx.scene_layout.root) if ctx.scene_layout else "",
        "fallback_used": ctx.is_degraded,
        "fallback_reason": ", ".join(ctx.degraded_reasons),
    }


def _adjust_image_request(
    request: ImageRequest,
    rejection_reasons: list[str],
    suggestions: list[str],
    attempt: int,
) -> ImageRequest:
    """Return a tweaked ImageRequest based on review feedback."""
    new_prompt = request.prompt
    new_neg = request.negative_prompt
    new_steps = request.steps
    new_cfg = request.cfg_scale

    reasons_lower = " ".join(rejection_reasons).lower()

    if "quality" in reasons_lower or "blurry" in reasons_lower:
        new_steps = min(request.steps + 5, 40)
        new_cfg = min(request.cfg_scale + 0.5, 12.0)
    if "character" in reasons_lower or "identity" in reasons_lower:
        new_prompt = f"(highly detailed character), {new_prompt}"
    if "scene" in reasons_lower or "background" in reasons_lower or "location" in reasons_lower:
        new_prompt = f"(detailed background, correct environment), {new_prompt}"
    if "anatomy" in reasons_lower or "deformed" in reasons_lower or "hands" in reasons_lower:
        new_neg = f"{new_neg}, bad anatomy, extra limbs, deformed hands, fused fingers"
    if "emotion" in reasons_lower:
        new_prompt = f"(expressive face, clear emotion), {new_prompt}"

    if attempt >= 1:
        new_cfg = min(new_cfg + 1.0, 12.0)

    return ImageRequest(
        prompt=new_prompt,
        negative_prompt=new_neg,
        width=request.width,
        height=request.height,
        steps=new_steps,
        cfg_scale=new_cfg,
        sampler=request.sampler,
        scheduler=request.scheduler,
        seed=-1,
        reference_image_paths=request.reference_image_paths,
        style_reference_paths=request.style_reference_paths,
        workflow_template=request.workflow_template,
    )


def _escalate_image_request_on_failure(
    request: ImageRequest,
    attempt: int,
    settings: Any,
) -> ImageRequest:
    """[FALLBACK] Ladder after a failed still generation attempt."""
    base_w = request.width
    base_h = request.height
    if attempt == 0:
        w = max(320, int(base_w * 0.88) // 32 * 32)
        h = max(256, int(base_h * 0.88) // 32 * 32)
        logger.warning("[FALLBACK] Still retry 2: reduced resolution to %dx%d, +steps", w, h)
        return ImageRequest(
            prompt=request.prompt,
            negative_prompt=request.negative_prompt,
            width=w,
            height=h,
            steps=min(request.steps + 5, 40),
            cfg_scale=min(request.cfg_scale + 0.5, 12.0),
            sampler=request.sampler,
            scheduler=request.scheduler,
            seed=-1,
            reference_image_paths=request.reference_image_paths,
            style_reference_paths=request.style_reference_paths,
            workflow_template=request.workflow_template,
        )
    if attempt == 1:
        w = max(320, int(base_w * 0.72) // 32 * 32)
        h = max(256, int(base_h * 0.72) // 32 * 32)
        logger.warning("[FALLBACK] Still retry 3: further reduced to %dx%d", w, h)
        return ImageRequest(
            prompt=request.prompt + ", clean composition, sharp focus",
            negative_prompt=request.negative_prompt,
            width=w,
            height=h,
            steps=min(request.steps + 3, 40),
            cfg_scale=request.cfg_scale,
            sampler=request.sampler,
            scheduler=request.scheduler,
            seed=-1,
            reference_image_paths=request.reference_image_paths,
            style_reference_paths=request.style_reference_paths,
            workflow_template=request.workflow_template,
        )
    logger.warning("[FALLBACK] Still retry 4: resetting to default Wan2GP still settings")
    return ImageRequest(
        prompt=request.prompt,
        negative_prompt=request.negative_prompt,
        width=settings.image.default_width,
        height=settings.image.default_height,
        steps=settings.image.default_steps,
        cfg_scale=settings.image.default_cfg_scale,
        sampler=settings.image.default_sampler,
        scheduler=settings.image.default_scheduler,
        seed=-1,
        reference_image_paths=request.reference_image_paths,
        style_reference_paths=request.style_reference_paths,
        workflow_template="still_basic",
    )


async def _refresh_still_after_drift(
    job_id: str,
    ctx: _SharedContext,
    shot_id: str,
    prev_frame_path: str,
    current_still_path: str,
) -> str | None:
    """Re-render a keyframe to reduce continuity drift. Returns new path or None."""
    settings = get_settings()
    shot_data = next((s for s in ctx.shots if s.get("shot_id") == shot_id), {})
    prompt = shot_data.get("image_prompt", "") or shot_data.get("prompt", "")
    neg = shot_data.get("image_negative_prompt", "") or shot_data.get("negative_prompt", "")
    if ctx.scene_bible and not prompt:
        from video_forge.planning.prompt_compiler import PromptCompiler
        # compile_image_prompt produces Animagine tag-based prompts — the correct
        # format for the still image generator (not compile_shot_prompt which is LTX video).
        prompt, neg = PromptCompiler(ctx.video_style).compile_image_prompt(
            shot_data, ctx.scene_bible,
            source_role="continuity_refresh",
        )
    cont_prompt = (
        f"{prompt}, strict visual continuity with previous shot, matching lighting palette, "
        "consistent character proportions and wardrobe"
    )
    from video_forge.generation.image.wangp_image import WanGPImageGenerator

    reference_paths = [
        path
        for path in [prev_frame_path, current_still_path]
        if path and Path(path).exists()
    ]
    gen = WanGPImageGenerator()
    req = ImageRequest(
        prompt=cont_prompt,
        negative_prompt=neg,
        width=settings.image.default_width,
        height=settings.image.default_height,
        steps=settings.image.default_steps,
        cfg_scale=settings.image.default_cfg_scale,
        sampler=settings.image.default_sampler,
        scheduler=settings.image.default_scheduler,
        seed=-1,
        reference_image_paths=reference_paths,
        reference_strength=0.8,
    )
    result = await gen.generate(req)
    if result.error or not result.output_paths:
        logger.warning("[CONTINUITY] Fallback still regen failed: %s", result.error)
        return None
    return result.output_paths[0]


async def _handle_still_verification(job_id: str, job: Any) -> dict[str, Any]:
    from video_forge.qc.checker import QualityChecker

    ctx = _ctx(job_id)
    checker = QualityChecker()
    issues: list[dict[str, Any]] = []
    verification_results: list[dict[str, Any]] = []

    vision_verifier = None
    try:
        from video_forge.qc.vision_verifier import VisionVerifier
        vision_verifier = VisionVerifier()
        if not await vision_verifier.is_available():
            vision_verifier = None
    except Exception:
        pass
    if vision_verifier is None:
        _record_degraded(ctx, "image_review_unavailable")

    for shot_id, path in ctx.image_outputs.items():
        shot_issues = await checker.check_image(path)
        if shot_issues:
            issues.extend([{"shot_id": shot_id, **i.to_dict()} for i in shot_issues])

        result_entry: dict[str, Any] = {
            "shot_id": shot_id,
            "path": path,
            "basic_qc": "pass" if not shot_issues else "fail",
            "basic_issues": len(shot_issues),
        }

        if vision_verifier and not shot_issues:
            shot_data = next((s for s in ctx.shots if s.get("shot_id") == shot_id), {})
            intended_prompt = shot_data.get("image_prompt") or shot_data.get("prompt", "")

            char_desc = ""
            scene_loc = ""
            if ctx.scene_bible:
                chars = shot_data.get("characters", [])
                if chars:
                    matched = ctx.scene_bible.character_by_name(chars[0] if isinstance(chars[0], str) else "")
                    char_desc = matched.prompt_description if matched else ""
                scene_loc = ctx.scene_bible.location.prompt_description

            try:
                review = await vision_verifier.review_image(
                    path,
                    intended_prompt=intended_prompt,
                    character_description=char_desc,
                    scene_location=scene_loc,
                    intended_emotion=shot_data.get("emotional_beat", ""),
                    intended_shot_type=shot_data.get("shot_type", ""),
                )
                result_entry["vision_description"] = review.details.get("description", "")[:200]
                result_entry["adherence_score"] = review.score
                result_entry["vision_passed"] = review.passed
                if not review.passed:
                    result_entry["rejection_reasons"] = review.rejection_reasons[:5]
                    result_entry["suggestions"] = review.suggestions[:3]
                    for reason in review.rejection_reasons:
                        issues.append({
                            "shot_id": shot_id,
                            "check_type": "vision_review",
                            "path": path,
                            "message": reason,
                            "severity": "warning",
                        })
            except Exception as exc:
                logger.warning("Vision verification failed for %s: %s", shot_id, exc)

        verification_results.append(result_entry)

    passed = sum(
        1 for v in verification_results
        if v.get("basic_qc") == "pass" and v.get("vision_passed", True)
    )
    vision_failed = sum(1 for v in verification_results if v.get("vision_passed") is False)
    return {
        "summary": f"Verified {len(ctx.image_outputs)} keyframes: {passed} passed, {len(issues)} issues",
        "verified": len(ctx.image_outputs),
        "passed": passed,
        "vision_failed": vision_failed,
        "issues_found": len(issues),
        "issues": issues[:20],
        "validation": verification_results,
        "fallback_used": ctx.is_degraded,
        "fallback_reason": ", ".join(ctx.degraded_reasons),
    }


async def _handle_composite_generation(job_id: str, job: Any) -> dict[str, Any]:
    await _free_ollama_for_generation()
    from video_forge.generation.image.wangp_image import WanGPImageGenerator
    from video_forge.planning.prompt_compiler import PromptCompiler

    ctx = _ctx(job_id)
    bible = ctx.scene_bible
    if bible is None or not ctx.image_outputs:
        return {"summary": "No stills available for compositing", "composites_generated": 0}

    settings = get_settings()
    generator = WanGPImageGenerator()
    compiler = PromptCompiler(ctx.video_style)
    artifacts: list[dict[str, Any]] = []
    prompts_used: list[dict[str, Any]] = []
    target_shots = _target_shots_for_scope(ctx)
    skipped_shots: list[str] = []

    for idx, shot in enumerate(target_shots):
        shot_id = shot.get("shot_id", f"shot_{idx}")
        keyframe_path = ctx.image_outputs.get(shot_id)
        if not keyframe_path or not Path(keyframe_path).exists():
            continue
        if not _should_generate_composite_for_shot(ctx, shot):
            shot["composite_strategy"] = "keyframe_direct"
            skipped_shots.append(str(shot_id))
            continue

        background_ref = shot.get("background_reference") or _select_location_reference_for_shot(ctx, shot.get("shot_type", "medium_two_shot"))
        ref_paths: list[str] = []
        if background_ref and Path(background_ref).exists():
            ref_paths.append(background_ref)
        if Path(keyframe_path).exists() and keyframe_path not in ref_paths:
            ref_paths.append(keyframe_path)
        for char_ref in _character_reference_paths(ctx, shot):
            if char_ref not in ref_paths:
                ref_paths.append(char_ref)

        composite_prompt, neg_prompt = compiler.compile_image_prompt(
            shot, bible, source_role="composite",
        )
        request = ImageRequest(
            prompt=composite_prompt,
            negative_prompt=neg_prompt,
            width=settings.image.default_width,
            height=settings.image.default_height,
            steps=settings.image.default_steps,
            cfg_scale=settings.image.default_cfg_scale,
            sampler=settings.image.default_sampler,
            scheduler=settings.image.default_scheduler,
            seed=-1,
            reference_image_paths=ref_paths,
        )

        result = await generator.generate(request)
        if result.error or not result.output_paths:
            logger.warning("Composite generation failed for %s: %s", shot_id, result.error)
            continue

        original_path = Path(result.output_paths[0])
        meaningful_name = f"composite_shot_{idx+1:02d}_{ctx.scene_slug}.png"
        renamed_path = original_path.parent / meaningful_name
        try:
            shutil.move(str(original_path), str(renamed_path))
        except Exception:
            renamed_path = original_path

        ctx.composite_outputs[shot_id] = str(renamed_path)
        shot["composite_source_images"] = ref_paths
        shot["composite_path"] = str(renamed_path)
        artifacts.append({
            "name": meaningful_name,
            "path": str(renamed_path),
            "type": "shot_composite",
            "role": f"Shot composite for {shot_id}",
            "prompt": composite_prompt[:220],
            "shot_id": shot_id,
        })
        prompts_used.append({
            "shot_id": shot_id,
            "shot_number": idx + 1,
            "shot_type": shot.get("shot_type", "medium_two_shot"),
            "prompt": composite_prompt[:300],
            "negative": neg_prompt[:180],
        })
        logger.info("Composite saved: %s", renamed_path)

    if not artifacts:
        return {"summary": "Composite generation failed — using keyframes directly", "composites_generated": 0}

    ctx.artifacts.extend(artifacts)

    if ctx.scene_layout:
        ctx.scene_layout.save_json(
            "shots",
            "shot_asset_map.json",
            {
                shot.get("shot_id", f"shot_{idx}"): {
                    "background_reference": shot.get("background_reference", ""),
                    "character_reference_paths": shot.get("character_reference_paths", []),
                    "image_path": ctx.image_outputs.get(shot.get("shot_id", ""), ""),
                    "composite_path": ctx.composite_outputs.get(shot.get("shot_id", ""), ""),
                }
                for idx, shot in enumerate(ctx.shots)
            },
        )

    return {
        "summary": f"Generated {len(artifacts)}/{len(target_shots)} shot composite image(s)",
        "composites_generated": len(artifacts),
        "total_shots": len(target_shots),
        "composite_outputs": dict(ctx.composite_outputs),
        "artifacts": artifacts,
        "prompts_used": prompts_used,
        "output_dir": str(ctx.scene_layout.root) if ctx.scene_layout else "",
    }


async def _handle_composite_verification(job_id: str, job: Any) -> dict[str, Any]:
    from video_forge.qc.checker import QualityChecker

    ctx = _ctx(job_id)
    if not ctx.composite_outputs:
        return {"summary": "No composites to verify — proceeding with keyframes", "verified": 0}

    checker = QualityChecker()
    issues: list[dict[str, Any]] = []
    results: list[dict[str, Any]] = []

    vision_verifier = None
    try:
        from video_forge.qc.vision_verifier import VisionVerifier
        vision_verifier = VisionVerifier()
        if not await vision_verifier.is_available():
            vision_verifier = None
    except Exception:
        pass

    for comp_id, path in ctx.composite_outputs.items():
        comp_issues = await checker.check_image(path)
        if comp_issues:
            issues.extend([{"composite_id": comp_id, **i.to_dict()} for i in comp_issues])

        entry: dict[str, Any] = {
            "composite_id": comp_id,
            "path": path,
            "basic_qc": "pass" if not comp_issues else "fail",
        }

        if vision_verifier and not comp_issues:
            bible = ctx.scene_bible
            scene_loc = bible.location.prompt_description if bible else ""
            shot_data = next((s for s in ctx.shots if s.get("shot_id") == comp_id), {})
            char_desc = ", ".join(
                c.prompt_description for c in (bible.characters if bible else [])
                if c.name in (shot_data.get("characters", []) or [])
            ) if bible else ""

            try:
                review = await vision_verifier.review_image(
                    path,
                    intended_prompt=shot_data.get("image_prompt") or shot_data.get("prompt") or (f"Composite scene: {bible.title}" if bible else "scene composite"),
                    character_description=char_desc,
                    scene_location=scene_loc,
                    intended_emotion=shot_data.get("emotional_beat", bible.emotional_tone if bible else ""),
                    intended_shot_type=shot_data.get("shot_type", ""),
                )
                entry["adherence_score"] = review.score
                entry["vision_passed"] = review.passed
                if not review.passed:
                    entry["rejection_reasons"] = review.rejection_reasons[:5]
                    for reason in review.rejection_reasons:
                        issues.append({
                            "composite_id": comp_id,
                            "check_type": "vision_review",
                            "path": path,
                            "message": reason,
                            "severity": "warning",
                        })
            except Exception as exc:
                logger.warning("Vision verification failed for composite %s: %s", comp_id, exc)

        results.append(entry)

    passed = sum(
        1 for r in results
        if r.get("basic_qc") == "pass" and r.get("vision_passed", True)
    )
    return {
        "summary": f"Verified {len(ctx.composite_outputs)} composite(s): {len(issues)} issues",
        "verified": len(ctx.composite_outputs),
        "passed": passed,
        "issues_found": len(issues),
        "validation": results,
        "fallback_used": ctx.is_degraded,
        "fallback_reason": ", ".join(ctx.degraded_reasons),
    }


async def _handle_video_generation(job_id: str, job: Any) -> dict[str, Any]:
    ctx = _ctx(job_id)

    if not ctx.image_outputs and not ctx.shots:
        return {
            "error": (
                "Video generation cannot proceed — no source images available. "
                "Still generation must have failed. Check Wan2GP model availability and generation logs."
            )
        }

    await _free_ollama_for_generation()

    from video_forge.generation.video.ltx_video import LTXVideoGenerator, LTX_SCENE_PRESETS
    from video_forge.planning.prompt_compiler import PromptCompiler
    from video_forge.qc.video_analyzer import ReviewMode, VideoAnalyzer

    settings = get_settings()
    backend = _normalize_scene_backend(ctx.scene_backend or settings.video.scene_backend)
    ctx.scene_backend = backend
    generator = LTXVideoGenerator()
    shot_presets = LTX_SCENE_PRESETS
    shot_backend_label = "wangp_ltx23" if backend in {"ltx23", "wangp_ltx23"} else backend

    compiler = PromptCompiler(ctx.video_style)
    review_mode_name = str(ctx.scene_input.get("validation_mode", "balanced") or "balanced").lower()
    try:
        review_mode = ReviewMode(review_mode_name)
    except Exception:
        review_mode = ReviewMode.BALANCED
    video_analyzer = VideoAnalyzer(review_mode=review_mode)
    max_retries = 4

    full_render_queue = _build_render_queue(ctx)
    planned_shots = len(ctx.shots) or len(full_render_queue)
    if not full_render_queue:
        return {
            "error": (
                "Video generation cannot proceed — no composite or keyframe sources were available. "
                "Still/composite generation must finish successfully first."
            )
        }

    ctx.validation_shot_id = ctx.validation_shot_id or _select_validation_shot_id(
        ctx,
        require_render_source=True,
    )
    validation_item = next(
        (item for item in full_render_queue if item["shot_id"] == ctx.validation_shot_id),
        None,
    )
    if validation_item is None and full_render_queue:
        ctx.validation_shot_id = _select_validation_shot_id(ctx, require_render_source=True)
        validation_item = next(
            (item for item in full_render_queue if item["shot_id"] == ctx.validation_shot_id),
            None,
        )
    if validation_item is None and full_render_queue:
        validation_item = full_render_queue[0]
        ctx.validation_shot_id = validation_item["shot_id"]

    if ctx.render_scope == "validation_segment":
        shot_items = [validation_item] if validation_item is not None else []
    else:
        shot_items = full_render_queue

    ctx.video_outputs = {}
    ctx.audio_timeline = []
    ctx.rendered_shot_ids = []
    generated = 0
    cumulative_time = 0.0
    prev_shot_summary = ""
    artifacts: list[dict[str, Any]] = []
    prompts_used: list[dict[str, Any]] = []
    validation_entries: list[dict[str, Any]] = []

    for idx, item in enumerate(shot_items):
        shot_id = item["shot_id"]
        source_image_path = item["source_image_path"]
        source_mode = item["source_mode"]
        shot_data = next((s for s in ctx.shots if s.get("shot_id") == shot_id), {})
        shot_type = shot_data.get("shot_type", "medium_two_shot")
        default_preset = shot_presets.get("medium_two_shot", next(iter(shot_presets.values())))
        preset = shot_presets.get(shot_type, default_preset)

        logger.info("Generating video for shot %s [%s] via %s (%d/%d)",
                     shot_id, shot_type, backend, idx + 1, len(shot_items))

        prompt = shot_data.get("prompt", "")
        neg_prompt = shot_data.get("negative_prompt", "")
        if ctx.scene_bible and not prompt:
            prompt, neg_prompt = compiler.compile_shot_prompt(
                shot_data, ctx.scene_bible,
                prev_shot_summary=prev_shot_summary,
                backend=backend,
                concept=str(ctx.concept or ""),
            )

        prompts_used.append({
            "shot_id": shot_id,
            "shot_number": idx + 1,
            "shot_type": shot_type,
            "prompt": prompt[:300],
            "negative": neg_prompt[:150],
        })

        metadata: dict[str, Any] = {
            "quality_preset": ctx.quality_preset,
            "render_scope": ctx.render_scope,
            "scene_length": ctx.scene_length,
            "source_mode": source_mode,
            "validation_shot_id": ctx.validation_shot_id,
        }

        request = VideoRequest(
            input_image_path=source_image_path,
            prompt=prompt,
            negative_prompt=neg_prompt,
            shot_type=shot_type,
            acting_intensity=shot_data.get("acting_intensity", 0.5),
            backend=shot_backend_label,
            metadata={**metadata, "backend": shot_backend_label},
        )

        # Cap expected_duration at what the active profile can actually generate.
        # The planner may assign 6-10s per shot, but VRAM constraints clamp
        # num_frames to the profile max.  Passing a much higher expected_duration
        # would cause the duration-mismatch check to fail on every attempt.
        profile_max_frames = settings.video.ltx.get_active_profile().max_frames if backend in {"ltx23", "wangp_ltx23"} else preset.get("num_frames", 65)
        fps = int(preset.get("fps", 24))
        max_achievable = profile_max_frames / fps
        planned = shot_data.get("duration_seconds") or max_achievable
        expected_duration = min(planned, max_achievable)
        best_result = None
        best_score: float = -1.0

        for attempt in range(max_retries):
            logger.info(
                "[VIDEOGEN] Shot %d/%d (attempt %d/%d): type=%s, source_mode=%s, image=%s, quality=%s, prompt=%s...",
                idx + 1, len(shot_items), attempt + 1, max_retries,
                shot_type, source_mode, source_image_path, ctx.quality_preset, prompt[:120],
            )
            result = await generator.generate(request)
            if result.error:
                logger.error("Video gen failed for shot %s (attempt %d/%d): %s",
                             shot_id, attempt + 1, max_retries, result.error)
                validation_entries.append({
                    "shot_id": shot_id,
                    "attempt": attempt + 1,
                    "path": "",
                    "basic_qc": "fail",
                    "video_analysis_passed": False,
                    "video_analysis_score": 0.0,
                    "rejection_reasons": [result.error],
                    "suggestions": ["Retry with safer preset or shorter clip budget."],
                    "source_mode": source_mode,
                })
                if attempt < max_retries - 1:
                    request, metadata = _escalate_video_request_on_failure(
                        request, metadata, attempt, preset,
                    )
                continue
            if not result.output_path:
                continue

            analysis = await video_analyzer.analyze(result.output_path, expected_duration=expected_duration)
            validation_entries.append({
                "shot_id": shot_id,
                "attempt": attempt + 1,
                "path": result.output_path,
                "basic_qc": "pass" if analysis.passed else "fail",
                "video_analysis_passed": analysis.passed,
                "video_analysis_score": analysis.score,
                "rejection_reasons": analysis.rejection_reasons,
                "suggestions": analysis.suggestions,
                "source_mode": source_mode,
            })

            if analysis.passed:
                best_result = result
                logger.info("Shot %s video PASSED review (score=%.1f) on attempt %d",
                            shot_id, analysis.score, attempt + 1)
                break

            if analysis.score > best_score:
                best_score = analysis.score
                best_result = result

            logger.warning(
                "Shot %s video review FAILED (attempt %d/%d, score=%.1f): %s",
                shot_id, attempt + 1, max_retries, analysis.score,
                "; ".join(analysis.rejection_reasons[:3]),
            )

            request, metadata = _adjust_video_request(
                request, metadata, analysis, attempt, preset,
            )

        if best_result and best_result.output_path:
            original_path = Path(best_result.output_path)
            shot_type_slug = _slugify(shot_type, max_words=3, max_len=25)
            ts = _timestamp_tag()
            meaningful_name = f"video_{idx+1:02d}_{shot_type_slug}_{ctx.scene_slug}_{ts}.mp4"
            renamed_path = original_path.parent / meaningful_name
            try:
                shutil.move(str(original_path), str(renamed_path))
            except Exception:
                renamed_path = original_path

            ctx.video_outputs[shot_id] = str(renamed_path)
            ctx.rendered_shot_ids.append(shot_id)
            generated += 1

            shot_duration = best_result.duration_seconds or expected_duration

            dialogue_line = shot_data.get("dialogue_line", "")
            speaker = shot_data.get("speaker", "")
            native_audio = ""
            if best_result and hasattr(best_result, "backend_info") and best_result.backend_info:
                native_audio = best_result.backend_info.get("audio_path", "")
            if backend == "ltx23" and not native_audio:
                _record_degraded(ctx, "native_audio_unavailable")
            ctx.audio_timeline.append({
                "shot_id": shot_id,
                "start_time": cumulative_time,
                "end_time": cumulative_time + shot_duration,
                "duration": shot_duration,
                "audio_line": shot_data.get("audio_line", ""),
                "dialogue_line": dialogue_line,
                "speaker": speaker,
                "native_audio_path": native_audio,
                "source_image_path": source_image_path,
            })
            cumulative_time += shot_duration

            prev_shot_summary = f"{shot_type} of {shot_data.get('characters', ['character'])} in {shot_data.get('emotional_beat', 'scene')}"

            artifacts.append({
                "name": meaningful_name,
                "path": str(renamed_path),
                "type": "video_segment",
                "role": f"Shot {idx+1} video ({shot_type})",
                "shot_id": shot_id,
                "duration": round(shot_duration, 1),
                "source_image_path": source_image_path,
                "source_mode": source_mode,
                "render_scope": ctx.render_scope,
                "config_final": dict((best_result.backend_info or {}).get("config_final", {}) or {}),
                "actual_output": dict((best_result.backend_info or {}).get("actual_output", {}) or {}),
                "model_type": str((best_result.backend_info or {}).get("model_type", "") or ""),
                "model_label": str((best_result.backend_info or {}).get("model_label", "") or ""),
                "engine": str((best_result.backend_info or {}).get("engine", "") or ""),
                "audio_path": str((best_result.backend_info or {}).get("audio_path", "") or ""),
                "output_normalization": dict((best_result.backend_info or {}).get("output_normalization", {}) or {}),
            })
            logger.info("Video saved: %s (%.1fs)", renamed_path, shot_duration)

            if best_result.last_frame_path and Path(best_result.last_frame_path).exists():
                ctx.last_frame_paths[shot_id] = best_result.last_frame_path

    if generated == 0 and len(shot_items) > 0:
        raise RuntimeError(
            f"Video generation failed for all {len(shot_items)} planned render shot(s). "
            "Check Wan2GP model downloads, frame constraints, and output logs."
        )

    ctx.artifacts.extend(artifacts)
    ctx.prompts_used.extend(prompts_used)
    if ctx.scene_layout:
        ctx.scene_layout.save_json(
            "shots",
            "video_outputs.json",
            {
                "video_outputs": ctx.video_outputs,
                "audio_timeline": ctx.audio_timeline,
                "last_frame_paths": ctx.last_frame_paths,
            },
        )
    validation_shot = next((shot for shot in ctx.shots if shot.get("shot_id") == ctx.validation_shot_id), {})
    validation_backend_info = {}
    validation_actual_output: dict[str, Any] = {}
    validation_model_type = ""
    validation_model_label = ""
    validation_engine = ""
    validation_output_normalization: dict[str, Any] = {}
    validation_audio_mode = ""
    if ctx.validation_shot_id and ctx.validation_shot_id in ctx.video_outputs:
        artifact = next((entry for entry in artifacts if entry.get("shot_id") == ctx.validation_shot_id), None)
        if artifact:
            validation_backend_info = dict(artifact.get("config_final", {}) or {})
            validation_actual_output = dict(artifact.get("actual_output", {}) or {})
            validation_model_type = str(artifact.get("model_type", "") or "")
            validation_model_label = str(artifact.get("model_label", "") or "")
            validation_engine = str(artifact.get("engine", "") or "")
            validation_output_normalization = dict(artifact.get("output_normalization", {}) or {})
            validation_audio_mode = "native_audio" if str(artifact.get("audio_path", "") or "").strip() else "separate_audio"

    rendered_shot_count = len(ctx.rendered_shot_ids)
    summary = (
        f"Generated single-anchor validation clip for shot {ctx.validation_shot_id or 'unknown'} "
        f"({rendered_shot_count} of {planned_shots} planned shots rendered, {round(cumulative_time, 1)}s total)"
        if ctx.render_scope == "validation_segment"
        else f"Generated {generated}/{len(shot_items)} video segments ({round(cumulative_time, 1)}s total)"
    )
    return {
        "summary": summary,
        "generation_strategy": "single_anchor_clip",
        "videos_generated": generated,
        "total_shots": len(shot_items),
        "planned_shots": planned_shots,
        "rendered_shots": rendered_shot_count,
        "total_duration": round(cumulative_time, 1),
        "backend": backend,
        "render_scope": ctx.render_scope,
        "scene_length": ctx.scene_length,
        "validation_shot_id": ctx.validation_shot_id,
        "validation_shot_type": validation_shot.get("shot_type", ""),
        "validation_source_mode": next((entry["source_mode"] for entry in shot_items if entry["shot_id"] == ctx.validation_shot_id), ""),
        "validation_source_image": next((entry["source_image_path"] for entry in shot_items if entry["shot_id"] == ctx.validation_shot_id), ""),
        "validation_config_final": validation_backend_info,
        "validation_actual_output": validation_actual_output,
        "validation_model_type": validation_model_type,
        "validation_model_label": validation_model_label,
        "validation_engine": validation_engine,
        "validation_output_normalization": validation_output_normalization,
        "validation_audio_mode": validation_audio_mode,
        "video_outputs": dict(ctx.video_outputs),
        "audio_timeline": list(ctx.audio_timeline),
        "last_frame_paths": dict(ctx.last_frame_paths),
        "artifacts": artifacts,
        "prompts_used": prompts_used,
        "validation": validation_entries,
        "output_dir": str(ctx.scene_layout.root) if ctx.scene_layout else "",
        "fallback_used": ctx.is_degraded,
        "fallback_reason": ", ".join(ctx.degraded_reasons),
    }


def _make_retry_video_request(
    request: VideoRequest,
    *,
    prompt: str,
    negative_prompt: str,
    metadata: dict[str, Any],
    num_frames: int | None = None,
    shot_type: str | None = None,
    width: int | None = None,
    height: int | None = None,
) -> VideoRequest:
    payload: dict[str, Any] = {
        "input_image_path": request.input_image_path,
        "prompt": prompt,
        "negative_prompt": negative_prompt,
        "shot_type": shot_type or request.shot_type,
        "acting_intensity": request.acting_intensity,
        "metadata": metadata,
        "seed": -1,
    }
    if num_frames is not None:
        payload["num_frames"] = num_frames
    if width is not None:
        payload["width"] = width
    if height is not None:
        payload["height"] = height
    return VideoRequest(**payload)


def _shorter_validation_frame_count(current_frames: int) -> int:
    if current_frames > 97:
        return 97
    if current_frames > 73:
        return 73
    if current_frames > 65:
        return 65
    if current_frames > 49:
        return 49
    return max(33, current_frames)


def _safer_retry_shot_type(shot_type: str) -> str:
    risky = {
        "establishing",
        "action_wide",
        "tracking_run",
        "pan_across",
        "aerial",
        "power_up",
        "speed_line",
    }
    return "medium_two_shot" if shot_type in risky else shot_type


def _adjust_video_request(
    request: VideoRequest,
    metadata: dict[str, Any],
    analysis: Any,
    attempt: int,
    preset: dict[str, Any],
) -> tuple[VideoRequest, dict[str, Any]]:
    """Return tweaked VideoRequest + metadata based on video analysis feedback."""
    new_prompt = request.prompt
    new_neg = request.negative_prompt
    new_metadata = dict(metadata)
    requested_num_frames: int | None = None
    new_shot_type = request.shot_type

    reasons_lower = " ".join(analysis.rejection_reasons).lower()
    current_steps = int(new_metadata.get("steps") or preset.get("steps", 8))
    current_frames = int(
        new_metadata.get("num_frames")
        or request.num_frames
        or preset.get("num_frames", 65)
    )

    # Retry 1: strengthen conditioning and explicitly ask for crisp clarity.
    new_prompt = (
        "(crisp frame, clean details, stable character identity, stable costume continuity, "
        "stable props, stable background perspective, controlled camera movement), " + new_prompt
    )
    new_neg = (
        f"{new_neg}, mushy frames, muddy details, soft focus haze, blur smear, "
        "identity drift, costume drift, prop drift"
    )

    if "grey" in reasons_lower or "collapse" in reasons_lower or "degeneration" in reasons_lower:
        new_metadata["steps"] = min(current_steps + 2, 14)
        new_prompt = (
            "(vivid colors, clean detail, "
            "sharp visual detail), " + new_prompt
        )
        new_neg = f"{new_neg}, grey, monochrome, color loss, static image, frozen, photorealistic"

    if "no motion" in reasons_lower or "static" in reasons_lower or "slideshow" in reasons_lower:
        new_prompt = (
            "(dynamic motion, expressive acting), " + new_prompt
        )
        new_neg = f"{new_neg}, still image, frozen, no movement, static pose"

    if "coherence" in reasons_lower or "noise" in reasons_lower or "random" in reasons_lower:
        new_metadata["steps"] = min(current_steps + 2, 16)

    if "identity" in reasons_lower or "character" in reasons_lower:
        new_prompt = (
            "(consistent character identity, same character design throughout), " + new_prompt
        )

    if "blur" in reasons_lower or "style" in reasons_lower or "realistic" in reasons_lower:
        new_prompt = (
            "(clean sharp details, cinematic style), " + new_prompt
        )
        new_neg = f"{new_neg}, photorealistic, gaussian blur, 3D render, live action, blurry, soft focus, haze"

    # Retry 2: raise steps modestly if we still fail.
    if attempt >= 1:
        new_metadata["steps"] = min(current_steps + 2, 16)

    # Retry 3: keep the validation clip short and switch to a safer framing if needed.
    if attempt >= 2:
        requested_num_frames = _shorter_validation_frame_count(current_frames)
        new_metadata["num_frames"] = requested_num_frames
        new_metadata["quality_preset"] = "scene_safe_test"
        new_shot_type = _safer_retry_shot_type(request.shot_type)

    new_request = _make_retry_video_request(
        request,
        prompt=new_prompt,
        negative_prompt=new_neg,
        metadata=new_metadata,
        num_frames=requested_num_frames,
        shot_type=new_shot_type,
    )
    return new_request, new_metadata


def _escalate_video_request_on_failure(
    request: VideoRequest,
    metadata: dict[str, Any],
    attempt: int,
    preset: dict[str, Any],
) -> tuple[VideoRequest, dict[str, Any]]:
    """[FALLBACK] Ladder after a failed video generation attempt."""
    meta = dict(metadata)
    if attempt == 0:
        logger.warning("[FALLBACK] Video retry 2: strengthen prompt conditioning")
        meta["fallback_escalation"] = True
        new_req = _make_retry_video_request(
            request,
            prompt=(
                "(crisp frame, clean details, stable character identity, stable location continuity), "
                + request.prompt
            ),
            negative_prompt=(
                f"{request.negative_prompt}, blur smear, mushy frames, muddy details, identity drift"
            ),
            metadata=meta,
        )
        return new_req, meta
    if attempt == 1:
        logger.warning("[FALLBACK] Video retry 3: bump steps in metadata")
        cur = int(meta.get("steps") or preset.get("steps", 8))
        meta["steps"] = min(cur + 2, 16)
        meta["fallback_escalation"] = True
        new_req = _make_retry_video_request(
            request,
            prompt=request.prompt,
            negative_prompt=request.negative_prompt,
            metadata=meta,
        )
        return new_req, meta
    logger.warning("[FALLBACK] Video retry 4: shorten clip and switch to safe validation framing")
    cur_frames = int(meta.get("num_frames") or request.num_frames or preset.get("num_frames", 65))
    target_frames = _shorter_validation_frame_count(cur_frames)
    meta["quality_preset"] = "scene_safe_test"
    meta["num_frames"] = target_frames
    meta["fallback_escalation"] = True
    new_req = _make_retry_video_request(
        request,
        prompt=request.prompt + ", smooth motion, stable camera, consistent framing, sharp detail",
        negative_prompt=request.negative_prompt + ", blur smear, haze, muddy details",
        metadata=meta,
        num_frames=target_frames,
        shot_type=_safer_retry_shot_type(request.shot_type),
    )
    return new_req, meta


async def _handle_video_verification(job_id: str, job: Any) -> dict[str, Any]:
    from video_forge.qc.checker import QualityChecker
    from video_forge.qc.video_analyzer import ReviewMode, VideoAnalyzer

    ctx = _ctx(job_id)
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

    for shot_id, path in ctx.video_outputs.items():
        vid_issues = await checker.check_video(path)
        if vid_issues:
            issues.extend([{"shot_id": shot_id, **i.to_dict()} for i in vid_issues])

        shot_data = next((s for s in ctx.shots if s.get("shot_id") == shot_id), {})
        expected_dur = shot_data.get("duration_seconds")

        analysis = await analyzer.analyze(path, expected_duration=expected_dur)

        entry: dict[str, Any] = {
            "shot_id": shot_id,
            "path": path,
            "basic_qc": "pass" if not vid_issues else "fail",
            "basic_issues": len(vid_issues),
            "video_analysis_passed": analysis.passed,
            "video_analysis_score": analysis.score,
            "checks": analysis.checks,
        }

        if not analysis.passed:
            for reason in analysis.rejection_reasons:
                issues.append({
                    "shot_id": shot_id,
                    "check_type": "video_analysis",
                    "path": path,
                    "message": reason,
                    "severity": "error",
                })
            entry["rejection_reasons"] = analysis.rejection_reasons
            entry["suggestions"] = analysis.suggestions

        results.append(entry)

    passed = sum(
        1 for r in results
        if r.get("basic_qc") == "pass" and r.get("video_analysis_passed", True)
    )
    failed = len(results) - passed
    return {
        "summary": f"Verified {len(ctx.video_outputs)} videos: {passed} passed, {failed} failed, {len(issues)} issues",
        "verified": len(ctx.video_outputs),
        "passed": passed,
        "failed": failed,
        "planned_shots": len(ctx.shots),
        "rendered_shots": len(ctx.video_outputs),
        "render_scope": ctx.render_scope,
        "validation_shot_id": ctx.validation_shot_id,
        "issues_found": len(issues),
        "issues": issues[:20],
        "validation": results,
        "fallback_used": ctx.is_degraded,
        "fallback_reason": ", ".join(ctx.degraded_reasons),
    }


async def _extract_last_frame_ffmpeg(video_path: str, output_path: str) -> bool:
    """Extract the last frame from a video file using FFmpeg."""
    import asyncio as _aio

    try:
        proc = await _aio.create_subprocess_exec(
            "ffmpeg", "-y", "-sseof", "-0.1", "-i", video_path,
            "-frames:v", "1", "-q:v", "2", output_path,
            stdout=_aio.subprocess.DEVNULL,
            stderr=_aio.subprocess.PIPE,
        )
        _, stderr = await proc.communicate()
        if Path(output_path).exists() and Path(output_path).stat().st_size > 0:
            return True
        logger.warning("FFmpeg frame extraction produced no file: %s", stderr.decode(errors="replace")[:200])
        return False
    except FileNotFoundError:
        logger.error("FFmpeg not found. Install FFmpeg to enable frame extraction.")
        return False
    except Exception as exc:
        logger.error("Frame extraction failed for %s: %s", video_path, exc)
        return False


async def _handle_frame_extraction(job_id: str, job: Any) -> dict[str, Any]:
    ctx = _ctx(job_id)
    extracted = 0
    for shot_id, video_path in ctx.video_outputs.items():
        if shot_id in ctx.last_frame_paths and Path(ctx.last_frame_paths[shot_id]).exists():
            extracted += 1
            logger.info("Last frame already exists for shot %s: %s", shot_id, ctx.last_frame_paths[shot_id])
            continue

        frame_dir = Path(video_path).parent
        frame_path = str(frame_dir / f"{Path(video_path).stem}_last_frame.png")
        logger.info("Extracting last frame from shot %s: %s", shot_id, video_path)
        success = await _extract_last_frame_ffmpeg(video_path, frame_path)
        if success:
            ctx.last_frame_paths[shot_id] = frame_path
            extracted += 1
            logger.info("Last frame saved: %s", frame_path)
        else:
            logger.warning("Frame extraction failed for shot %s", shot_id)

    if ctx.scene_layout:
        ctx.scene_layout.save_json("shots", "last_frame_paths.json", ctx.last_frame_paths)

    return {
        "frames_extracted": extracted,
        "total_videos": len(ctx.video_outputs),
        "last_frame_paths": dict(ctx.last_frame_paths),
    }


async def _handle_continuity_update(job_id: str, job: Any) -> dict[str, Any]:
    from video_forge.continuity.drift import DriftDetector

    ctx = _ctx(job_id)
    detector = DriftDetector()

    video_list = list(ctx.video_outputs.items())
    drift_warnings: list[dict[str, Any]] = []
    refreshed = 0
    for i in range(1, len(video_list)):
        prev_shot = video_list[i - 1][0]
        curr_shot = video_list[i][0]
        prev_video = Path(ctx.video_outputs[prev_shot])
        prev_frame = str(prev_video.parent / f"{prev_video.stem}_last_frame.png")
        curr_img = ctx.image_outputs.get(curr_shot, "")

        if prev_frame and curr_img and Path(prev_frame).exists() and Path(curr_img).exists():
            scores = detector.detect_drift(curr_img, prev_frame)
            if detector.needs_refresh(scores):
                drift_warnings.append({"shot": curr_shot, "scores": scores})
                new_path = await _refresh_still_after_drift(
                    job_id, ctx, curr_shot, prev_frame, curr_img,
                )
                if new_path and Path(new_path).exists():
                    ctx.image_outputs[curr_shot] = new_path
                    refreshed += 1
                    logger.info(
                        "[CONTINUITY] Replaced keyframe for %s after drift (new=%s)",
                        curr_shot, new_path,
                    )

    return {
        "checked_pairs": max(len(video_list) - 1, 0),
        "drift_warnings": len(drift_warnings),
        "keyframes_refreshed": refreshed,
        "drift_detail": drift_warnings,
        "image_outputs": dict(ctx.image_outputs),
    }


async def _generate_audio_line_with_retry(
    tts: Any,
    tts_preset: str,
    text: str,
    expected_duration: float,
    max_retries: int = 2,
    *,
    audio_metadata: dict[str, Any] | None = None,
) -> Any:
    """Generate a single TTS audio line with timing sanity checks and retry on failure.

    Retry criteria:
    - Actual duration < 50 % of expected → tail likely cut, retry at slower rate
    - Actual duration > 300 % of expected → pathological output, retry
    - Any generation error → retry
    """
    meta = dict(audio_metadata or {})
    last_result = None
    for attempt in range(max_retries + 1):
        speed = 1.0 - (attempt * 0.1)
        request = AudioRequest(
            text=text,
            voice_preset=tts_preset,
            speed=max(speed, 0.7),
            metadata=meta,
        )
        result = await tts.generate(request)
        last_result = result

        if result.error:
            logger.warning(
                "TTS attempt %d/%d failed for preset '%s': %s",
                attempt + 1, max_retries + 1, tts_preset, result.error,
            )
            continue

        actual = result.duration_seconds
        if actual <= 0:
            continue
        if actual < expected_duration * 0.5:
            logger.warning(
                "TTS tail cut (attempt %d): expected=%.1fs actual=%.1fs — retrying slower",
                attempt + 1, expected_duration, actual,
            )
            continue
        if actual > expected_duration * 3.0:
            logger.warning(
                "TTS duration anomaly (attempt %d): expected=%.1fs actual=%.1fs — retrying",
                attempt + 1, expected_duration, actual,
            )
            continue

        return result

    return last_result


async def _handle_audio_generation(job_id: str, job: Any) -> dict[str, Any]:
    from video_forge.assets.voice_manager import VoiceManager
    from video_forge.generation.audio.dialogue_compiler import DialogueCompiler
    from video_forge.generation.audio.tts import TTSAudioGenerator

    ctx = _ctx(job_id)
    generated = 0
    native_audio_used = 0

    if (
        ctx.scene_timeline is not None
        and hasattr(ctx.scene_timeline, "segments")
        and ctx.audio_timeline
    ):
        segs = getattr(ctx.scene_timeline, "segments", None) or []
        if segs and len(segs) == len(ctx.audio_timeline):
            cumulative = 0.0
            for i, entry in enumerate(ctx.audio_timeline):
                seg = segs[i]
                dur = float(seg.duration)
                entry["start_time"] = cumulative
                entry["end_time"] = cumulative + dur
                entry["duration"] = dur
                cumulative += dur

    tts = TTSAudioGenerator()
    tts_meta: dict[str, Any] = {}
    if ctx.scene_layout:
        ctx.scene_layout.audio_dir.mkdir(parents=True, exist_ok=True)
        tts_meta["tts_output_dir"] = str(ctx.scene_layout.audio_dir)

    # --- Compile dialogue lines through DialogueCompiler for voice routing ---
    compiled_voice_map: dict[str, str] = {}  # speaker_lower -> tts_preset
    if ctx.scene_bible and ctx.scene_bible.dialogue_plan:
        slot_map = ctx.speaker_slots or SpeakerSlotMap()
        compiler = DialogueCompiler()
        async with get_db_session() as session:
            voice_manager = VoiceManager()
            compile_result = await compiler.compile(
                dialogue_lines=ctx.scene_bible.dialogue_plan,
                speaker_slot_map=slot_map,
                character_cards=ctx.character_registry,
                voice_manager=voice_manager,
                session=session,
            )
        ctx.speaker_slots = compile_result.speaker_slot_map
        for cl in compile_result.lines:
            compiled_voice_map[cl.speaker.lower()] = cl.tts_preset
        if compile_result.warnings:
            for w in compile_result.warnings:
                logger.debug("DialogueCompiler: %s", w)

        if ctx.scene_layout:
            ctx.scene_layout.save_json(
                "json-flow",
                "speaker_slots.json",
                ctx.speaker_slots.model_dump(),
            )

    def _preset_for_speaker(speaker: str) -> str:
        return compiled_voice_map.get(speaker.strip().lower(), "default")

    for entry in ctx.audio_timeline:
        shot_id = entry["shot_id"]

        native_path = entry.get("native_audio_path", "")
        if native_path and Path(native_path).exists() and Path(native_path).stat().st_size > 1000:
            ctx.audio_outputs[shot_id] = native_path
            entry["audio_path"] = native_path
            generated += 1
            native_audio_used += 1
            continue

        dialogue = entry.get("dialogue_line") or entry.get("audio_line", "")
        if not dialogue:
            continue

        speaker = entry.get("speaker", "")
        preset = _preset_for_speaker(speaker)
        expected_dur = len(dialogue.split()) / 2.5

        result = await _generate_audio_line_with_retry(
            tts, preset, dialogue, expected_dur, max_retries=2, audio_metadata=tts_meta,
        )
        if result and result.output_path and not result.error:
            ctx.audio_outputs[shot_id] = result.output_path
            entry["audio_path"] = result.output_path
            generated += 1

    if not ctx.audio_timeline:
        for shot in ctx.shots:
            dialogue = shot.get("audio_line") or shot.get("dialogue_line", "")
            if not dialogue:
                continue
            speaker = shot.get("speaker", "")
            preset = _preset_for_speaker(speaker)
            expected_dur = len(dialogue.split()) / 2.5
            result = await _generate_audio_line_with_retry(
                tts, preset, dialogue, expected_dur, max_retries=2, audio_metadata=tts_meta,
            )
            if result and result.output_path and not result.error:
                ctx.audio_outputs[shot.get("shot_id", f"shot_{generated}")] = result.output_path
                generated += 1

    if generated > native_audio_used:
        _record_degraded(ctx, "separate_audio_fallback_used")

    logger.info(
        "Audio generation: %d total, %d native LTX, %d TTS",
        generated, native_audio_used, generated - native_audio_used,
    )

    if ctx.scene_layout:
        ctx.scene_layout.save_json(
            "audio",
            "audio_timeline.json",
            {
                "audio_outputs": ctx.audio_outputs,
                "audio_timeline": ctx.audio_timeline,
            },
        )

    return {
        "audio_clips_generated": generated,
        "native_audio_used": native_audio_used,
        "tts_fallback_used": max(generated - native_audio_used, 0),
        "audio_outputs": dict(ctx.audio_outputs),
        "audio_timeline": list(ctx.audio_timeline),
        "output_dir": str(ctx.scene_layout.root) if ctx.scene_layout else "",
        "fallback_used": ctx.is_degraded,
        "fallback_reason": ", ".join(ctx.degraded_reasons),
    }


async def _handle_subtitle_generation(job_id: str, job: Any) -> dict[str, Any]:
    from video_forge.core.schemas.project import ShotPlan
    from video_forge.generation.audio.subtitle import SubtitleGenerator

    ctx = _ctx(job_id)
    settings = get_settings()
    generator = SubtitleGenerator()

    track = None

    if ctx.scene_bible and ctx.audio_timeline:
        track = generator.generate_from_scene_timeline(
            ctx.audio_timeline, ctx.scene_bible
        )
    elif ctx.audio_timeline:
        track = generator.generate_from_timeline(ctx.audio_timeline)
    else:
        shot_plans = []
        for shot_data in ctx.shots:
            try:
                shot_plans.append(ShotPlan(**shot_data))
            except Exception as exc:
                logger.warning("Skipping invalid shot data during subtitle generation: %s", exc)
        track = generator.generate_from_shots(shot_plans) if shot_plans else None

    if track and track.entries:
        if ctx.scene_layout:
            sub_path = ctx.scene_layout.artifact_path("subtitles", f"{ctx.scene_slug or job_id}_scene.srt")
        else:
            output_dir = Path(settings.storage.output_dir) / "subtitles"
            output_dir.mkdir(parents=True, exist_ok=True)
            sub_path = output_dir / f"{job_id}.srt"
        sub_path.write_text(track.to_srt(), encoding="utf-8")
        ctx.subtitle_path = str(sub_path)
        if ctx.scene_layout:
            ctx.scene_layout.save_json(
                "subtitles",
                "subtitle_track.json",
                {
                    "path": str(sub_path),
                    "entries": [entry.model_dump() for entry in track.entries],
                },
            )
        return {"subtitles_generated": len(track.entries), "path": str(sub_path)}

    return {"subtitles_generated": 0}


async def _handle_muxing(job_id: str, job: Any) -> dict[str, Any]:
    from video_forge.generation.audio.muxer import FFmpegMuxer

    ctx = _ctx(job_id)
    settings = get_settings()
    muxer = FFmpegMuxer()

    ordered_shot_ids = [s.get("shot_id") for s in ctx.shots if s.get("shot_id") in ctx.video_outputs]
    video_paths = [ctx.video_outputs[sid] for sid in ordered_shot_ids if sid in ctx.video_outputs]

    if not video_paths:
        return {"muxed": False, "reason": "no videos"}

    if ctx.scene_layout:
        output_dir = ctx.scene_layout.final_dir
        output_dir.mkdir(parents=True, exist_ok=True)
    else:
        output_dir = Path(settings.storage.output_dir) / "final"
        output_dir.mkdir(parents=True, exist_ok=True)

    logger.info(
        "Assembling %d shot videos into final video scene | paths=%s",
        len(video_paths), [p[:80] for p in video_paths],
    )

    base_video: str = ""
    if len(video_paths) > 1:
        concat_path = output_dir / f"{job_id}_concat.mp4"
        concat_result = await muxer.concatenate_videos(video_paths, str(concat_path))
        logger.info(
            "Concat result: error=%r, output_path=%r",
            concat_result.error, concat_result.output_path,
        )
        if concat_result.error is not None or not concat_result.output_path:
            logger.warning("Concat failed (error=%r); using first video only", concat_result.error)
            base_video = video_paths[0]
        else:
            base_video = concat_result.output_path
    else:
        base_video = video_paths[0]

    if base_video.endswith(".mp4"):
        pass
    else:
        base_video = await muxer.ensure_mp4(base_video)

    if not base_video or not Path(base_video).name:
        logger.warning("base_video is empty — falling back to first video path")
        base_video = video_paths[0]

    audio_for_mux = None
    if ctx.audio_timeline and ctx.audio_outputs:
        timeline_audio = await muxer.build_audio_timeline(
            ctx.audio_timeline, str(output_dir / f"{job_id}_audio.aac")
        )
        if timeline_audio:
            audio_for_mux = timeline_audio
    if not audio_for_mux:
        audio_for_mux = next(iter(ctx.audio_outputs.values()), None)

    from video_forge.core.schemas.audio import MuxRequest
    mux_req = MuxRequest(
        video_path=base_video,
        audio_path=audio_for_mux,
        subtitle_path=ctx.subtitle_path or None,
        output_path=str(output_dir / f"{job_id}_final.mp4"),
        output_format="mp4",
    )
    result = await muxer.mux(mux_req)
    if result.error is not None or not result.output_path or not Path(result.output_path).exists():
        logger.warning(
            "Final mux failed (error=%r, output=%r) — falling back to base video: %s",
            result.error, result.output_path, base_video,
        )
        ctx.mux_output = base_video
        return {"output_path": base_video, "has_audio": False, "has_subtitles": False, "mux_error": result.error or "mux produced no output"}

    ctx.mux_output = result.output_path
    logger.info("Final video scene: %s (%.1fs, %d bytes)",
                 result.output_path, result.duration_seconds, result.file_size_bytes)
    return {"output_path": result.output_path, "has_audio": result.has_audio, "has_subtitles": result.has_subtitles}


async def _handle_qc(job_id: str, job: Any) -> dict[str, Any]:
    from video_forge.qc.checker import QualityChecker

    ctx = _ctx(job_id)
    checker = QualityChecker()
    all_issues = []

    for shot_id, path in ctx.image_outputs.items():
        issues = await checker.check_image(path)
        all_issues.extend([i.to_dict() for i in issues])

    for shot_id, path in ctx.video_outputs.items():
        issues = await checker.check_video(path)
        all_issues.extend([i.to_dict() for i in issues])

    if ctx.mux_output:
        issues = await checker.check_video(ctx.mux_output)
        all_issues.extend([i.to_dict() for i in issues])

    ctx.qc_results = all_issues
    return {
        "total_issues": len(all_issues),
        "issues": all_issues[:20],
        "fallback_used": ctx.is_degraded,
        "fallback_reason": ", ".join(ctx.degraded_reasons),
    }


async def _handle_finalization(job_id: str, job: Any) -> dict[str, Any]:
    ctx = _ctx(job_id)
    settings = get_settings()

    layout = ctx.scene_layout
    if layout is None:
        from video_forge.jobs.scene_layout import SceneOutputLayout
        layout = SceneOutputLayout(
            settings.storage.output_dir,
            ctx.scene_slug or job_id[:8],
            concept=ctx.concept or None,
        )

    final_dir = layout.root

    await asyncio.sleep(2.0)

    if ctx.mux_output and Path(ctx.mux_output).exists():
        final_name = f"scene_{ctx.scene_slug}_{_timestamp_tag()}.mp4"
        final_dest = layout.final_dir / final_name
        _safe_move(ctx.mux_output, str(final_dest))
        ctx.mux_output = str(final_dest)

    for shot_id, path in ctx.image_outputs.items():
        src = Path(path)
        if src.exists():
            _safe_copy(src, layout.stills_dir / src.name)

    for char_name, paths in ctx.character_stills.items():
        for p in paths:
            src = Path(p)
            if src.exists():
                _safe_copy(src, layout.characters_dir / src.name)

    for view_name, path in ctx.location_pack.items():
        src = Path(path)
        if src.exists():
            _safe_copy(src, layout.location_pack_dir / src.name)

    for comp_id, path in ctx.composite_outputs.items():
        src = Path(path)
        if src.exists():
            _safe_copy(src, layout.composites_dir / src.name)

    for shot_id, path in ctx.video_outputs.items():
        src = Path(path)
        if src.exists():
            _safe_copy(src, layout.videos_dir / src.name)

    for shot_id, path in ctx.audio_outputs.items():
        src = Path(path)
        if src.exists():
            _safe_copy(src, layout.audio_dir / src.name)

    if ctx.subtitle_path and Path(ctx.subtitle_path).exists():
        _safe_copy(ctx.subtitle_path, layout.subtitles_dir / Path(ctx.subtitle_path).name)

    if ctx.scene_bible:
        layout.save_json("scripts", "scene_bible.json", ctx.scene_bible.model_dump() if hasattr(ctx.scene_bible, "model_dump") else {})
    if ctx.expanded_story:
        layout.save_json("scripts", "expanded_story.json", {"story": ctx.expanded_story, "genre_tags": ctx.genre_tags})
    if ctx.action_beats:
        layout.save_json("scripts", "action_beats.json", ctx.action_beats)
    if ctx.dialogue_enriched:
        layout.save_json("scripts", "dialogue_plan.json", ctx.dialogue_enriched)
    if ctx.compiled_prompts:
        layout.save_json("json-flow", "compiled_prompts.json", ctx.compiled_prompts)
    if ctx.shots:
        layout.save_json("json-flow", "shot_plans.json", ctx.shots)
        layout.save_json("shots", "shot_asset_map.json", {
            shot.get("shot_id", f"shot_{idx}"): {
                "background_reference": shot.get("background_reference", ""),
                "character_reference_paths": shot.get("character_reference_paths", []),
                "composite_path": shot.get("composite_path", ""),
                "video_path": ctx.video_outputs.get(shot.get("shot_id", ""), ""),
            }
            for idx, shot in enumerate(ctx.shots)
        })
    if ctx.qc_results:
        layout.save_json("reviews", "qc_results.json", ctx.qc_results)
    if ctx.location_pack:
        layout.save_json("location-pack", "location_pack.json", ctx.location_pack)

    manifest = {
        "job_id": job_id,
        "scene_slug": ctx.scene_slug,
        "concept": ctx.concept,
        "scene_input": ctx.scene_input,
        "render_scope": ctx.render_scope,
        "scene_length": ctx.scene_length,
        "validation_shot_id": ctx.validation_shot_id,
        "planned_shots": len(ctx.shots),
        "rendered_shots": len(ctx.video_outputs),
        "rendered_shot_ids": list(ctx.rendered_shot_ids),
        "duration_profile": ctx.duration_profile,
        "target_duration": ctx.target_duration,
        "images": dict(ctx.image_outputs),
        "character_stills": dict(ctx.character_stills),
        "location_pack": dict(ctx.location_pack),
        "composites": dict(ctx.composite_outputs),
        "videos": dict(ctx.video_outputs),
        "audio": dict(ctx.audio_outputs),
        "subtitles": ctx.subtitle_path,
        "final_output": ctx.mux_output,
        "degraded": ctx.is_degraded,
        "degraded_reasons": ctx.degraded_reasons,
        "validated": (not ctx.is_degraded) and len(ctx.qc_results) == 0,
        "qc_issues": len(ctx.qc_results),
        "all_artifacts": ctx.artifacts,
    }

    manifest_path = final_dir / "manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2))

    artifact_map = build_artifact_file_map(manifest, manifest_path.parent)
    upsert_artifact_index(settings.storage.output_dir, job_id, artifact_map)

    import time as _time
    run_report = {
        "job_id": job_id,
        "scene_slug": ctx.scene_slug,
        "concept": ctx.concept,
        "render_scope": ctx.render_scope,
        "scene_length": ctx.scene_length,
        "validation_shot_id": ctx.validation_shot_id,
        "duration_profile": ctx.duration_profile,
        "target_duration": ctx.target_duration,
        "quality_preset": ctx.quality_preset,
        "backend": ctx.scene_backend,
        "shots_planned": len(ctx.shots),
        "videos_generated": len(ctx.video_outputs),
        "rendered_shots": len(ctx.video_outputs),
        "images_generated": len(ctx.image_outputs),
        "characters_generated": sum(len(v) for v in ctx.character_stills.values()),
        "location_pack_generated": len(ctx.location_pack),
        "composites_generated": len(ctx.composite_outputs),
        "qc_issues": len(ctx.qc_results),
        "degraded": ctx.is_degraded,
        "degraded_reasons": ctx.degraded_reasons,
        "final_output": ctx.mux_output,
        "output_dir": str(final_dir),
        "stage_timings": ctx._stage_timings,
        "completed_at": _time.strftime("%Y-%m-%dT%H:%M:%S"),
    }
    if layout:
        layout.save_json("diagnostics", "run_report.json", run_report)

    if ctx._scene_log_handler:
        logger.info("PIPELINE COMPLETED — detaching per-scene log")
        from video_forge.logging_config import detach_scene_log
        try:
            detach_scene_log(ctx._scene_log_handler)
        except Exception:
            pass

    total_artifacts = (
        len(ctx.image_outputs) + len(ctx.video_outputs) +
        sum(len(v) for v in ctx.character_stills.values()) +
        len(ctx.location_pack) +
        len(ctx.composite_outputs)
    )
    return {
        "summary": f"Finalized scene '{ctx.scene_slug}' with {total_artifacts} artifacts",
        "manifest_path": str(manifest_path),
        "output_dir": str(final_dir),
        "final_output": ctx.mux_output,
        "total_artifacts": total_artifacts,
        "run_report_path": str(layout.diagnostics_dir / "run_report.json") if layout else "",
        "degraded": ctx.is_degraded,
        "degraded_reasons": ctx.degraded_reasons,
        "validated": (not ctx.is_degraded) and len(ctx.qc_results) == 0,
    }


async def _handle_reporting(job_id: str, job: Any) -> dict[str, Any]:
    from video_forge.reports.generator import ReportGenerator

    ctx = _ctx(job_id)
    generator = ReportGenerator()

    report = generator.build_morning_report(
        trends_data=ctx.research_result,
        concepts_data=ctx.concepts,
        selected_concept=ctx.selected_concept,
        output_files=[
            {"path": p, "file_type": "image"} for p in ctx.image_outputs.values()
        ] + [
            {"path": p, "file_type": "video"} for p in ctx.video_outputs.values()
        ] + ([{"path": ctx.mux_output, "file_type": "final"}] if ctx.mux_output else []),
        failures=[{"stage": i.get("check_type", "qc"), "error": i.get("message", "")} for i in ctx.qc_results],
    )

    settings = get_settings()
    report_dir = Path(settings.storage.output_dir) / "reports"
    report_dir.mkdir(parents=True, exist_ok=True)
    report_path = report_dir / f"{job_id}_morning.json"
    report_path.write_text(json.dumps(report.model_dump(), indent=2, default=str))

    _cleanup_ctx(job_id)

    return {"report_path": str(report_path), "report_id": report.report_id}


async def _handle_lora_training(job_id: str, job: Any) -> dict[str, Any]:
    from video_forge.assets.lora_trainer import LoRATrainer
    from video_forge.core.schemas.asset import LoRATrainingRequest

    params = job.parameters or {}
    trainer = LoRATrainer()

    request = LoRATrainingRequest(
        name=params.get("name", "untitled_lora"),
        dataset_path=params.get("dataset_path", ""),
        base_model=params.get("base_model", ""),
        training_steps=params.get("training_steps", 1000),
        learning_rate=params.get("learning_rate", 1e-4),
        network_rank=params.get("network_rank", 32),
    )
    status = await trainer.submit_training(request)
    return {"lora_job_id": status.job_id, "status": status.status}


def register_all_handlers(executor: JobExecutor) -> None:
    """Wire every JobStage to its real handler function."""
    from video_forge.jobs import single_scene_flow

    executor.register_handler(JobStage.TREND_COLLECTION, _handle_trend_collection)
    executor.register_handler(JobStage.TREND_ENRICHMENT, _handle_trend_enrichment)
    executor.register_handler(JobStage.IDEA_GENERATION, _handle_idea_generation)
    executor.register_handler(JobStage.STORY_JUDGING, _handle_story_judging)
    executor.register_handler(JobStage.CONCEPT_SELECTION, _handle_concept_selection)
    executor.register_handler(JobStage.PROJECT_PLANNING, _handle_project_planning)
    executor.register_handler(JobStage.SCENE_PLANNING, _handle_scene_planning)
    executor.register_handler(JobStage.SCENE_EXPANSION, _handle_scene_expansion)
    executor.register_handler(JobStage.CHARACTER_GENERATION, _handle_character_generation)
    executor.register_handler(JobStage.ACTION_PLANNING, _handle_action_planning)
    executor.register_handler(JobStage.DIALOGUE_PLANNING, _handle_dialogue_planning)
    executor.register_handler(JobStage.PROMPT_COMPILATION, _handle_prompt_compilation)
    executor.register_handler(
        JobStage.STILL_GENERATION,
        lambda job_id, job: single_scene_flow.handle_still_generation(job_id, job)
        if getattr(job, "job_type", "") == "single_scene"
        else _handle_still_generation(job_id, job),
    )
    executor.register_handler(JobStage.STILL_VERIFICATION, _handle_still_verification)
    executor.register_handler(JobStage.COMPOSITE_GENERATION, _handle_composite_generation)
    executor.register_handler(JobStage.COMPOSITE_VERIFICATION, _handle_composite_verification)
    executor.register_handler(
        JobStage.VIDEO_GENERATION,
        lambda job_id, job: single_scene_flow.handle_video_generation(job_id, job)
        if getattr(job, "job_type", "") == "single_scene"
        else _handle_video_generation(job_id, job),
    )
    executor.register_handler(
        JobStage.VIDEO_VERIFICATION,
        lambda job_id, job: single_scene_flow.handle_video_verification(job_id, job)
        if getattr(job, "job_type", "") == "single_scene"
        else _handle_video_verification(job_id, job),
    )
    executor.register_handler(JobStage.FRAME_EXTRACTION, _handle_frame_extraction)
    executor.register_handler(JobStage.CONTINUITY_UPDATE, _handle_continuity_update)
    executor.register_handler(JobStage.AUDIO_GENERATION, _handle_audio_generation)
    executor.register_handler(
        JobStage.SUBTITLE_GENERATION,
        lambda job_id, job: single_scene_flow.handle_subtitle_generation(job_id, job)
        if getattr(job, "job_type", "") == "single_scene"
        else _handle_subtitle_generation(job_id, job),
    )
    executor.register_handler(
        JobStage.MUXING,
        lambda job_id, job: single_scene_flow.handle_muxing(job_id, job)
        if getattr(job, "job_type", "") == "single_scene"
        else _handle_muxing(job_id, job),
    )
    executor.register_handler(
        JobStage.QC,
        lambda job_id, job: single_scene_flow.handle_qc(job_id, job)
        if getattr(job, "job_type", "") == "single_scene"
        else _handle_qc(job_id, job),
    )
    executor.register_handler(
        JobStage.FINALIZATION,
        lambda job_id, job: single_scene_flow.handle_finalization(job_id, job)
        if getattr(job, "job_type", "") == "single_scene"
        else _handle_finalization(job_id, job),
    )
    executor.register_handler(JobStage.REPORTING, _handle_reporting)
    executor.register_handler(JobStage.LORA_TRAINING, _handle_lora_training)
