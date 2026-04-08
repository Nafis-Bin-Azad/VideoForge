from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any

from video_forge.core.schemas.scene import DialogueLine, SceneBible

logger = logging.getLogger(__name__)

WORDS_PER_SECOND = 2.5
PAUSE_BETWEEN_SPEAKERS = 0.8
ESTABLISHING_DURATION = 3.0
REACTION_DURATION = 2.5
ACTION_DURATION_BASE = 3.5
DIALOGUE_PADDING = 1.0
TRANSITION_DURATION = 1.5
MIN_SEGMENT_DURATION = 2.0
MAX_SEGMENT_DURATION = 8.0
DEFAULT_SCENE_TARGET = 180.0


@dataclass
class TimelineSegment:
    segment_id: str
    start_time: float
    end_time: float
    shot_type: str
    intended_motion: str
    intended_emotion: str
    camera_move: str
    dialogue_line: str | None
    speaker: str | None
    action_description: str
    continuation_from_previous: bool
    target_frame_count: int
    characters: list[str] = field(default_factory=list)
    location_change: bool = False
    notes: str = ""

    @property
    def duration(self) -> float:
        return self.end_time - self.start_time


@dataclass
class SceneTimeline:
    segments: list[TimelineSegment] = field(default_factory=list)
    total_duration: float = 0.0
    scene_title: str = ""

    @property
    def segment_count(self) -> int:
        return len(self.segments)

    def summary(self) -> dict[str, Any]:
        return {
            "scene_title": self.scene_title,
            "total_duration": round(self.total_duration, 1),
            "segment_count": self.segment_count,
            "segments": [
                {
                    "id": s.segment_id,
                    "start": round(s.start_time, 1),
                    "end": round(s.end_time, 1),
                    "duration": round(s.duration, 1),
                    "shot_type": s.shot_type,
                    "dialogue": (s.dialogue_line or "")[:60],
                    "speaker": s.speaker or "",
                    "continuation": s.continuation_from_previous,
                }
                for s in self.segments
            ],
        }


def _speech_duration(text: str) -> float:
    words = len(text.split())
    return max(MIN_SEGMENT_DURATION, words / WORDS_PER_SECOND + DIALOGUE_PADDING)


def _infer_shot_type_for_beat(
    beat_type: str,
    has_dialogue: bool,
    beat_index: int,
    total_beats: int,
) -> str:
    if beat_index == 0:
        return "establishing"
    if beat_type in ("reaction", "reaction_pause"):
        return "reaction"
    if beat_type in ("action", "fight", "chase"):
        return "action_wide"
    if has_dialogue:
        if beat_index % 3 == 0:
            return "over_shoulder"
        return "dialogue_closeup"
    if beat_type == "transition":
        return "transition"
    if beat_type in ("emotional", "internal"):
        return "emotional_closeup"
    return "medium_two_shot"


def _infer_camera(shot_type: str) -> str:
    return {
        "establishing": "slow pan or static wide",
        "medium_two_shot": "steady medium framing",
        "dialogue_closeup": "tight closeup with shallow DOF",
        "over_shoulder": "over-shoulder angle",
        "reaction": "quick cut closeup",
        "action_wide": "dynamic tracking",
        "transition": "fade or wipe",
        "emotional_closeup": "slow push-in",
        "insert": "detail cutaway",
    }.get(shot_type, "steady")


def _infer_motion(shot_type: str, action: str) -> str:
    if action:
        return action
    return {
        "establishing": "slow breathing, ambient motion, camera drift",
        "medium_two_shot": "natural body language, weight shifts",
        "dialogue_closeup": "lip movement, eye motion, subtle expressions",
        "over_shoulder": "head turns, gestures",
        "reaction": "sharp expression change",
        "action_wide": "fast body movement, dynamic pose",
        "transition": "camera move between setups",
        "emotional_closeup": "subtle emotion shift, tear or smile forming",
    }.get(shot_type, "natural idle motion")


def _extend_segment(template: dict[str, Any], cycle_index: int) -> dict[str, Any]:
    clone = dict(template)
    shot_type = str(clone.get("shot_type", "medium_two_shot") or "medium_two_shot")
    if shot_type in {"dialogue_closeup", "over_shoulder"}:
        clone["shot_type"] = "reaction" if cycle_index % 2 else "medium_two_shot"
        clone["camera"] = _infer_camera(str(clone["shot_type"]))
    clone.pop("dialogue", None)
    clone["duration"] = max(
        MIN_SEGMENT_DURATION,
        min(
            MAX_SEGMENT_DURATION,
            float(clone.get("duration", 4.0) or 4.0) + (0.3 * (cycle_index % 4)),
        ),
    )
    clone["notes"] = f"{str(clone.get('notes', '')).strip()} extended continuation beat {cycle_index + 1}".strip()
    if not clone.get("action"):
        clone["action"] = "Continuation beat that preserves environment and character continuity"
    return clone


class TimelineBuilder:
    def __init__(self, fps: int = 24, target_duration: float = DEFAULT_SCENE_TARGET):
        self.fps = fps
        self.target_duration = target_duration

    def build_from_bible(self, bible: SceneBible) -> SceneTimeline:
        raw_segments = self._plan_segments(bible)
        raw_segments = self._expand_segments_to_target(raw_segments)

        current_scale = sum(s["duration"] for s in raw_segments)
        if current_scale > 0 and abs(current_scale - self.target_duration) > 5.0:
            scale = self.target_duration / current_scale
            scale = max(0.5, min(scale, 3.0))
            for seg in raw_segments:
                seg["duration"] = max(
                    MIN_SEGMENT_DURATION,
                    min(MAX_SEGMENT_DURATION, seg["duration"] * scale),
                )

        timeline_segments: list[TimelineSegment] = []
        cursor = 0.0
        char_names = [c.name for c in bible.characters]
        prev_speaker: str | None = None

        for i, seg in enumerate(raw_segments):
            dur = round(seg["duration"], 2)
            end_time = round(cursor + dur, 2)

            speaker = seg.get("speaker")
            continuation = (
                i > 0
                and not seg.get("location_change", False)
                and seg.get("shot_type") != "establishing"
            )

            seg_characters = seg.get("characters", char_names[:2])

            ts = TimelineSegment(
                segment_id=f"seg_{i + 1:03d}",
                start_time=cursor,
                end_time=end_time,
                shot_type=seg["shot_type"],
                intended_motion=seg.get("motion", ""),
                intended_emotion=seg.get("emotion", bible.emotional_tone),
                camera_move=seg.get("camera", ""),
                dialogue_line=seg.get("dialogue"),
                speaker=speaker,
                action_description=seg.get("action", ""),
                continuation_from_previous=continuation,
                target_frame_count=max(1, int(dur * self.fps)),
                characters=seg_characters,
                location_change=seg.get("location_change", False),
                notes=seg.get("notes", ""),
            )
            timeline_segments.append(ts)
            cursor = end_time
            prev_speaker = speaker

        return SceneTimeline(
            segments=timeline_segments,
            total_duration=round(cursor, 2),
            scene_title=bible.title,
        )

    def _expand_segments_to_target(self, segments: list[dict[str, Any]]) -> list[dict[str, Any]]:
        if not segments:
            return segments

        total_duration = sum(float(seg.get("duration", 0.0) or 0.0) for seg in segments)
        if self.target_duration <= 60 or total_duration >= self.target_duration * 0.9:
            return segments

        expanded = [dict(seg) for seg in segments]
        body = [dict(seg) for seg in segments[1:]] or [dict(seg) for seg in segments]
        target_segment_count = max(len(expanded), min(int(round(self.target_duration / 4.5)), 180))

        cycle_index = 0
        while (
            total_duration < self.target_duration * 0.92
            and len(expanded) < target_segment_count
            and body
        ):
            template = body[cycle_index % len(body)]
            extension = _extend_segment(template, cycle_index)
            expanded.append(extension)
            total_duration += float(extension.get("duration", 0.0) or 0.0)
            cycle_index += 1

        if expanded and total_duration > self.target_duration * 1.05:
            overflow = total_duration - self.target_duration
            expanded[-1]["duration"] = max(
                MIN_SEGMENT_DURATION,
                float(expanded[-1].get("duration", MIN_SEGMENT_DURATION) or MIN_SEGMENT_DURATION) - overflow,
            )

        return expanded

    def _plan_segments(self, bible: SceneBible) -> list[dict[str, Any]]:
        segments: list[dict[str, Any]] = []

        segments.append({
            "shot_type": "establishing",
            "duration": ESTABLISHING_DURATION,
            "motion": "slow breathing, ambient motion, camera drift across scene",
            "emotion": bible.emotional_tone,
            "camera": "slow pan or static wide",
            "action": f"Establishing {bible.location.name}",
            "notes": "opening shot",
        })

        char_names = [c.name for c in bible.characters]

        if bible.dialogue_plan:
            segments.extend(self._segments_from_dialogue(bible))
        else:
            segments.extend(self._segments_from_scene_type(bible))

        if len(segments) > 1:
            last = segments[-1]
            if last["shot_type"] not in ("reaction", "emotional_closeup"):
                segments.append({
                    "shot_type": "emotional_closeup" if bible.emotional_tone in ("sad", "dramatic", "tense") else "reaction",
                    "duration": REACTION_DURATION,
                    "motion": "subtle expression, slow blink, breathing",
                    "emotion": bible.emotional_tone,
                    "camera": "slow pull-back or hold",
                    "action": "Final reaction / scene denouement",
                    "characters": char_names[:1],
                    "notes": "closing beat",
                })

        return segments

    def _segments_from_dialogue(self, bible: SceneBible) -> list[dict[str, Any]]:
        segments: list[dict[str, Any]] = []
        char_names = [c.name for c in bible.characters]
        prev_speaker: str | None = None

        for i, dl in enumerate(bible.dialogue_plan):
            speech_dur = _speech_duration(dl.text)
            beat_type = "dialogue"

            if dl.action:
                beat_type = "action" if any(
                    w in dl.action.lower() for w in ("run", "fight", "hit", "grab", "throw", "push", "kick")
                ) else "dialogue"

            shot_type = _infer_shot_type_for_beat(beat_type, True, i + 1, len(bible.dialogue_plan) + 1)

            if prev_speaker and dl.speaker != prev_speaker and i > 0:
                segments.append({
                    "shot_type": "reaction",
                    "duration": min(REACTION_DURATION, PAUSE_BETWEEN_SPEAKERS + 0.5),
                    "motion": "expression shift, slight body movement",
                    "emotion": dl.emotion or bible.emotional_tone,
                    "camera": "quick cut closeup",
                    "action": f"{prev_speaker} reacts",
                    "characters": [prev_speaker],
                    "notes": "speaker change reaction",
                })

            motion = _infer_motion(shot_type, dl.action)
            segments.append({
                "shot_type": shot_type,
                "duration": speech_dur,
                "motion": motion,
                "emotion": dl.emotion or bible.emotional_tone,
                "camera": _infer_camera(shot_type),
                "dialogue": dl.text,
                "speaker": dl.speaker,
                "action": dl.action or f"{dl.speaker} speaks",
                "characters": [dl.speaker] if dl.speaker in [c for c in char_names] else char_names[:2],
                "notes": dl.shot_hint or "",
            })

            prev_speaker = dl.speaker

        return segments

    def _segments_from_scene_type(self, bible: SceneBible) -> list[dict[str, Any]]:
        segments: list[dict[str, Any]] = []
        char_names = [c.name for c in bible.characters]
        scene_type = bible.scene_type.lower()

        if scene_type in ("action", "fight", "chase"):
            for i in range(4):
                segments.append({
                    "shot_type": "action_wide" if i % 2 == 0 else "reaction",
                    "duration": ACTION_DURATION_BASE if i % 2 == 0 else REACTION_DURATION,
                    "motion": "fast dynamic movement" if i % 2 == 0 else "reaction expression",
                    "emotion": bible.emotional_tone,
                    "camera": "dynamic tracking" if i % 2 == 0 else "quick cut",
                    "action": f"Action beat {i + 1}",
                    "characters": char_names[:2],
                })
        elif scene_type in ("dialogue", "conversation", "confrontation"):
            for i in range(3):
                shot = "medium_two_shot" if i == 0 else ("dialogue_closeup" if i == 1 else "over_shoulder")
                segments.append({
                    "shot_type": shot,
                    "duration": 4.0,
                    "motion": _infer_motion(shot, ""),
                    "emotion": bible.emotional_tone,
                    "camera": _infer_camera(shot),
                    "action": f"Dialogue exchange {i + 1}",
                    "characters": char_names[:2],
                })
        else:
            for i in range(3):
                segments.append({
                    "shot_type": "medium_two_shot",
                    "duration": 4.0,
                    "motion": "natural idle motion and interaction",
                    "emotion": bible.emotional_tone,
                    "camera": "steady medium",
                    "action": f"Scene moment {i + 1}",
                    "characters": char_names[:2],
                })

        return segments
