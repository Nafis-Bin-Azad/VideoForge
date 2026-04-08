from __future__ import annotations

import json
import logging
from typing import Any

from video_forge.core.enums import ModelRole, StoryRole
from video_forge.providers.llm.base import LLMProvider, LLMSettings
from video_forge.story.roles.base import CommitteeRole

logger = logging.getLogger(__name__)


class FeasibilityJudge(CommitteeRole):
    @property
    def role(self) -> StoryRole:
        return StoryRole.FEASIBILITY_JUDGE

    @property
    def model_role(self) -> ModelRole:
        return ModelRole.JUDGE

    @property
    def system_prompt(self) -> str:
        return (
            "You are a production feasibility analyst for an AI-powered video studio. "
            "The studio uses Wan2GP for local generation, with Z-Image for continuity-aware stills "
            "and LTX-2.3 for image-to-video animation.\n\n"
            "Hardware: RTX 5080 (16GB VRAM), 64GB system RAM.\n\n"
            "Evaluate whether each concept is REALISTIC to produce with:\n"
            "1. Character Consistency (can AI maintain characters across shots?)\n"
            "2. Environment Complexity (are settings too varied/complex?)\n"
            "3. Action Feasibility (can AI video handle the required motion?)\n"
            "4. Visual Effects Complexity (special effects, magic, transformations)\n"
            "5. Number of Unique Characters (more = harder to maintain)\n"
            "6. Costume/Prop Complexity (intricate designs are harder)\n"
            "7. Shot Count Estimate (how many shots needed for a short?)\n"
            "8. LoRA Training Needed (will custom LoRAs be required?)\n"
            "9. Estimated Render Time (rough hours for a 30s short)\n"
            "10. Overall Feasibility Score\n\n"
            "Score each 1-10 where 10 = very feasible. Respond with valid JSON."
        )

    async def evaluate(
        self,
        input_data: dict[str, Any],
        provider: LLMProvider,
        settings: LLMSettings,
    ) -> dict[str, Any]:
        concepts = input_data.get("concepts", [])
        hw_profile = input_data.get("hardware_profile", "RTX 5080 16GB VRAM")
        evaluations = []

        for i, concept in enumerate(concepts):
            prompt = (
                f"Evaluate production feasibility for concept #{i + 1}:\n\n"
                f"{json.dumps(concept, indent=2)[:3000]}\n\n"
                f"Target hardware: {hw_profile}\n\n"
                "Score 1-10 (10=very feasible) on: character_consistency, "
                "environment_complexity, action_feasibility, vfx_complexity, "
                "unique_character_count_feasibility, costume_prop_complexity, "
                "estimated_shot_count (integer), lora_training_needed (bool), "
                "estimated_render_hours (float), overall_feasibility.\n"
                "Also provide: production_risks (list), recommendations (list), "
                "suggested_simplifications (list).\nReturn JSON."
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
                    "character_consistency": 5, "environment_complexity": 5,
                    "action_feasibility": 5, "vfx_complexity": 5,
                    "unique_character_count_feasibility": 5,
                    "costume_prop_complexity": 5, "estimated_shot_count": 8,
                    "lora_training_needed": False, "estimated_render_hours": 2.0,
                    "overall_feasibility": 5,
                    "production_risks": [], "recommendations": [],
                    "suggested_simplifications": [],
                    "reasoning": response.content[:500],
                }

            evaluations.append({
                "concept_index": i,
                "role": self.role.value,
                "evaluation": parsed,
                "model_used": settings.model,
            })

        return {"evaluations": evaluations}
