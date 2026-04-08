from __future__ import annotations

import json
import logging
from typing import Any

from video_forge.core.enums import ModelRole, StoryRole
from video_forge.providers.llm.base import LLMProvider, LLMSettings
from video_forge.story.roles.base import CommitteeRole

logger = logging.getLogger(__name__)


class AudienceJudge(CommitteeRole):
    @property
    def role(self) -> StoryRole:
        return StoryRole.AUDIENCE_JUDGE

    @property
    def model_role(self) -> ModelRole:
        return ModelRole.JUDGE

    @property
    def system_prompt(self) -> str:
        return (
            "You are an expert audience analyst and content strategist for video entertainment. "
            "You evaluate concepts based on what real audiences want to watch, share, and return to.\n\n"
            "Evaluate each concept on:\n"
            "1. Compelling Hook (does it grab in 3 seconds?)\n"
            "2. Emotional Payoff (does it deliver a feeling?)\n"
            "3. Strong Characters (are they memorable?)\n"
            "4. Conflict/Tension (is there compelling stakes?)\n"
            "5. Novelty (is this fresh for current audiences?)\n"
            "6. Visual Moments (are there iconic image/scene opportunities?)\n"
            "7. Thumbnail/Title Potential (would you click this?)\n"
            "8. Repeat-Watch Potential (would viewers rewatch?)\n"
            "9. Short-Form Retention (can it hold attention in 10-30s?)\n"
            "10. Episode Expansion (could this become a series?)\n\n"
            "Score each 1-10. Respond with valid JSON."
        )

    async def evaluate(
        self,
        input_data: dict[str, Any],
        provider: LLMProvider,
        settings: LLMSettings,
    ) -> dict[str, Any]:
        concepts = input_data.get("concepts", [])
        evaluations = []

        for i, concept in enumerate(concepts):
            prompt = (
                f"Evaluate this video concept for audience appeal (#{i + 1}):\n\n"
                f"{json.dumps(concept, indent=2)[:3000]}\n\n"
                "Score 1-10 on: compelling_hook, emotional_payoff, strong_characters, "
                "conflict_tension, novelty, visual_moments, thumbnail_title_potential, "
                "repeat_watch_potential, short_form_retention, episode_expansion.\n"
                "Also provide: overall_score, reasoning, strengths (list), weaknesses (list), "
                "target_audience (string), viral_potential (1-10).\nReturn JSON."
            )

            response = await provider.generate(
                self._build_messages(prompt),
                settings,
                system_prompt=self.system_prompt,
            )

            try:
                parsed = json.loads(response.content)
            except json.JSONDecodeError:
                parsed = {
                    "compelling_hook": 5, "emotional_payoff": 5, "strong_characters": 5,
                    "conflict_tension": 5, "novelty": 5, "visual_moments": 5,
                    "thumbnail_title_potential": 5, "repeat_watch_potential": 5,
                    "short_form_retention": 5, "episode_expansion": 5,
                    "overall_score": 5, "reasoning": response.content[:500],
                    "strengths": [], "weaknesses": [],
                }

            evaluations.append({
                "concept_index": i,
                "role": self.role.value,
                "evaluation": parsed,
                "model_used": settings.model,
            })

        return {"evaluations": evaluations}
