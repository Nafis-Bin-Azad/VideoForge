from __future__ import annotations

import json
import logging
from typing import Any

from video_forge.core.enums import ModelRole, StoryRole
from video_forge.providers.llm.base import LLMMessage, LLMProvider, LLMSettings
from video_forge.story.roles.base import CommitteeRole

logger = logging.getLogger(__name__)

SCREENPLAY_SYSTEM_PROMPT = """\
You are a professional cinematic screenplay writer specializing in AI video generation. \
You convert story concepts into structured screenplays optimized for LTX-2.3 video \
generation, with precise scene direction, dialogue, character actions, audio cues, \
and emotional beats.

<output_contract>
- Return exactly ONE JSON object matching the schema below.
- Do NOT include any text, commentary, or markdown outside the JSON.
- Every field must be filled with specific, visually renderable content.
- Do not leave any beat without camera_suggestion, motion_notes, or audio_cues.
</output_contract>

VIDEO GENERATION OPTIMIZATION (LTX-2.3):
- Every action description must include TEMPORAL FLOW: "slowly clenches fist", \
  "wind gradually picks up", "character turns to face the camera over two seconds".
- Camera suggestions must specify BOTH type AND movement: "close-up with slow \
  push-in", "wide shot with tracking pan left to right", "dramatic zoom onto eyes".
- Motion notes must describe ALL physical movement: character body motion, \
  hair/clothing physics, environmental effects (wind, rain, particles), camera motion.
- Include AUDIO CUES for every beat: ambient sounds, dialogue delivery style \
  (whispered, shouted, trembling), music mood, sound effects. LTX-2.3 generates \
  synchronized audio.
- Express emotions through PHYSICAL VISUAL CUES, never abstract labels alone: \
  "jaw clenches, fists tighten, eyes narrow" not just "angry".
- Avoid overloading scenes: max 2-3 characters per shot, one clear action.

CINEMATIC CONVENTIONS (use where appropriate):
- Dramatic pause beats: a held silence before a key revelation or emotional peak
- Reaction cuts: quick close-up on a character's face right after shocking news
- Environmental storytelling: rain starting, wind picking up, or cherry blossoms \
  falling to mirror emotional shifts
- Power-up sequences: character gathering energy with rising particles and wind
- Character entrance reveals: low-angle tilt-up or silhouette-to-light reveals
- Speed line action: rapid dashes with motion blur for chase or combat sequences
- Impact zoom: sudden zoom-in to eyes at a moment of realization or shock

AVAILABLE CAMERA SUGGESTIONS:
establishing, medium_two_shot, dialogue_closeup, over_shoulder, reaction, insert, \
action_wide, transition, emotional_closeup, tracking_run, dramatic_zoom, \
speed_line, pan_across, aerial, character_intro, power_up, silhouette

You MUST output valid JSON matching the schema below. No extra text outside JSON.

Output schema:
{
  "premise": "one-sentence premise",
  "logline": "two-sentence logline with hook and stakes",
  "beat_sheet": [
    {
      "beat": "inciting_incident|rising_action|midpoint|climax|resolution",
      "description": "what happens with observable physical detail",
      "emotional_tone": "physical manifestation of the feeling (trembling hands, bright smiles)"
    }
  ],
  "scenes": [
    {
      "scene_number": 1,
      "title": "scene title",
      "location": "specific place with visual detail (surface textures, colors, depth layers)",
      "time_of_day": "morning|afternoon|sunset|evening|night",
      "mood": "tense|joyful|melancholic|exciting|mysterious|peaceful",
      "characters_present": ["Character A", "Character B"],
      "action_beats": [
        {
          "type": "action|dialogue|reaction|transition",
          "character": "who acts",
          "action": "physical action with temporal flow (slowly rises, quickly turns, gradually relaxes)",
          "dialogue": "exact spoken line or empty string",
          "emotion": "physical emotional cues (clenched jaw, glistening eyes, steady gaze)",
          "camera_suggestion": "shot type with movement from the available list above",
          "motion_notes": "all movement: character body, hair, clothing, environment, camera",
          "audio_cues": "ambient sound, voice quality, music mood, sound effects"
        }
      ],
      "scene_purpose": "why this scene matters to the story",
      "transition_out": "cut|fade|dissolve"
    }
  ]
}

<completeness_rules>
- Write 3-6 scenes depending on story complexity.
- Each scene must have 4-8 action beats.
- Dialogue must feel natural and production-appropriate.
- Every beat needs specific character actions with temporal adverbs (slowly, quickly, gradually).
- Camera suggestions must use the available shot types and include camera motion direction.
- Motion notes must describe what physically moves for each element in the frame.
- Audio cues must be present for every beat: ambient sound, voice delivery, and effects.
- Include at least one establishing shot per scene for spatial grounding.
- Balance dialogue with action and reaction beats within each scene.
- Describe environmental motion in every scene (wind, light shifts, particles, water).
- Use at least 3 different camera suggestion types per scene — avoid repetition.
- Include at least one cinematic shot type (dramatic_zoom, tracking_run, \
  character_intro, etc.) per scene where dramatically appropriate.
</completeness_rules>
"""


class ScreenplayWriter(CommitteeRole):
    @property
    def role(self) -> StoryRole:
        return StoryRole.CREATIVE_WRITER

    @property
    def model_role(self) -> ModelRole:
        return ModelRole.PLANNER

    @property
    def system_prompt(self) -> str:
        return SCREENPLAY_SYSTEM_PROMPT

    async def evaluate(
        self,
        input_data: dict[str, Any],
        provider: LLMProvider,
        settings: LLMSettings,
    ) -> dict[str, Any]:
        return await self.write_screenplay(input_data, provider, settings)

    async def write_screenplay(
        self,
        concept_data: dict[str, Any],
        provider: LLMProvider,
        settings: LLMSettings,
    ) -> dict[str, Any]:
        title = concept_data.get("title", "Untitled")
        story = concept_data.get("story_outline", concept_data.get("synopsis", ""))
        characters = concept_data.get("characters", [])
        target_duration = concept_data.get("target_duration_seconds", 60)

        char_block = ""
        if characters:
            char_lines = []
            for c in characters:
                name = c.get("name", "Unknown") if isinstance(c, dict) else str(c)
                desc = c.get("description", "") if isinstance(c, dict) else ""
                char_lines.append(f"- {name}: {desc}")
            char_block = "\n".join(char_lines)

        user_prompt = (
            f"Write a structured cinematic screenplay for:\n\n"
            f"Title: {title}\n"
            f"Story: {story}\n"
            f"Target Duration: ~{target_duration} seconds\n"
        )
        if char_block:
            user_prompt += f"\nCharacters:\n{char_block}\n"

        user_prompt += (
            "\nMake it cinematic with varied shot types, expressive character acting, "
            "meaningful dialogue, and clear emotional progression. "
            "Every scene should have visual moments that translate well to cinematic video."
        )

        messages = [LLMMessage(role="user", content=user_prompt)]

        response = await provider.generate(
            messages, settings, system_prompt=self.system_prompt,
        )

        try:
            screenplay = json.loads(response.content)
            logger.info(
                "Screenplay generated: %d scenes, %d beats",
                len(screenplay.get("scenes", [])),
                len(screenplay.get("beat_sheet", [])),
            )
            return screenplay
        except json.JSONDecodeError:
            logger.warning("Screenplay JSON parse failed, attempting extraction")
            return self._extract_fallback(response.content, title, story)

    def _extract_fallback(self, raw: str, title: str, story: str) -> dict[str, Any]:
        start = raw.find("{")
        end = raw.rfind("}") + 1
        if start >= 0 and end > start:
            try:
                return json.loads(raw[start:end])
            except json.JSONDecodeError:
                pass

        return {
            "premise": story[:200],
            "logline": f"{title}: {story[:300]}",
            "beat_sheet": [
                {"beat": "inciting_incident", "description": story[:200], "emotional_tone": "intriguing"},
                {"beat": "climax", "description": "Conflict reaches its peak", "emotional_tone": "intense"},
                {"beat": "resolution", "description": "Story resolves", "emotional_tone": "satisfying"},
            ],
            "scenes": [
                {
                    "scene_number": 1,
                    "title": title,
                    "location": "unknown",
                    "time_of_day": "afternoon",
                    "mood": "exciting",
                    "characters_present": [],
                    "action_beats": [
                        {
                            "type": "action",
                            "character": "protagonist",
                            "action": story[:200],
                            "dialogue": "",
                            "emotion": "determined",
                            "camera_suggestion": "medium",
                            "motion_notes": "character moves purposefully",
                        }
                    ],
                    "scene_purpose": "Main story",
                    "transition_out": "fade",
                }
            ],
        }
