from __future__ import annotations

import copy
import json
import logging
import uuid
from typing import Any

from video_forge.config import SCENE_QUALITY_PRESETS
from video_forge.core.enums import ModelRole, ShotType, VideoStyle
from video_forge.core.schemas.project import (
    CharacterBrief,
    EnvironmentBrief,
    ShotPlan,
    StyleBrief,
)
from video_forge.core.schemas.scene import SceneBible
from video_forge.planning.prompt_compiler import PromptCompiler
from video_forge.planning.timeline import SceneTimeline
from video_forge.planning.templates import (
    LTX_PROMPT_STYLE_GUIDE,
    SHOT_PACING_RULES,
    SHOT_TYPE_DESCRIPTIONS,
)
from video_forge.providers.llm.base import LLMMessage
from video_forge.providers.llm.registry import get_llm_registry

logger = logging.getLogger(__name__)

CAMERA_TO_SHOT_TYPE: dict[str, ShotType] = {
    "close-up": ShotType.DIALOGUE_CLOSEUP,
    "closeup": ShotType.DIALOGUE_CLOSEUP,
    "extreme close-up": ShotType.EMOTIONAL_CLOSEUP,
    "medium": ShotType.MEDIUM_TWO_SHOT,
    "medium shot": ShotType.MEDIUM_TWO_SHOT,
    "wide": ShotType.ESTABLISHING,
    "wide shot": ShotType.ESTABLISHING,
    "establishing": ShotType.ESTABLISHING,
    "over-shoulder": ShotType.OVER_SHOULDER,
    "over shoulder": ShotType.OVER_SHOULDER,
    "low-angle": ShotType.ACTION_WIDE,
    "bird-eye": ShotType.AERIAL,
    "bird's-eye": ShotType.AERIAL,
    "overhead": ShotType.AERIAL,
    "aerial": ShotType.AERIAL,
    "insert": ShotType.INSERT,
    "detail": ShotType.INSERT,
    "reaction": ShotType.REACTION,
    "tracking": ShotType.TRACKING_RUN,
    "tracking shot": ShotType.TRACKING_RUN,
    "running": ShotType.TRACKING_RUN,
    "chase": ShotType.TRACKING_RUN,
    "zoom-in": ShotType.DRAMATIC_ZOOM,
    "zoom in": ShotType.DRAMATIC_ZOOM,
    "impact zoom": ShotType.DRAMATIC_ZOOM,
    "dramatic zoom": ShotType.DRAMATIC_ZOOM,
    "speed line": ShotType.SPEED_LINE,
    "speed lines": ShotType.SPEED_LINE,
    "dash": ShotType.SPEED_LINE,
    "pan": ShotType.PAN_ACROSS,
    "panoramic": ShotType.PAN_ACROSS,
    "pan across": ShotType.PAN_ACROSS,
    "character intro": ShotType.CHARACTER_INTRO,
    "entrance": ShotType.CHARACTER_INTRO,
    "reveal": ShotType.CHARACTER_INTRO,
    "power-up": ShotType.POWER_UP,
    "power up": ShotType.POWER_UP,
    "transformation": ShotType.POWER_UP,
    "silhouette": ShotType.SILHOUETTE,
    "backlit": ShotType.SILHOUETTE,
}

BEAT_TYPE_INTENSITY: dict[str, float] = {
    "action": 0.8,
    "dialogue": 0.4,
    "reaction": 0.3,
    "transition": 0.2,
}


class ShotPlanner:
    async def plan_shots(
        self,
        scene_id: str,
        scene_data: dict[str, Any],
        style_brief: StyleBrief,
        characters: list[CharacterBrief],
        environments: list[EnvironmentBrief],
        target_shots: int = 6,
        target_duration: float = 30.0,
        screenplay_beats: list[dict[str, Any]] | None = None,
    ) -> list[ShotPlan]:
        if screenplay_beats:
            shots = self._convert_beats_to_shots(
                scene_id, screenplay_beats, style_brief, characters, target_duration,
            )
        else:
            raw_shots = await self._generate_shots_from_llm(
                scene_data, style_brief, characters, target_shots, target_duration,
            )
            shots = self._build_shot_plans(
                scene_id, raw_shots, style_brief, characters, target_duration,
            )

        if shots and shots[0].shot_type != ShotType.ESTABLISHING:
            establishing = ShotPlan(
                shot_id=str(uuid.uuid4()),
                scene_id=scene_id,
                sequence_index=0,
                shot_type=ShotType.ESTABLISHING,
                acting_intensity=0.1,
                prompt=self._build_wan_prompt({
                    "camera_suggestion": "wide establishing",
                    "action": f"Wide view of {scene_data.get('location', 'the scene')}",
                    "motion_notes": "slow camera pan across the environment",
                }, style_brief),
                negative_prompt=style_brief.negative_prompt_additions,
                camera_language="wide establishing",
                motion_guidance="slow pan",
                duration_seconds=min(4.0, target_duration * 0.15),
                story_purpose="Establish the setting and mood",
            )
            for s in shots:
                s.sequence_index += 1
            shots.insert(0, establishing)

        return shots

    def _convert_beats_to_shots(
        self,
        scene_id: str,
        beats: list[dict[str, Any]],
        style_brief: StyleBrief,
        characters: list[CharacterBrief],
        target_duration: float,
    ) -> list[ShotPlan]:
        shots: list[ShotPlan] = []
        duration_per_beat = target_duration / max(len(beats), 1)

        for i, beat in enumerate(beats):
            camera = beat.get("camera_suggestion", "medium")
            shot_type = self._infer_shot_type(camera, beat.get("type", "action"))
            intensity = BEAT_TYPE_INTENSITY.get(beat.get("type", "action"), 0.5)

            dialogue = beat.get("dialogue", "")
            character = beat.get("character", "")
            action = beat.get("action", "")
            emotion = beat.get("emotion", "")

            subtitle = ""
            if dialogue:
                subtitle = f"[{character}]: {dialogue}" if character else dialogue

            duration = self._estimate_duration(shot_type, dialogue, duration_per_beat)

            shots.append(ShotPlan(
                shot_id=str(uuid.uuid4()),
                scene_id=scene_id,
                sequence_index=i,
                shot_type=shot_type,
                acting_intensity=intensity,
                prompt=self._build_wan_prompt(beat, style_brief),
                negative_prompt=style_brief.negative_prompt_additions,
                dialogue_line=dialogue,
                character_action=action,
                emotional_beat=emotion,
                story_purpose=beat.get("type", ""),
                continuity_notes=f"Character: {character}, Emotion: {emotion}" if character else "",
                character_state={character: emotion} if character and emotion else {},
                camera_language=camera,
                motion_guidance=beat.get("motion_notes", ""),
                duration_seconds=duration,
                audio_line=dialogue,
                subtitle_line=subtitle,
            ))

        return shots

    def _build_shot_plans(
        self,
        scene_id: str,
        raw_shots: list[dict[str, Any]],
        style_brief: StyleBrief,
        characters: list[CharacterBrief],
        target_duration: float,
    ) -> list[ShotPlan]:
        duration_per = target_duration / max(len(raw_shots), 1)
        shots: list[ShotPlan] = []

        for i, raw in enumerate(raw_shots):
            camera = raw.get("camera", raw.get("camera_suggestion", "medium"))
            shot_type = self._infer_shot_type(camera, raw.get("type", "action"))
            dialogue = raw.get("dialogue", raw.get("audio_line", ""))

            subtitle = ""
            if dialogue:
                char = raw.get("character", "")
                subtitle = f"[{char}]: {dialogue}" if char else dialogue

            shots.append(ShotPlan(
                shot_id=str(uuid.uuid4()),
                scene_id=scene_id,
                sequence_index=i,
                shot_type=shot_type,
                acting_intensity=raw.get("acting_intensity", 0.5),
                prompt=self._build_wan_prompt(raw, style_brief),
                negative_prompt=style_brief.negative_prompt_additions,
                dialogue_line=dialogue,
                character_action=raw.get("action", raw.get("description", "")),
                emotional_beat=raw.get("emotion", raw.get("mood", "")),
                continuity_notes=raw.get("continuity_notes", ""),
                character_state={
                    name: raw.get("character_states", {}).get(name, "")
                    for name in [c.name for c in characters]
                },
                camera_language=camera,
                motion_guidance=raw.get("motion", raw.get("motion_notes", "")),
                duration_seconds=raw.get("duration", duration_per),
                audio_line=dialogue,
                subtitle_line=subtitle,
            ))

        return shots

    async def _generate_shots_from_llm(
        self,
        scene_data: dict[str, Any],
        style_brief: StyleBrief,
        characters: list[CharacterBrief],
        target_shots: int,
        target_duration: float,
    ) -> list[dict[str, Any]]:
        registry = get_llm_registry()
        provider, settings = registry.get_provider_for_role(ModelRole.PLANNER)

        shot_types_info = "\n".join(
            f"- {k}: {v}" for k, v in SHOT_TYPE_DESCRIPTIONS.items()
        )

        prompt = (
            f"Create {target_shots} shots for this video scene (~{target_duration}s total):\n\n"
            f"Scene: {json.dumps(scene_data)[:2000]}\n\n"
            f"Available shot types:\n{shot_types_info}\n\n"
            f"{SHOT_PACING_RULES}\n\n"
            "For each shot, return a JSON array where each element has:\n"
            "- camera_suggestion: one of the shot type keys listed above\n"
            "- type: action|dialogue|reaction|transition\n"
            "- character: who is the focus of this shot\n"
            "- action: physical action with temporal flow (slowly, quickly, over two seconds)\n"
            "- dialogue: exact spoken line, or empty string\n"
            "- emotion: physical emotional cues (clenched jaw, trembling hands), NOT abstract labels\n"
            "- motion_notes: ALL movement — character body, hair, clothing, environment, camera\n"
            "- audio_cues: ambient sounds, voice delivery, effects\n"
            f"- duration: seconds, totaling ~{target_duration}s\n"
        )

        system_prompt = (
            "You are a professional storyboard artist and cinematographer "
            "specializing in shot design for LTX-2.3 AI video generation.\n\n"
            "<output_contract>\n"
            "- Return ONLY a valid JSON array. No text outside the array.\n"
            "- Every shot must have ALL fields populated with specific content.\n"
            "- Use at least 3 different shot types across the sequence.\n"
            "- Include dynamic shot types (tracking_run, dramatic_zoom, "
            "speed_line, character_intro, silhouette) where dramatically appropriate.\n"
            "- All string values must be plain prose sentences. Never use markdown, "
            "bullet points, dashes at line starts, numbered lists, headers, or formatting symbols "
            "inside any string value. No hyphens beginning phrases. Pure descriptive prose only.\n"
            "</output_contract>\n\n"
            "SHOT DESIGN PRINCIPLES:\n"
            "- Always start with an establishing shot and vary shot types throughout.\n"
            "- Describe motion as a complete temporal sequence, not a frozen pose.\n"
            "- Express emotion through physical cues visible in video: clenched jaw, "
            "glistening eyes, trembling hands, never abstract labels alone.\n"
            "- Include environmental motion in every shot: wind, particles, light shifts.\n"
            "- Camera movement should be specific: slow dolly-in over 2 seconds, "
            "not just close-up.\n"
            "- Describe what subjects look like AFTER camera movement completes.\n"
            "- Include audio cues: ambient sound, dialogue delivery style, effects.\n\n"
            f"<ltx_style_reference>\n{LTX_PROMPT_STYLE_GUIDE}\n</ltx_style_reference>"
        )

        response = await provider.generate(
            [LLMMessage(role="user", content=prompt)],
            settings,
            system_prompt=system_prompt,
        )

        try:
            parsed = json.loads(response.content)
            return parsed if isinstance(parsed, list) else [parsed]
        except json.JSONDecodeError:
            return [{"description": scene_data.get("description", ""),
                     "camera": "medium shot", "type": "action"}
                    for _ in range(target_shots)]

    def _infer_shot_type(self, camera: str, beat_type: str) -> ShotType:
        camera_lower = camera.lower().strip()
        for key, st in CAMERA_TO_SHOT_TYPE.items():
            if key in camera_lower:
                return st

        if beat_type == "reaction":
            return ShotType.REACTION
        if beat_type == "transition":
            return ShotType.TRANSITION
        if beat_type == "dialogue":
            return ShotType.DIALOGUE_CLOSEUP

        return ShotType.MEDIUM_TWO_SHOT

    def _estimate_duration(self, shot_type: ShotType, dialogue: str, default: float) -> float:
        base_durations = {
            ShotType.ESTABLISHING: 4.0,
            ShotType.DIALOGUE_CLOSEUP: 5.0,
            ShotType.REACTION: 3.0,
            ShotType.INSERT: 2.5,
            ShotType.TRANSITION: 3.0,
            ShotType.EMOTIONAL_CLOSEUP: 5.0,
            ShotType.ACTION_WIDE: 5.0,
            ShotType.OVER_SHOULDER: 4.0,
            ShotType.MEDIUM_TWO_SHOT: 4.0,
            ShotType.TRACKING_RUN: 5.0,
            ShotType.DRAMATIC_ZOOM: 2.5,
            ShotType.SPEED_LINE: 3.0,
            ShotType.PAN_ACROSS: 5.0,
            ShotType.AERIAL: 4.0,
            ShotType.CHARACTER_INTRO: 4.0,
            ShotType.POWER_UP: 5.0,
            ShotType.SILHOUETTE: 3.5,
        }
        base = base_durations.get(shot_type, default)

        if dialogue:
            words = len(dialogue.split())
            speech_time = words * 0.4
            base = max(base, speech_time)
            cap = max(18.0, speech_time + 2.0)
        else:
            cap = 12.0
        return round(min(base, cap), 1)

    def _build_wan_prompt(self, shot_data: dict, style_brief: StyleBrief) -> str:
        parts: list[str] = []

        if style_brief.prompt_prefix:
            parts.append(style_brief.prompt_prefix)

        parts.append("cinematic style")

        character = shot_data.get("character", "")
        if character:
            parts.append(f"{character}")

        action = shot_data.get("action", shot_data.get("description", ""))
        if action:
            parts.append(action)

        motion = shot_data.get("motion_notes", shot_data.get("motion", ""))
        if motion:
            parts.append(motion)

        emotion = shot_data.get("emotion", "")
        if emotion:
            parts.append(f"{emotion} expression")

        camera = shot_data.get("camera_suggestion", shot_data.get("camera", ""))
        if camera:
            parts.append(f"{camera} shot")

        env = shot_data.get("environment_details", "")
        if env:
            parts.append(str(env))

        lighting = shot_data.get("lighting", "")
        if lighting:
            parts.append(lighting)

        if not any(motion_word in " ".join(parts).lower()
                    for motion_word in ["moves", "walks", "runs", "turns", "gestures",
                                        "reaches", "jumps", "speaks", "nods", "shakes"]):
            parts.append("character moves naturally with subtle body animation")

        return ", ".join(p for p in parts if p)

    async def plan_scene_shots(
        self,
        bible: SceneBible,
        quality_preset: str = "scene_test_quick",
        target_duration: float | None = None,
        scene_timeline: SceneTimeline | None = None,
        style: VideoStyle = VideoStyle.REALISTIC,
    ) -> list[ShotPlan]:
        compiler = PromptCompiler(style)
        scene_id = str(uuid.uuid4())

        if (
            scene_timeline
            and scene_timeline.segments
            and target_duration
            and target_duration > 60
        ):
            target_count = max(len(scene_timeline.segments), 3)
        elif target_duration and target_duration > 30:
            avg_segment = 4.0
            target_count = max(3, min(int(target_duration / avg_segment), 120))
        else:
            target_count = max(3, bible.shot_count_hint)

        shot_sequence = self._design_shot_sequence(bible, target_count)
        dialogue_idx = 0
        shots: list[ShotPlan] = []

        for i, shot_def in enumerate(shot_sequence):
            shot_type = shot_def["shot_type"]
            characters_in_shot = shot_def.get("characters", [c.name for c in bible.characters[:2]])

            dialogue_line = ""
            speaker = ""
            emotion = shot_def.get("emotion", bible.emotional_tone)
            action = shot_def.get("action", "")

            if shot_def.get("has_dialogue") and dialogue_idx < len(bible.dialogue_plan):
                dl = bible.dialogue_plan[dialogue_idx]
                dialogue_line = dl.text
                speaker = dl.speaker
                emotion = dl.emotion or emotion
                action = dl.action or action
                dialogue_idx += 1

            shot_data = {
                "shot_type": shot_type,
                "characters": characters_in_shot,
                "dialogue_line": dialogue_line,
                "speaker": speaker,
                "emotional_beat": emotion,
                "character_action": action,
                "camera_language": shot_def.get("camera", bible.camera_language),
                "motion_guidance": shot_def.get("motion", ""),
            }

            prompt, neg_prompt = compiler.compile_shot_prompt(shot_data, bible, backend="ltx23")

            subtitle = ""
            if dialogue_line:
                subtitle = f"[{speaker}]: {dialogue_line}" if speaker else dialogue_line

            if (
                scene_timeline
                and i < len(scene_timeline.segments)
                and target_duration
                and target_duration > 60
            ):
                duration = round(scene_timeline.segments[i].duration, 1)
            else:
                duration = self._estimate_duration(ShotType(shot_type), dialogue_line, 4.0)
                purpose = (
                    shot_def.get("purpose", "").lower()
                    if isinstance(shot_def.get("purpose"), str)
                    else ""
                )
                if "establishing" in purpose or shot_type == "establishing":
                    duration = max(duration, 3.0)
                elif "dialogue" in purpose or shot_type in ("dialogue_closeup", "over_shoulder"):
                    duration = max(duration, 4.0)
                elif "reaction" in purpose or shot_type == "reaction":
                    duration = max(min(duration, 3.5), 2.0)

            shots.append(ShotPlan(
                shot_id=str(uuid.uuid4()),
                scene_id=scene_id,
                sequence_index=i,
                shot_type=ShotType(shot_type),
                acting_intensity=shot_def.get("intensity", 0.5),
                prompt=prompt,
                negative_prompt=neg_prompt,
                dialogue_line=dialogue_line,
                character_action=action,
                emotional_beat=emotion,
                story_purpose=shot_def.get("purpose", ""),
                camera_language=shot_def.get("camera", ""),
                motion_guidance=shot_def.get("motion", ""),
                duration_seconds=duration,
                audio_line=dialogue_line,
                subtitle_line=subtitle,
                characters=characters_in_shot,
                speaker=speaker,
                background_reference=f"location:{shot_type}",
                wardrobe_selection={
                    name: (
                        bible.wardrobe_for(name).outfit_name
                        if bible.wardrobe_for(name) is not None
                        else ""
                    )
                    for name in characters_in_shot
                },
                audio_expectation=dialogue_line or "ambient scene audio",
                continuity_in=(
                    "Continue from previous shot"
                    if i > 0 and shot_type not in ("establishing", "transition")
                    else "Fresh scene anchor"
                ),
                continuity_out=(
                    "Hold location and wardrobe continuity for next shot"
                    if i < len(shot_sequence) - 1
                    else "Resolve scene beat"
                ),
            ))

        return shots

    def _design_shot_sequence(
        self, bible: SceneBible, target_count: int
    ) -> list[dict[str, Any]]:
        scene_type = bible.scene_type.lower()
        all_char_names = [c.name for c in bible.characters]

        sequence = SCENE_SHOT_PATTERNS.get(scene_type)
        if not sequence:
            sequence = SCENE_SHOT_PATTERNS.get("dialogue", DEFAULT_SHOT_PATTERN)

        if target_count <= len(sequence):
            result = [copy.deepcopy(d) for d in sequence[:target_count]]
        else:
            result = [copy.deepcopy(d) for d in sequence]
            body = [d for d in sequence if d["shot_type"] != "establishing"]
            if not body:
                body = sequence
            while len(result) < target_count:
                idx = (len(result) - len(sequence)) % len(body)
                result.append(copy.deepcopy(body[idx]))

        dialogue_count = len(bible.dialogue_plan)
        assigned = 0
        for shot_def in result:
            if shot_def["shot_type"] in ("dialogue_closeup", "over_shoulder", "medium_two_shot"):
                if assigned < dialogue_count:
                    shot_def["has_dialogue"] = True
                    dl = bible.dialogue_plan[assigned]
                    shot_def["characters"] = [dl.speaker] + [
                        n for n in all_char_names if n != dl.speaker
                    ][:1]
                    assigned += 1

        for shot_def in result:
            if "characters" not in shot_def:
                shot_def["characters"] = all_char_names[:2]

        return result


SCENE_SHOT_PATTERNS: dict[str, list[dict[str, Any]]] = {
    "dialogue": [
        {"shot_type": "establishing", "purpose": "set the scene", "intensity": 0.1, "camera": "wide pan", "motion": "slow camera movement"},
        {"shot_type": "medium_two_shot", "purpose": "introduce characters", "intensity": 0.3, "camera": "medium shot", "motion": "subtle breathing"},
        {"shot_type": "dialogue_closeup", "purpose": "first speaker", "intensity": 0.5, "camera": "close-up", "motion": "talking, gesturing"},
        {"shot_type": "over_shoulder", "purpose": "response", "intensity": 0.5, "camera": "over-shoulder", "motion": "speaking, reacting"},
        {"shot_type": "reaction", "purpose": "emotional reaction", "intensity": 0.6, "camera": "close-up reaction", "motion": "emotional expression change"},
        {"shot_type": "dialogue_closeup", "purpose": "emotional peak", "intensity": 0.8, "camera": "tight close-up", "motion": "intense expression"},
        {"shot_type": "medium_two_shot", "purpose": "resolution beat", "intensity": 0.4, "camera": "medium shot", "motion": "characters settling"},
        {"shot_type": "establishing", "purpose": "closing beat", "intensity": 0.1, "camera": "wide pull-back", "motion": "slow pull-back"},
    ],
    "confrontation": [
        {"shot_type": "establishing", "purpose": "tension setup", "intensity": 0.2, "camera": "wide establishing", "motion": "slow dramatic reveal"},
        {"shot_type": "medium_two_shot", "purpose": "face-off framing", "intensity": 0.4, "camera": "medium two-shot", "motion": "characters squaring up"},
        {"shot_type": "dialogue_closeup", "purpose": "challenge delivered", "intensity": 0.6, "camera": "close-up", "motion": "speaking intensely"},
        {"shot_type": "reaction", "purpose": "opponent reacts", "intensity": 0.5, "camera": "reaction close-up", "motion": "eyes narrowing, jaw clenching"},
        {"shot_type": "over_shoulder", "purpose": "confrontation escalates", "intensity": 0.7, "camera": "over-shoulder", "motion": "stepping forward"},
        {"shot_type": "emotional_closeup", "purpose": "emotional climax", "intensity": 0.9, "camera": "extreme close-up", "motion": "intense emotion shown"},
        {"shot_type": "medium_two_shot", "purpose": "aftermath", "intensity": 0.3, "camera": "medium wide", "motion": "characters processing"},
    ],
    "action": [
        {"shot_type": "establishing", "purpose": "arena setup", "intensity": 0.2, "camera": "wide establishing", "motion": "dramatic reveal"},
        {"shot_type": "medium_two_shot", "purpose": "combatants ready", "intensity": 0.5, "camera": "medium shot", "motion": "battle stance"},
        {"shot_type": "action_wide", "purpose": "first exchange", "intensity": 0.8, "camera": "dynamic wide", "motion": "attack and dodge"},
        {"shot_type": "reaction", "purpose": "impact reaction", "intensity": 0.6, "camera": "reaction shot", "motion": "recoil and recovery"},
        {"shot_type": "action_wide", "purpose": "counter attack", "intensity": 0.9, "camera": "tracking shot", "motion": "fast counter move"},
        {"shot_type": "emotional_closeup", "purpose": "determination", "intensity": 0.7, "camera": "close-up", "motion": "determined expression"},
        {"shot_type": "action_wide", "purpose": "decisive blow", "intensity": 1.0, "camera": "dynamic angle", "motion": "powerful decisive action"},
        {"shot_type": "establishing", "purpose": "aftermath", "intensity": 0.2, "camera": "wide pull-out", "motion": "settling dust"},
    ],
    "training": [
        {"shot_type": "establishing", "purpose": "training ground", "intensity": 0.1, "camera": "wide pan", "motion": "environment sweep"},
        {"shot_type": "medium_two_shot", "purpose": "preparation", "intensity": 0.3, "camera": "medium", "motion": "warm-up stretches"},
        {"shot_type": "action_wide", "purpose": "training begins", "intensity": 0.6, "camera": "tracking", "motion": "exercise movements"},
        {"shot_type": "dialogue_closeup", "purpose": "coaching moment", "intensity": 0.4, "camera": "close-up", "motion": "speaking encouragement"},
        {"shot_type": "action_wide", "purpose": "pushing limits", "intensity": 0.8, "camera": "dynamic angle", "motion": "intense training action"},
        {"shot_type": "emotional_closeup", "purpose": "breakthrough", "intensity": 0.7, "camera": "close-up", "motion": "sweat and determination"},
    ],
    "slice_of_life": [
        {"shot_type": "establishing", "purpose": "setting the scene", "intensity": 0.1, "camera": "wide gentle pan", "motion": "calm environment"},
        {"shot_type": "medium_two_shot", "purpose": "characters together", "intensity": 0.2, "camera": "medium", "motion": "relaxed interaction"},
        {"shot_type": "dialogue_closeup", "purpose": "casual chat", "intensity": 0.3, "camera": "close-up", "motion": "friendly expression"},
        {"shot_type": "insert", "purpose": "detail moment", "intensity": 0.1, "camera": "insert detail", "motion": "object focus"},
        {"shot_type": "over_shoulder", "purpose": "conversation flow", "intensity": 0.3, "camera": "over-shoulder", "motion": "natural gestures"},
        {"shot_type": "emotional_closeup", "purpose": "warm moment", "intensity": 0.4, "camera": "gentle close-up", "motion": "soft smile forming"},
    ],
    "emotional": [
        {"shot_type": "establishing", "purpose": "mood setting", "intensity": 0.2, "camera": "wide atmospheric", "motion": "wind or light effects"},
        {"shot_type": "medium_two_shot", "purpose": "emotional distance", "intensity": 0.4, "camera": "medium", "motion": "hesitant body language"},
        {"shot_type": "dialogue_closeup", "purpose": "vulnerable confession", "intensity": 0.7, "camera": "close-up", "motion": "eyes glistening"},
        {"shot_type": "reaction", "purpose": "emotional impact", "intensity": 0.6, "camera": "reaction", "motion": "stunned expression"},
        {"shot_type": "emotional_closeup", "purpose": "emotional peak", "intensity": 0.9, "camera": "extreme close-up", "motion": "tears forming"},
        {"shot_type": "medium_two_shot", "purpose": "emotional resolution", "intensity": 0.5, "camera": "medium two-shot", "motion": "reaching out or embracing"},
        {"shot_type": "establishing", "purpose": "emotional coda", "intensity": 0.2, "camera": "wide pull-back", "motion": "peaceful settling"},
    ],
    "chase": [
        {"shot_type": "establishing", "purpose": "chase location", "intensity": 0.3, "camera": "wide establishing", "motion": "environment visible, tension building"},
        {"shot_type": "tracking_run", "purpose": "pursuit begins", "intensity": 0.7, "camera": "tracking shot", "motion": "character sprinting, camera keeping pace"},
        {"shot_type": "dramatic_zoom", "purpose": "pursuer spotted", "intensity": 0.8, "camera": "rapid zoom-in", "motion": "face shows alarm, quick head turn"},
        {"shot_type": "speed_line", "purpose": "acceleration burst", "intensity": 0.9, "camera": "dynamic tracking", "motion": "dash with speed lines, motion blur"},
        {"shot_type": "reaction", "purpose": "escape check", "intensity": 0.5, "camera": "close-up reaction", "motion": "glancing back, panting"},
        {"shot_type": "tracking_run", "purpose": "narrow escape", "intensity": 0.8, "camera": "low-angle tracking", "motion": "dodging obstacles at speed"},
        {"shot_type": "aerial", "purpose": "chase geography", "intensity": 0.3, "camera": "overhead shot", "motion": "both figures visible from above, gap between them"},
        {"shot_type": "emotional_closeup", "purpose": "chase resolution", "intensity": 0.6, "camera": "close-up", "motion": "relief or exhaustion on face"},
    ],
    "power_arc": [
        {"shot_type": "establishing", "purpose": "arena setup", "intensity": 0.2, "camera": "wide establishing", "motion": "dramatic environment"},
        {"shot_type": "character_intro", "purpose": "protagonist entrance", "intensity": 0.5, "camera": "low-angle reveal", "motion": "dramatic character entrance with wind"},
        {"shot_type": "medium_two_shot", "purpose": "opponents face off", "intensity": 0.6, "camera": "medium two-shot", "motion": "squaring up, tension in stance"},
        {"shot_type": "action_wide", "purpose": "first clash", "intensity": 0.8, "camera": "dynamic wide", "motion": "powerful exchange of blows"},
        {"shot_type": "dramatic_zoom", "purpose": "turning point", "intensity": 0.7, "camera": "rapid zoom", "motion": "realization on face"},
        {"shot_type": "power_up", "purpose": "power awakening", "intensity": 0.9, "camera": "circling shot", "motion": "energy radiating, hair rising, ground cracking"},
        {"shot_type": "speed_line", "purpose": "empowered strike", "intensity": 1.0, "camera": "dynamic tracking", "motion": "devastating attack with speed lines"},
        {"shot_type": "silhouette", "purpose": "aftermath", "intensity": 0.4, "camera": "wide backlit", "motion": "victor standing in silhouette against light"},
    ],
    "mystery": [
        {"shot_type": "establishing", "purpose": "ominous setting", "intensity": 0.2, "camera": "slow wide pan", "motion": "fog drifting, shadows deepening"},
        {"shot_type": "tracking_run", "purpose": "cautious approach", "intensity": 0.4, "camera": "tracking behind character", "motion": "walking carefully through environment"},
        {"shot_type": "insert", "purpose": "clue discovery", "intensity": 0.3, "camera": "insert detail", "motion": "hand reaching for object"},
        {"shot_type": "dramatic_zoom", "purpose": "startling reveal", "intensity": 0.7, "camera": "sudden zoom-in", "motion": "eyes widen, gasp"},
        {"shot_type": "pan_across", "purpose": "evidence survey", "intensity": 0.3, "camera": "slow pan", "motion": "scanning across scene details"},
        {"shot_type": "reaction", "purpose": "realization", "intensity": 0.6, "camera": "close-up", "motion": "expression shifts as understanding dawns"},
        {"shot_type": "silhouette", "purpose": "mysterious figure", "intensity": 0.5, "camera": "wide backlit", "motion": "shadowy figure standing in doorway"},
    ],
}

DEFAULT_SHOT_PATTERN = SCENE_SHOT_PATTERNS["dialogue"]
