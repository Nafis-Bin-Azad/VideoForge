from __future__ import annotations

import json
import logging
from typing import Any

from video_forge.core.enums import ModelRole, StoryRole
from video_forge.core.schemas.story import InsightBrief
from video_forge.providers.llm.base import LLMProvider, LLMSettings
from video_forge.story.roles.base import CommitteeRole

logger = logging.getLogger(__name__)


class ResearchSynthesizer(CommitteeRole):
    @property
    def role(self) -> StoryRole:
        return StoryRole.RESEARCH_SYNTHESIZER

    @property
    def model_role(self) -> ModelRole:
        return ModelRole.SUMMARIZER

    @property
    def system_prompt(self) -> str:
        return (
            "You are a research synthesizer for an AI video content studio that produces "
            "AI-generated AI video. Your job is to take raw trend research data and "
            "distill it into a clean, actionable insight brief that a creative writer can "
            "use to generate video concepts optimized for video generation.\n\n"
            "Focus on:\n"
            "- Key themes with strong visual storytelling potential\n"
            "- Emotional hooks that can be expressed through character body language and "
            "  facial expressions (not abstract concepts)\n"
            "- Visual opportunities: specific settings, lighting conditions, color palettes, "
            "  and atmospheric effects that would look striking in generated video\n"
            "- Motion opportunities: action types, character interactions, and environmental "
            "  effects that translate well to AI video animation\n"
            "- Target audience and suggested genres\n"
            "- Any visual trends in video (popular art styles, camera techniques, effects)\n\n"
            "Be specific about what makes each topic compelling for AI video, not just static art.\n"
            "Respond with valid JSON matching the schema provided."
        )

    async def evaluate(
        self,
        input_data: dict[str, Any],
        provider: LLMProvider,
        settings: LLMSettings,
    ) -> dict[str, Any]:
        clusters = input_data.get("clusters", [])
        insights = input_data.get("insights", [])

        context = "TREND CLUSTERS:\n"
        for c in clusters[:10]:
            topic = c.get("canonical_topic", c) if isinstance(c, dict) else str(c)
            context += f"- {topic}\n"

        if insights:
            context += "\nINSIGHTS:\n"
            for ins in insights[:5]:
                text = ins.get("why_people_care", "") if isinstance(ins, dict) else str(ins)
                context += f"- {text[:300]}\n"

        prompt = (
            f"Synthesize these trends into an insight brief for video creation:\n\n{context}\n\n"
            "Return JSON with: summary, key_themes (list), emotional_hooks (list), "
            "visual_opportunities (list), audience_profile (string), constraints (list), "
            "suggested_genres (list), recommended_tone (string)."
        )

        response = await provider.generate(
            self._build_messages(prompt),
            settings,
            system_prompt=self.system_prompt,
        )

        try:
            parsed = json.loads(response.content)
            return {"insight_brief": parsed, "model_used": settings.model}
        except json.JSONDecodeError:
            return {
                "insight_brief": {
                    "summary": response.content[:500],
                    "key_themes": [],
                    "emotional_hooks": [],
                    "visual_opportunities": [],
                    "audience_profile": "",
                    "constraints": [],
                    "suggested_genres": ["action", "drama"],
                    "recommended_tone": "epic",
                },
                "model_used": settings.model,
                "_parse_fallback": True,
            }
