from __future__ import annotations

import json
import logging
import uuid
from typing import Any

from video_forge.config import get_settings
from video_forge.core.enums import ModelRole, ProjectOutputFormat
from video_forge.core.schemas.project import (
    AudioPlan,
    CharacterBrief,
    EnvironmentBrief,
    ProjectBrief,
    ProjectCreate,
    StyleBrief,
)
from video_forge.core.schemas.story import ConceptCandidate
from video_forge.planning.scene_planner import ScenePlanner
from video_forge.providers.llm.base import LLMMessage
from video_forge.providers.llm.registry import get_llm_registry

logger = logging.getLogger(__name__)

OUTPUT_FORMAT_SHOTS: dict[ProjectOutputFormat, dict[str, Any]] = {
    ProjectOutputFormat.CLIP_10S: {"target_shots": 3, "target_duration": 10},
    ProjectOutputFormat.SHORT_20S: {"target_shots": 6, "target_duration": 20},
    ProjectOutputFormat.NARRATED_SHORT_30S: {"target_shots": 8, "target_duration": 30},
    ProjectOutputFormat.MULTI_SHOT_SCENE: {"target_shots": 10, "target_duration": 45},
    ProjectOutputFormat.MINI_EPISODE: {"target_shots": 20, "target_duration": 120},
    ProjectOutputFormat.LONG_FORM: {"target_shots": 60, "target_duration": 600},
}


class ProjectPlanner:
    def __init__(self):
        self.scene_planner = ScenePlanner()

    async def create_project(
        self, concept: ConceptCandidate, create_req: ProjectCreate
    ) -> ProjectBrief:
        project_id = str(uuid.uuid4())
        format_config = OUTPUT_FORMAT_SHOTS.get(
            create_req.output_format,
            OUTPUT_FORMAT_SHOTS[ProjectOutputFormat.SHORT_20S],
        )

        briefs = await self._generate_briefs(concept, format_config)
        style_brief = self._build_style_brief(briefs, concept)
        characters = self._build_characters(briefs, concept)
        environments = self._build_environments(briefs, concept)
        audio_plan = self._build_audio_plan(briefs, concept, create_req.output_format)

        scenes = await self.scene_planner.plan_scenes(
            concept=concept,
            style_brief=style_brief,
            characters=characters,
            environments=environments,
            format_config=format_config,
        )

        return ProjectBrief(
            project_id=project_id,
            title=concept.title,
            concept_id=concept.concept_id,
            logline=concept.logline,
            synopsis=concept.story_outline,
            output_format=create_req.output_format,
            style_brief=style_brief,
            characters=characters,
            environments=environments,
            scenes=scenes,
            audio_plan=audio_plan,
            performance_profile=create_req.performance_profile,
            continuity_mode=create_req.continuity_mode,
            series_potential=concept.episode_potential,
        )

    async def _generate_briefs(
        self, concept: ConceptCandidate, format_config: dict
    ) -> dict[str, Any]:
        registry = get_llm_registry()
        provider, settings = registry.get_provider_for_role(ModelRole.PLANNER)

        prompt = (
            f"Plan production briefs for this video concept:\n\n"
            f"Title: {concept.title}\n"
            f"Logline: {concept.logline}\n"
            f"Genre: {', '.join(concept.genre)}\n"
            f"Setting: {concept.setting}\n"
            f"Visual Style: {concept.visual_style}\n"
            f"Story Outline: {concept.story_outline}\n"
            f"Characters: {json.dumps(concept.main_characters)}\n\n"
            f"Target: {format_config['target_shots']} shots, ~{format_config['target_duration']}s total\n\n"
            "Generate JSON with:\n"
            "- style: {art_style, color_palette (list), line_weight, shading_style, prompt_prefix, negative_prompt_additions}\n"
            "- characters: [{name, description, appearance, personality, role_in_story, costume_notes}]\n"
            "- environments: [{name, description, visual_style, lighting, time_of_day}]\n"
            "- narration_script (short narration for the entire piece)\n"
        )

        response = await provider.generate(
            [LLMMessage(role="user", content=prompt)],
            settings,
            system_prompt="You are a video production planner. Return valid JSON.",
        )

        try:
            return json.loads(response.content)
        except json.JSONDecodeError:
            return {"style": {}, "characters": concept.main_characters, "environments": []}

    def _build_style_brief(self, briefs: dict, concept: ConceptCandidate) -> StyleBrief:
        style_data = briefs.get("style", {})
        return StyleBrief(
            name=f"{concept.title} Style",
            description=concept.visual_style,
            art_style=style_data.get("art_style", concept.visual_style),
            color_palette=style_data.get("color_palette", []),
            line_weight=style_data.get("line_weight", "medium"),
            shading_style=style_data.get("shading_style", "cinematic lighting"),
            prompt_prefix=style_data.get("prompt_prefix", "cinematic, best quality, photorealistic"),
            negative_prompt_additions=style_data.get(
                "negative_prompt_additions",
                "low quality, blurry, deformed, bad anatomy, worst quality",
            ),
        )

    def _build_characters(
        self, briefs: dict, concept: ConceptCandidate
    ) -> list[CharacterBrief]:
        chars_data = briefs.get("characters", concept.main_characters)
        characters: list[CharacterBrief] = []
        for c in chars_data:
            characters.append(CharacterBrief(
                name=c.get("name", "Unknown"),
                description=c.get("description", ""),
                appearance=c.get("appearance", ""),
                personality=c.get("personality", ""),
                role_in_story=c.get("role_in_story", c.get("role", "")),
                costume_notes=c.get("costume_notes", ""),
            ))
        return characters

    def _build_environments(
        self, briefs: dict, concept: ConceptCandidate
    ) -> list[EnvironmentBrief]:
        envs_data = briefs.get("environments", [])
        if not envs_data:
            return [EnvironmentBrief(
                name=concept.setting or "Main Setting",
                description=concept.setting,
                visual_style=concept.visual_style,
            )]
        return [
            EnvironmentBrief(
                name=e.get("name", ""),
                description=e.get("description", ""),
                visual_style=e.get("visual_style", ""),
                lighting=e.get("lighting", ""),
                time_of_day=e.get("time_of_day", ""),
            )
            for e in envs_data
        ]

    def _build_audio_plan(
        self, briefs: dict, concept: ConceptCandidate, output_format: ProjectOutputFormat
    ) -> AudioPlan:
        narration = briefs.get("narration_script", "")
        return AudioPlan(
            narration_script=narration,
            voice_assignments={c.get("name", ""): "default" for c in concept.main_characters},
        )

    async def create_brief(
        self,
        concept: ConceptCandidate,
        *,
        project_name: str | None = None,
    ) -> ProjectBrief:
        """Build a full production brief from a concept (used by job handlers and CLI)."""
        create_req = ProjectCreate(
            title=project_name or concept.title,
            concept_id=concept.concept_id or None,
        )
        return await self.create_project(concept, create_req)
