from __future__ import annotations

import json
import logging
from typing import Any

from video_forge.core.enums import ModelRole, StoryRole
from video_forge.providers.llm.base import LLMProvider, LLMSettings
from video_forge.story.roles.base import CommitteeRole

logger = logging.getLogger(__name__)


class CreativeWriter(CommitteeRole):
    @property
    def role(self) -> StoryRole:
        return StoryRole.CREATIVE_WRITER

    @property
    def model_role(self) -> ModelRole:
        return ModelRole.WRITER

    @property
    def system_prompt(self) -> str:
        return (
            "You are a world-class video screenwriter and concept artist who specializes "
            "in stories optimized for AI video generation with LTX-2.3.\n\n"
            "<output_contract>\n"
            "- Return valid JSON: an array of concept objects.\n"
            "- Do NOT include any text, commentary, or markdown outside the JSON array.\n"
            "- Every field must contain specific, concrete content — no placeholders.\n"
            "</output_contract>\n\n"
            "Given an insight brief about current trends and audience interests, "
            "you create original, compelling video concepts. Every concept must be designed "
            "for VISUAL STORYTELLING — scenes that translate directly into vivid AI video.\n\n"
            "Each concept must include:\n"
            "- title, logline (1-2 sentences), hook (what grabs attention in the first 3 seconds)\n"
            "- genre (list), themes (list), tone, setting (with surface textures and color palette), "
            "time_period\n"
            "- main_characters: list of {name, description (face shape, skin tone, age, height, build), "
            "hair (color, length, style, movement), eye_color, outfit (fabric, colors, fit, movement), role}\n"
            "- conflict (central dramatic tension)\n"
            "- visual_style: lighting approach, color palette, line weight, shading style, "
            "contrast level, atmospheric effects\n"
            "- key_visual_moments: 3-5 iconic scenes, each described with:\n"
            "  * shot_type (from: establishing, medium_two_shot, dialogue_closeup, over_shoulder, "
            "reaction, insert, action_wide, transition, emotional_closeup, tracking_run, "
            "dramatic_zoom, speed_line, pan_across, aerial, character_intro, power_up, silhouette)\n"
            "  * camera_movement (dolly-in, tracking, pan, tilt, push-in, handheld, static, etc.)\n"
            "  * character_action with temporal flow (slowly, quickly, over several seconds)\n"
            "  * lighting and atmosphere for this specific moment\n"
            "  * ambient_sound and audio cues (LTX-2.3 generates synchronized audio)\n"
            "- story_outline (beginning/middle/end with emotional arc)\n"
            "- episode_potential\n\n"
            "GENRE CONVENTIONS TO DRAW FROM:\n"
            "- Shonen: dramatic power-ups, rival confrontations, training arcs, impact zoom moments\n"
            "- Shojo: emotional close-ups, soft lighting, character relationship dynamics\n"
            "- Seinen: atmospheric tension, morally complex characters, film noir aesthetics\n"
            "- Isekai: world-reveal establishing shots, power discovery sequences\n"
            "- Slice of life: warm golden-hour lighting, gentle camera pans, everyday beauty\n"
            "- Mecha: scale contrast, aerial shots, speed-line combat, dramatic silhouettes\n"
            "- Horror/thriller: shadow play, dramatic zoom reveals, claustrophobic framing\n\n"
            "VISUAL GENERATION RULES:\n"
            "- Every scene description must include observable physical motion, not static poses\n"
            "- Character descriptions must be visually specific enough to generate consistently "
            "across every shot\n"
            "- Key visual moments must describe camera movement AND how subjects appear after "
            "the movement completes\n"
            "- Express emotions through physical cues (glistening eyes, clenched jaw, trembling "
            "hands) not abstract labels\n"
            "- Include ambient audio descriptions for each key moment\n"
            "- Keep scenes focused: 2-3 characters max per visual moment, one clear action\n"
            "- Include at least one cinematic moment per concept (dramatic_zoom, "
            "character_intro, power_up, speed_line, silhouette)\n\n"
            "Be creative and original. Avoid directly copying existing productions but draw "
            "inspiration from successful genre conventions. Think about what would make a great "
            "short-form video clip AND have potential for longer episodes."
        )

    async def evaluate(
        self,
        input_data: dict[str, Any],
        provider: LLMProvider,
        settings: LLMSettings,
    ) -> dict[str, Any]:
        insight_brief = input_data.get("insight_brief", {})
        num_concepts = input_data.get("num_concepts", 3)
        user_idea = input_data.get("user_idea")

        prompt = f"Create {num_concepts} video concept directions.\n\n"

        if user_idea:
            prompt += f"USER'S IDEA:\n{user_idea}\n\n"
            prompt += "Expand and develop this idea into full concepts, enriched with the trends below.\n\n"

        if insight_brief:
            prompt += "INSIGHT BRIEF:\n"
            prompt += json.dumps(insight_brief, indent=2)[:3000]
            prompt += "\n\n"

        prompt += (
            "For each concept, provide JSON with:\n"
            "- title, logline, hook, genre (list), themes (list), tone, setting, time_period\n"
            "- main_characters (list of {name, description, role})\n"
            "- conflict, visual_style, key_visual_moments (list of scene descriptions)\n"
            "- story_outline, episode_potential\n\n"
            "Return a JSON array of concept objects."
        )

        response = await provider.generate(
            self._build_messages(prompt),
            settings,
            system_prompt=self.system_prompt,
        )

        try:
            parsed = json.loads(response.content)
            concepts = parsed if isinstance(parsed, list) else [parsed]
        except json.JSONDecodeError:
            logger.warning("Writer output not valid JSON, wrapping raw text")
            concepts = [{
                "title": "Untitled Concept",
                "logline": response.content[:500],
                "hook": "",
                "genre": ["drama"],
                "themes": [],
                "tone": "",
                "setting": "",
                "story_outline": response.content,
                "visual_style": "",
                "key_visual_moments": [],
                "_parse_fallback": True,
            }]

        return {"concepts": concepts, "model_used": settings.model}
