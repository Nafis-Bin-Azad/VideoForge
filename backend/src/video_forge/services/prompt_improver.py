from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from enum import Enum

from video_forge.core.enums import ModelRole
from video_forge.providers.llm.base import LLMMessage

logger = logging.getLogger(__name__)


class ImprovementMode(str, Enum):
    MANUAL = "manual"
    ASSISTED = "assisted"
    AUTOMATIC = "automatic"


@dataclass
class ImprovementResult:
    original: str
    improved: str
    changes: list[dict] = field(default_factory=list)
    score_before: float = 0.0
    score_after: float = 0.0
    mode: str = "assisted"
    auto_approved: bool = False

    def to_dict(self) -> dict:
        return {
            "original": self.original,
            "improved": self.improved,
            "changes": self.changes,
            "score_before": self.score_before,
            "score_after": self.score_after,
            "mode": self.mode,
            "auto_approved": self.auto_approved,
        }


REVIEW_SYSTEM_PROMPT = """You are an expert video production prompt engineer specializing in \
LTX-2.3 AI video generation. Your job is to analyze text that will be fed directly to \
the LTX-2.3 video model and suggest improvements.

<output_contract>
- Return ONLY valid JSON matching the schema below. No extra text.
- Every score must be an integer 1-10 with meaningful differentiation.
- Weaknesses and suggestions must be specific and actionable.
</output_contract>

LTX-2.3 PROMPTING REQUIREMENTS:
- Prompts should be flowing paragraphs in present tense, NOT comma-separated tags
- Must cover 6 elements: shot type, scene setting, action, character, camera movement, audio
- Aim for 4-8 descriptive sentences per prompt
- Express emotions through physical cues (clenched jaw, glistening eyes) not labels (sad, angry)
- Include temporal flow in actions (slowly, gradually, suddenly, over two seconds)
- Camera movement must use cinematography terms: dolly-in, tracking, pan, tilt, push-in, \
  pull-back, jib-up, crane, rack focus, handheld, static
- Describe how subjects appear AFTER camera movement to help the model complete the motion
- Include ambient audio, sound effects, and voice delivery style
- Avoid quality tags like 'masterpiece', '8k' — LTX uses Gemma 3 where these add no value
- Avoid overloaded scenes (too many characters or simultaneous actions)
- Avoid conflicting lighting descriptions

SHOT TYPE AWARENESS:
The system supports 17 shot types. When reviewing, verify the prompt matches its intended \
shot type's visual language:
- establishing: wide, environment focus, slow camera movement
- medium_two_shot: waist-up, two characters, spatial relationship
- dialogue_closeup: tight on face, mouth movement, expression detail
- over_shoulder: foreground blur, speaker in focus, depth
- reaction: quick cut, eyes and micro-expressions, held tight
- insert: macro detail, extreme shallow depth of field, object focus
- action_wide: full body, dynamic motion, motion blur, low angle
- transition: atmospheric, mood shift, gentle camera pull
- emotional_closeup: extreme close-up, eyes focal, stillness
- tracking_run: alongside movement, motion parallax, streaking background
- dramatic_zoom: rapid zoom, background compression, impact moment
- speed_line: radial blur, character sharp center, streaked environment
- pan_across: horizontal sweep, environment reveal, steady movement
- aerial: overhead/bird-eye, geometry, scale
- character_intro: low-angle tilt-up reveal, rim lighting, dramatic entrance
- power_up: energy effects, particles rising, hair lifting, ground cracking
- silhouette: backlit, dark outline, form and posture communicate mood

Evaluate the input on these criteria (score each 1-10):
1. hook_strength: Does it grab attention immediately with a specific visual?
2. emotional_clarity: Are emotions expressed through visible physical cues, not labels?
3. visual_potential: Does it describe concrete visual elements (lighting direction, \
   color temperature, textures, atmospheric effects, depth layers)?
4. scene_readability: Is the scene description unambiguous with clear spatial arrangement?
5. prompt_specificity: Does it describe motion with temporal flow, camera movement \
   with direction, and audio cues for video generation?
6. continuity_cues: Does it include visual continuity hints (character appearance, \
   consistent setting, outfit details)?
7. ltx_compatibility: Is it a flowing paragraph with temporal verbs and all 6 LTX \
   elements? Does it match its shot type's expected visual language?
8. cinematography_quality: Does it use professional camera terms (dolly, tracking, \
   rack focus) and describe post-movement framing?

Respond with valid JSON:
{
  "scores": {"hook_strength": N, "emotional_clarity": N, "visual_potential": N, "scene_readability": N, "prompt_specificity": N, "continuity_cues": N, "ltx_compatibility": N, "cinematography_quality": N},
  "overall_score": N,
  "needs_improvement": true/false,
  "weaknesses": ["list of specific weaknesses"],
  "suggestions": ["list of specific improvement suggestions"]
}"""

REWRITE_SYSTEM_PROMPT = """You are an expert LTX-2.3 video generation prompt engineer.
You will receive an original text and a list of improvement suggestions.
Rewrite the text as a flowing paragraph optimized for LTX-2.3 video generation.

<output_contract>
- Return ONLY valid JSON matching the schema below. No extra text.
- The improved_text must be a single flowing paragraph of 4-8 sentences.
- Every change must be documented in changes_made.
</output_contract>

REWRITE RULES (LTX-2.3 native format):
- Write as a single flowing paragraph in present tense
- Structure around 6 elements: shot type, scene setting, action, character, camera, audio
- Use 4-8 descriptive sentences — match detail to shot scale
- Replace emotional labels with physical cues (trembling lip, widened eyes, clenched fist)
- Add temporal flow to all actions (slowly, gradually, quickly, over two seconds)
- Include specific camera movement using cinematography terms:
  dolly-in, dolly-out, tracking left/right, pan across, tilt up/down,
  push-in, pull-back, jib-up, crane down, rack focus, handheld, static
- IMPORTANT: describe how subjects appear AFTER camera movement completes
- Include ambient audio, sound effects, and voice delivery style (LTX generates audio)
- Remove quality tags (masterpiece, 8k, best quality) — they have no effect on LTX
- Remove tag-style comma lists and convert to natural flowing sentences
- Ensure visual specificity: lighting direction and color temperature, color palette,
  surface textures, atmospheric effects (fog, dust, rain, particles)
- Include film characteristics where appropriate: depth of field, motion blur, film grain
- For dynamic shot types, include their signature elements:
  * tracking_run: motion parallax, streaking background, hair/clothing streaming
  * dramatic_zoom: rapid background compression, impact moment
  * speed_line: radial blur from center, character sharp at core
  * character_intro: low-angle tilt-up, rim lighting, gradual reveal
  * power_up: rising particles, hair lifting, ground reaction, energy glow
  * silhouette: backlit form, dark outline, mood through posture alone

Respond with valid JSON:
{
  "improved_text": "the rewritten flowing paragraph, 4-8 sentences",
  "changes_made": [
    {"type": "category", "description": "what was changed and why"}
  ]
}"""


class PromptImprover:
    """Reviews and improves story prompts, scripts, and scene descriptions."""

    def __init__(self, mode: ImprovementMode = ImprovementMode.ASSISTED):
        self.mode = mode

    async def review(self, text: str) -> dict:
        from video_forge.providers.llm.registry import get_llm_registry
        registry = get_llm_registry()
        provider, settings = registry.get_provider_for_role(ModelRole.CRITIC)

        messages = [LLMMessage(role="user", content=f"Review this video production text:\n\n{text}")]
        response = await provider.generate(messages, settings, system_prompt=REVIEW_SYSTEM_PROMPT)

        try:
            result = json.loads(response.content.strip())
        except json.JSONDecodeError:
            logger.warning("Review response was not valid JSON — using fallback scores")
            result = {
                "scores": {},
                "overall_score": 5.0,
                "needs_improvement": True,
                "weaknesses": ["Could not parse review response"],
                "suggestions": ["Manual review recommended"],
            }
        return result

    async def improve(self, text: str, input_type: str = "prompt") -> ImprovementResult:
        review = await self.review(text)

        score_before = review.get("overall_score", 5.0)
        needs_improvement = review.get("needs_improvement", True)

        if not needs_improvement:
            return ImprovementResult(
                original=text,
                improved=text,
                score_before=score_before,
                score_after=score_before,
                mode=self.mode.value,
                auto_approved=True,
            )

        from video_forge.providers.llm.registry import get_llm_registry
        registry = get_llm_registry()
        provider, settings = registry.get_provider_for_role(ModelRole.WRITER)

        suggestions = review.get("suggestions", [])
        weaknesses = review.get("weaknesses", [])

        rewrite_prompt = (
            f"Input type: {input_type}\n\n"
            f"Original text:\n{text}\n\n"
            f"Weaknesses identified:\n" + "\n".join(f"- {w}" for w in weaknesses) + "\n\n"
            f"Improvement suggestions:\n" + "\n".join(f"- {s}" for s in suggestions)
        )

        messages = [LLMMessage(role="user", content=rewrite_prompt)]
        response = await provider.generate(messages, settings, system_prompt=REWRITE_SYSTEM_PROMPT)

        try:
            rewrite_data = json.loads(response.content.strip())
            improved_text = rewrite_data.get("improved_text", text)
            changes = rewrite_data.get("changes_made", [])
        except json.JSONDecodeError:
            logger.warning("Rewrite response was not valid JSON — using raw text as improvement")
            improved_text = response.content.strip()
            changes = [{"type": "rewrite", "description": "Full rewrite applied"}]

        re_review = await self.review(improved_text)
        score_after = re_review.get("overall_score", score_before)

        auto_approved = self.mode == ImprovementMode.AUTOMATIC and score_after > score_before

        return ImprovementResult(
            original=text,
            improved=improved_text,
            changes=changes,
            score_before=score_before,
            score_after=score_after,
            mode=self.mode.value,
            auto_approved=auto_approved,
        )

    async def improve_shot_prompts(self, shots: list[dict]) -> list[dict]:
        improved_shots = []
        for shot in shots:
            prompt = shot.get("prompt", "")
            if not prompt:
                improved_shots.append(shot)
                continue

            result = await self.improve(prompt, input_type="shot_prompt")
            updated = dict(shot)

            if self.mode == ImprovementMode.AUTOMATIC and result.auto_approved:
                updated["prompt"] = result.improved
                updated["_prompt_original"] = result.original
                updated["_prompt_improvement"] = result.to_dict()
            elif self.mode == ImprovementMode.ASSISTED:
                updated["_prompt_suggestion"] = result.to_dict()
            else:
                updated["_prompt_review"] = result.to_dict()

            improved_shots.append(updated)

        return improved_shots


def get_prompt_improver() -> PromptImprover:
    from video_forge.config import get_settings
    s = get_settings()
    try:
        mode = ImprovementMode(s.prompt_improvement_mode)
    except ValueError:
        mode = ImprovementMode.ASSISTED
    return PromptImprover(mode=mode)
