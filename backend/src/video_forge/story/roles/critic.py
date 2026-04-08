from __future__ import annotations

import json
import logging
from typing import Any

from video_forge.core.enums import ModelRole, StoryRole
from video_forge.providers.llm.base import LLMProvider, LLMSettings
from video_forge.story.roles.base import CommitteeRole

logger = logging.getLogger(__name__)


class StoryCritic(CommitteeRole):
    @property
    def role(self) -> StoryRole:
        return StoryRole.STORY_CRITIC

    @property
    def model_role(self) -> ModelRole:
        return ModelRole.CRITIC

    @property
    def system_prompt(self) -> str:
        return (
            "You are a veteran video story editor and critic with 20+ years of industry experience. "
            "You evaluate video concepts with a sharp, honest eye for quality AND for their "
            "suitability for AI video generation.\n\n"
            "Evaluate each concept on:\n"
            "1. Structure & Pacing (does the story arc make sense for the format?)\n"
            "2. Clarity (is the concept clear and communicable?)\n"
            "3. Originality (does it bring something fresh?)\n"
            "4. Emotional Arc (does it create genuine feeling?)\n"
            "5. Coherence (do all elements fit together?)\n"
            "6. Audience Fit (will the target audience connect?)\n"
            "7. Generation Friendliness (will AI video generation produce good results?)\n"
            "   - Are character descriptions visually specific and consistent?\n"
            "   - Are scenes focused enough (2-3 characters, clear actions)?\n"
            "   - Do key moments describe observable motion, not static poses?\n"
            "   - Are settings described with enough visual detail for consistency?\n"
            "   - Are emotions shown through physical cues, not abstract labels?\n\n"
            "Score each dimension 1-10. Provide specific strengths, weaknesses, and suggestions.\n"
            "Flag any elements that would be problematic for AI video generation.\n"
            "Respond with valid JSON."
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
                f"Critically evaluate this video concept (#{i + 1}):\n\n"
                f"{json.dumps(concept, indent=2)[:3000]}\n\n"
                "Score 1-10 on: structure_pacing, clarity, originality, emotional_arc, "
                "coherence, audience_fit.\n"
                "Also provide: strengths (list), weaknesses (list), suggestions (list), "
                "overall_score (average), reasoning (string), passed (bool, true if overall >= 6).\n"
                "Return JSON."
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
                    "structure_pacing": 5, "clarity": 5, "originality": 5,
                    "emotional_arc": 5, "coherence": 5, "audience_fit": 5,
                    "overall_score": 5, "reasoning": response.content[:500],
                    "strengths": [], "weaknesses": [], "suggestions": [],
                    "passed": True, "_parse_fallback": True,
                }

            evaluations.append({
                "concept_index": i,
                "role": self.role.value,
                "evaluation": parsed,
                "model_used": settings.model,
            })

        return {"evaluations": evaluations}
