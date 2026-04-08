from __future__ import annotations

import json
import logging
import uuid
from typing import Any

from video_forge.core.enums import ModelRole
from video_forge.core.schemas.project import (
    CharacterBrief,
    EnvironmentBrief,
    ScenePlan,
    StyleBrief,
)
from video_forge.core.schemas.story import ConceptCandidate
from video_forge.planning.shot_planner import ShotPlanner
from video_forge.providers.llm.base import LLMMessage
from video_forge.providers.llm.registry import get_llm_registry
from video_forge.story.roles.screenplay_writer import ScreenplayWriter

logger = logging.getLogger(__name__)


class ScenePlanner:
    def __init__(self):
        self.shot_planner = ShotPlanner()
        self.screenplay_writer = ScreenplayWriter()

    async def plan_scenes(
        self,
        concept: ConceptCandidate,
        style_brief: StyleBrief,
        characters: list[CharacterBrief],
        environments: list[EnvironmentBrief],
        format_config: dict[str, Any],
    ) -> list[ScenePlan]:
        target_shots = format_config.get("target_shots", 12)
        target_duration = format_config.get("target_duration", 60)

        screenplay = await self._generate_screenplay(
            concept, characters, target_duration,
        )

        screenplay_scenes = screenplay.get("scenes", [])
        if not screenplay_scenes:
            screenplay_scenes = await self._fallback_scene_breakdown(
                concept, max(1, target_shots // 4), target_duration, characters, environments,
            )

        scenes: list[ScenePlan] = []
        scene_count = len(screenplay_scenes)
        duration_per_scene = target_duration / max(scene_count, 1)

        for i, raw_scene in enumerate(screenplay_scenes):
            scene_id = str(uuid.uuid4())
            action_beats = raw_scene.get("action_beats", [])
            shots_for_scene = max(3, len(action_beats)) if action_beats else max(3, target_shots // scene_count)

            shots = await self.shot_planner.plan_shots(
                scene_id=scene_id,
                scene_data=raw_scene,
                style_brief=style_brief,
                characters=characters,
                environments=environments,
                target_shots=shots_for_scene,
                target_duration=duration_per_scene,
                screenplay_beats=action_beats,
            )

            scenes.append(ScenePlan(
                scene_id=scene_id,
                title=raw_scene.get("title", f"Scene {i + 1}"),
                description=raw_scene.get("scene_purpose", raw_scene.get("description", "")),
                location=raw_scene.get("location", ""),
                time_of_day=raw_scene.get("time_of_day", ""),
                mood=raw_scene.get("mood", ""),
                characters_present=raw_scene.get("characters_present", []),
                dialogue_summary=self._extract_dialogue_summary(action_beats),
                action_summary=self._extract_action_summary(action_beats),
                transition_in="fade_in" if i == 0 else "cut",
                transition_out=raw_scene.get("transition_out", "fade_out" if i == scene_count - 1 else "cut"),
                shots=shots,
            ))

        return scenes

    async def _generate_screenplay(
        self,
        concept: ConceptCandidate,
        characters: list[CharacterBrief],
        target_duration: float,
    ) -> dict[str, Any]:
        registry = get_llm_registry()
        provider, settings = registry.get_provider_for_role(ModelRole.PLANNER)

        concept_data = {
            "title": concept.title,
            "story_outline": concept.story_outline,
            "characters": [
                {"name": c.name, "description": c.description, "role_in_story": c.role_in_story}
                for c in characters
            ] if characters else [],
            "target_duration_seconds": target_duration,
        }

        try:
            screenplay = await self.screenplay_writer.write_screenplay(
                concept_data, provider, settings,
            )
            return screenplay
        except Exception as exc:
            logger.warning("Screenplay generation failed: %s", exc)
            return {}

    async def _fallback_scene_breakdown(
        self,
        concept: ConceptCandidate,
        scene_count: int,
        target_duration: float,
        characters: list[CharacterBrief],
        environments: list[EnvironmentBrief],
    ) -> list[dict[str, Any]]:
        registry = get_llm_registry()
        provider, settings = registry.get_provider_for_role(ModelRole.PLANNER)

        char_names = [c.name for c in characters]
        env_names = [e.name for e in environments]

        prompt = (
            f"Break this video concept into {scene_count} scenes for a ~{target_duration}s short:\n\n"
            f"Title: {concept.title}\n"
            f"Story: {concept.story_outline}\n"
            f"Characters: {', '.join(char_names)}\n"
            f"Environments: {', '.join(env_names)}\n\n"
            f"For each scene provide JSON array with:\n"
            "- title, description, location, time_of_day, mood\n"
            "- characters_present (list of names)\n"
            "- scene_purpose, transition_out\n"
            "- action_beats: array of {{type, character, action, dialogue, emotion, camera_suggestion, motion_notes}}\n"
        )

        response = await provider.generate(
            [LLMMessage(role="user", content=prompt)],
            settings,
            system_prompt="You are a cinematic storyboard director. Return valid JSON array.",
        )

        try:
            parsed = json.loads(response.content)
            return parsed if isinstance(parsed, list) else [parsed]
        except json.JSONDecodeError:
            return [{"title": f"Scene {i + 1}", "description": concept.story_outline}
                    for i in range(scene_count)]

    def _extract_dialogue_summary(self, beats: list[dict]) -> str:
        lines = []
        for b in beats:
            dialogue = b.get("dialogue", "")
            character = b.get("character", "")
            if dialogue:
                lines.append(f"{character}: {dialogue}" if character else dialogue)
        return " | ".join(lines[:5])

    def _extract_action_summary(self, beats: list[dict]) -> str:
        actions = [b.get("action", "") for b in beats if b.get("action")]
        return " -> ".join(actions[:5])
