from __future__ import annotations

import json
import logging
from typing import Any

from video_forge.core.enums import ModelRole, StoryRole
from video_forge.providers.llm.base import LLMProvider, LLMSettings
from video_forge.story.roles.base import CommitteeRole

logger = logging.getLogger(__name__)


class FinalSelector(CommitteeRole):
    @property
    def role(self) -> StoryRole:
        return StoryRole.FINAL_SELECTOR

    @property
    def model_role(self) -> ModelRole:
        return ModelRole.JUDGE

    @property
    def system_prompt(self) -> str:
        return (
            "You are the executive producer making the final selection for an video production. "
            "You have received evaluations from a story critic, audience appeal judge, and "
            "production feasibility judge. Your job is to select the BEST concept to produce.\n\n"
            "Consider all scores holistically. Weight factors:\n"
            "- Audience appeal (highest priority for content creation)\n"
            "- Story quality (must be coherent and compelling)\n"
            "- Production feasibility (must be achievable with current tools)\n"
            "- Trend relevance (timely content performs better)\n"
            "- Visual impact (video is a visual medium)\n\n"
            "Select one winner and explain why clearly. Respond with valid JSON."
        )

    async def evaluate(
        self,
        input_data: dict[str, Any],
        provider: LLMProvider,
        settings: LLMSettings,
    ) -> dict[str, Any]:
        concepts = input_data.get("concepts", [])
        all_evaluations = input_data.get("all_evaluations", {})

        summary = "CONCEPTS AND THEIR EVALUATIONS:\n\n"
        for i, concept in enumerate(concepts):
            title = concept.get("title", f"Concept {i + 1}")
            summary += f"--- CONCEPT {i + 1}: {title} ---\n"
            summary += f"Logline: {concept.get('logline', 'N/A')}\n"
            summary += f"Genre: {concept.get('genre', [])}\n\n"

            for eval_type, evals in all_evaluations.items():
                matching = [e for e in evals if e.get("concept_index") == i]
                for ev in matching:
                    role = ev.get("role", eval_type)
                    scores = ev.get("evaluation", {})
                    overall = scores.get("overall_score", scores.get("overall_feasibility", "N/A"))
                    summary += f"  [{role}] Overall: {overall}\n"
                    reasoning = scores.get("reasoning", "")
                    if reasoning:
                        summary += f"    Reasoning: {reasoning[:200]}\n"
            summary += "\n"

        prompt = (
            f"Based on these evaluations, select the best concept:\n\n{summary}\n\n"
            "Return JSON with:\n"
            "- selected_index (int, 0-based)\n"
            "- selected_title (string)\n"
            "- reasoning (string, 2-3 paragraphs)\n"
            "- final_scores: {hook_strength, emotional_resonance, originality, "
            "trend_relevance, story_coherence, visual_potential, video_fit, "
            "short_form_appeal, long_form_expansion_potential, production_complexity, "
            "continuity_difficulty, monetizable_potential, audience_growth_potential, "
            "risk_sensitivity} (all 0-10 floats)\n"
            "- runner_up_index (int)\n"
            "- runner_up_reasoning (string)"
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
                "selected_index": 0,
                "selected_title": concepts[0].get("title", "Unknown") if concepts else "Unknown",
                "reasoning": response.content[:500],
                "final_scores": {},
                "runner_up_index": 1 if len(concepts) > 1 else 0,
                "runner_up_reasoning": "",
            }

        return {
            "selection": parsed,
            "model_used": settings.model,
        }
