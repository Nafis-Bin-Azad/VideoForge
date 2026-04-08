from __future__ import annotations

import json
import logging
from typing import Any

from video_forge.core.enums import ModelRole, VideoStyle
from video_forge.core.schemas.scene import (
    CharacterBible,
    DialogueLine,
    LocationBible,
    SceneBible,
    SceneContinuityRule,
    WardrobeChoice,
)
from video_forge.planning.templates import LTX_PROMPT_STYLE_GUIDE
from video_forge.providers.llm.base import LLMMessage
from video_forge.providers.llm.registry import get_llm_registry

logger = logging.getLogger(__name__)

_SCENE_BIBLE_HEADER_REALISTIC = """\
You are a professional cinematic scene architect specializing in AI video generation. \
Given a short scene concept, expand it into a fully detailed single-scene bible \
optimized for LTX-2.3 photorealistic video generation."""

_SCENE_BIBLE_HEADER_ANIMATION = """\
You are a professional anime scene architect specializing in AI video generation. \
Given a short scene concept, expand it into a fully detailed single-scene bible \
optimized for LTX-2.3 anime-style video generation."""

_SCENE_BIBLE_BODY = f"""\

<output_contract>
- Return exactly ONE JSON object matching the schema below.
- Do NOT include any text, commentary, or markdown outside the JSON.
- If any field requires a creative decision, make a bold, specific choice rather \
  than a generic placeholder.
- Every field must contain concrete, visually renderable content.
- All string values inside the JSON must be plain prose sentences only. \
  Never use markdown dashes, bullet lists, headers, asterisks, numbered lists, \
  or any formatting symbols inside any string value. \
  No hyphens at the start of phrases. No bold or italic markers. Pure descriptive sentences.
</output_contract>

<instruction_priority>
- The schema structure below is mandatory and must not be altered.
- Visual specificity always takes priority over brevity.
- Physical emotional cues always replace abstract labels.
- If the user concept is vague, infer a compelling scenario and commit fully.
</instruction_priority>

CRITICAL CONSTRAINTS:
- ONE location only. Do not split across multiple places.
- ONE continuous time period (no time skips).
- ONE coherent emotional arc (build-up -> peak -> resolution within the scene).
- 2-4 characters maximum.
- 4-8 dialogue lines that drive the scene.
- The scene must feel like a real cinematic segment.

VIDEO GENERATION REQUIREMENTS (LTX-2.3):
All descriptions feed directly into an AI video generator. Every word must paint \
a concrete visual picture — abstract or vague descriptions produce poor results.

- Character "appearance": VISIBLE physical features — skin tone, face shape, \
  approximate age, height, build. Express emotion through physical cues \
  (clenched jaw, glistening eyes, trembling hands), never abstract labels alone.
- Character "outfit": specific fabric types, exact colors, patterns, how the \
  garment fits and moves (flowing scarf, billowing coat, pleated skirt swaying).
- Character "hairstyle": exact color, length, texture, style, and how it moves \
  in wind or during action.
- Location "description": complete visual scene with surface textures (rough stone, \
  polished wood, cracked asphalt), color palette, depth layers \
  (foreground/midground/background), and specific objects placed in space.
- Location "lighting": direction, color temperature, quality, and shadow behavior \
  (e.g., "warm golden-hour sunlight streaming from camera-left, casting long \
  diagonal shadows across the floor").
- Location "atmosphere": VISIBLE atmospheric elements — fog density, dust motes \
  in light beams, rain droplets catching light, steam rising, pollen drifting.
- "camera_language": professional cinematography terms — dolly-in, tracking left, \
  pan across, tilt upward, push-in, pull-back, jib-up, crane, rack focus, \
  handheld, static frame. Include direction and speed.
- "style_notes": concrete visual aesthetic — outline weight, shading approach, \
  color saturation level, contrast style, animation quality target.
- Dialogue "action": observable physical movement with temporal adverbs — \
  "slowly clenches fist while turning away over two seconds" not "angry gesture".
- Dialogue "shot_hint": camera proximity AND movement AND cinematic shot types — \
  "dramatic zoom onto eyes", "tracking run alongside character", \
  "low-angle character intro with jib-up", "silhouette against sunset".

CINEMATIC VISUAL VOCABULARY (use these where appropriate):
- Hair and clothing responding to wind, energy, or emotional intensity
- Rim lighting, backlighting for silhouettes, lens flares on bright sources
- Depth-of-field shifts, bokeh backgrounds, rack focus between characters
- Environmental particles: dust motes, rain, snow, embers, pollen, fireflies

AVAILABLE SCENE TYPES: dialogue, confrontation, action, training, slice_of_life, \
emotional, chase, power_arc, mystery

AVAILABLE SHOT HINTS (use these in dialogue_plan):
establishing, medium_two_shot, dialogue_closeup, over_shoulder, reaction, insert, \
action_wide, transition, emotional_closeup, tracking_run, dramatic_zoom, \
speed_line, pan_across, aerial, character_intro, power_up, silhouette

Output schema:
{{
  "title": "short scene title",
  "summary": "one paragraph summary of the scene beat",
  "location": {{
    "name": "specific place name",
    "description": "rich visual description with textures, colors, depth layers, and objects",
    "time_of_day": "morning|afternoon|sunset|evening|night",
    "weather": "clear|cloudy|rainy|snowy|foggy|stormy",
    "lighting": "direction, color temperature, quality, and shadow description",
    "atmosphere": "visible atmospheric elements (fog, particles, steam, etc.) and mood",
    "key_props": ["specific objects with visual descriptions"],
    "palette": ["color phrases"],
    "visual_tone": "short description of the visual tone",
    "forbidden_drift_conditions": ["things that must not change between shots"]
  }},
  "characters": [
    {{
      "name": "character name",
      "appearance": "concrete physical description: face shape, skin tone, age, distinguishing features",
      "outfit": "specific clothing: fabric, colors, patterns, fit, movement qualities",
      "hairstyle": "exact hair color, length, style, and how it moves",
      "eye_color": "specific eye color with quality (bright, deep, piercing, etc.)",
      "distinguishing_features": "scars, accessories, jewelry, tattoos with exact placement",
      "emotional_baseline": "physical manifestation of emotional state, not abstract label",
      "body_type": "build, posture, height impression"
    }}
  ],
  "emotional_tone": "the overarching emotional quality expressed through visual language",
  "emotional_arc": ["beginning beat", "peak beat", "resolution beat"],
  "dialogue_tone": "how the scene's spoken lines should feel",
  "scene_type": "dialogue|confrontation|action|training|slice_of_life|emotional|chase|power_arc|mystery",
  "dialogue_plan": [
    {{
      "speaker": "character name",
      "text": "exact dialogue line",
      "emotion": "physical emotional cues (clenched jaw, glistening eyes, trembling voice)",
      "action": "observable physical action with temporal description (slowly turns, quickly reaches)",
      "shot_hint": "camera type with movement (close-up with slow push-in, tracking_run, dramatic_zoom)"
    }}
  ],
  "camera_language": "overall cinematography approach using professional terms",
  "style_notes": "concrete visual style: outline weight, shading type, color palette, contrast level",
  "visual_tone": "scene-wide visual tone",
  "palette": ["scene palette colors"],
  "environment_props": ["prop details"],
  "wardrobe_choices": [
    {{
      "character_name": "character name",
      "outfit_name": "short wardrobe label",
      "description": "outfit description for this scene",
      "tags": ["wardrobe tags"]
    }}
  ],
  "continuity_rules": [
    "rule 1: keep character outfits consistent throughout",
    "rule 2: maintain same background and lighting",
    "rule 3: maintain consistent character proportions and features"
  ],
  "forbidden_drift_conditions": ["things that must never drift"],
  "shot_count_hint": 5
}}

<completeness_rules>
- All character descriptions must be visually specific enough to generate \
  consistent images across every shot in the scene.
- Dialogue must feel natural and advance the scene's emotional arc.
- Every dialogue line needs a specific physical action with temporal flow \
  (slowly, quickly, gradually, over two seconds).
- Location must include enough visual detail for the AI to reconstruct it \
  consistently across all shots.
- Shot hints should vary across the dialogue plan — use at least 3 different \
  shot types and always include camera movement direction.
- The scene must have a clear beginning, emotional peak, and resolution.
- shot_count_hint should be 3-8 depending on scene complexity.
- NEVER use abstract emotional labels alone; always pair with physical visual cues.
</completeness_rules>

<reference_style_guide>
{LTX_PROMPT_STYLE_GUIDE}
</reference_style_guide>
"""


def get_scene_bible_system_prompt(style: VideoStyle = VideoStyle.REALISTIC) -> str:
    header = _SCENE_BIBLE_HEADER_ANIMATION if style == VideoStyle.ANIMATION else _SCENE_BIBLE_HEADER_REALISTIC
    return header + "\n" + _SCENE_BIBLE_BODY


SCENE_BIBLE_SYSTEM_PROMPT = get_scene_bible_system_prompt(VideoStyle.REALISTIC)


def _duration_override_block(target_seconds: float) -> str:
    """Scale bible constraints for longer scenes (overrides default 2–4 char / 4–8 lines in prompt)."""
    mins = max(1.0, target_seconds / 60.0)
    max_chars = min(6, max(2, 2 + int(mins)))
    min_lines = min(30, max(4, int(4 + (mins - 1.0) * 5)))
    max_lines = min(40, max(min_lines, int(min_lines + mins * 3)))
    # Target 2 shots per 20-second clip. For 60s → 6 shots, 120s → 12, 300s → 30.
    # Cap at 30 so the LLM stays within context limits and doesn't generate unusable plans.
    clip_count = max(1, int(target_seconds / 20.0))
    shot_hint = max(3, min(30, clip_count * 2))
    return f"""
<duration_override>
Target scene length: approximately {target_seconds:.0f} seconds.
For this request, supersede the default CRITICAL CONSTRAINTS above for character and dialogue counts:
- Use between 2 and {max_chars} named characters.
- Provide between {min_lines} and {max_lines} dialogue lines that advance the emotional arc.
- Set shot_count_hint to approximately {shot_hint} (within 20 percent is acceptable).
- Pace dialogue and beats for a scene of this length; avoid rushing the arc.
</duration_override>
"""


class SceneBiblePlanner:
    def __init__(self) -> None:
        self.last_llm_meta: dict[str, Any] = {}

    async def create_scene_bible(
        self,
        concept: str,
        target_duration: float = 60.0,
        style: VideoStyle = VideoStyle.REALISTIC,
    ) -> SceneBible:
        system_prompt = get_scene_bible_system_prompt(style) + _duration_override_block(target_duration)
        user_prompt = (
            f"Create a detailed scene bible for the following concept:\n\n"
            f"\"{concept}\"\n\n"
            f"Expand this into one complete, self-contained scene with rich "
            f"character descriptions, a specific location, natural dialogue, and "
            f"clear emotional progression. Make it feel like a real cinematic moment. "
            f"Target length: approximately {target_duration:.0f} seconds."
        )

        import asyncio

        try:
            registry = get_llm_registry()
            messages = [LLMMessage(role="user", content=user_prompt)]
            response, meta = await asyncio.wait_for(
                registry.generate_for_role(
                    ModelRole.PLANNER,
                    messages,
                    system_prompt=system_prompt,
                ),
                timeout=120,
            )
            self.last_llm_meta = meta
            return self._parse_response(response.content, concept, target_duration)
        except asyncio.TimeoutError:
            logger.warning(
                "Scene bible LLM call timed out after 120s — using built-in fallback bible."
            )
            self.last_llm_meta = {
                "role": ModelRole.PLANNER.value,
                "preferred_provider": "codex",
                "actual_provider": "fallback",
                "fallback_used": True,
                "fallback_reason": "planner_error:TimeoutError",
                "degraded": True,
            }
            return self._build_fallback(concept, target_duration)
        except Exception as exc:
            logger.warning(
                "Scene bible LLM call failed (%s) — using built-in fallback bible. "
                "Ensure a provider (Codex, Ollama, etc.) is configured and reachable.",
                exc,
            )
            self.last_llm_meta = {
                "role": ModelRole.PLANNER.value,
                "preferred_provider": "codex",
                "actual_provider": "fallback",
                "fallback_used": True,
                "fallback_reason": f"planner_error:{type(exc).__name__}",
                "degraded": True,
            }
            return self._build_fallback(concept, target_duration)

    def _parse_response(self, raw: str, concept: str, target_duration: float = 60.0) -> SceneBible:
        data = self._extract_json(raw)
        if data is None:
            logger.warning("Scene bible JSON parse failed, using fallback")
            return self._build_fallback(concept, target_duration)

        try:
            return self._data_to_bible(data)
        except Exception as e:
            logger.warning("Scene bible construction failed (%s), using fallback", e)
            return self._build_fallback(concept, target_duration)

    def _extract_json(self, raw: str) -> dict[str, Any] | None:
        try:
            return json.loads(raw)
        except json.JSONDecodeError:
            pass
        start = raw.find("{")
        end = raw.rfind("}") + 1
        if start >= 0 and end > start:
            try:
                return json.loads(raw[start:end])
            except json.JSONDecodeError:
                pass
        return None

    def _data_to_bible(self, data: dict[str, Any]) -> SceneBible:
        loc_data = data.get("location", {})
        location = LocationBible(
            name=loc_data.get("name", "Unknown Location"),
            description=loc_data.get("description", ""),
            time_of_day=loc_data.get("time_of_day", "afternoon"),
            weather=loc_data.get("weather", "clear"),
            lighting=loc_data.get("lighting", "natural"),
            atmosphere=loc_data.get("atmosphere", ""),
            key_props=loc_data.get("key_props", []),
            palette=loc_data.get("palette", []),
            visual_tone=loc_data.get("visual_tone", ""),
            forbidden_drift_conditions=loc_data.get("forbidden_drift_conditions", []),
        )

        characters = []
        for c in data.get("characters", []):
            characters.append(CharacterBible(
                name=c.get("name", "Character"),
                appearance=c.get("appearance", ""),
                outfit=c.get("outfit", ""),
                hairstyle=c.get("hairstyle", ""),
                eye_color=c.get("eye_color", ""),
                distinguishing_features=c.get("distinguishing_features", ""),
                emotional_baseline=c.get("emotional_baseline", "calm"),
                body_type=c.get("body_type", ""),
            ))

        dialogue_plan = []
        for d in data.get("dialogue_plan", []):
            dialogue_plan.append(DialogueLine(
                speaker=d.get("speaker", ""),
                text=d.get("text", ""),
                emotion=d.get("emotion", "neutral"),
                action=d.get("action", ""),
                shot_hint=d.get("shot_hint", "medium"),
                subtitle_text=d.get("subtitle_text", ""),
                voice_direction=d.get("voice_direction", ""),
            ))

        wardrobe_choices = []
        for entry in data.get("wardrobe_choices", []):
            wardrobe_choices.append(WardrobeChoice(
                character_name=entry.get("character_name", ""),
                outfit_name=entry.get("outfit_name", ""),
                description=entry.get("description", ""),
                tags=entry.get("tags", []),
            ))

        continuity_rules = data.get("continuity_rules", [])
        continuity_policy = [
            SceneContinuityRule(rule=rule, category="scene", severity="must")
            for rule in continuity_rules
        ]

        return SceneBible(
            title=data.get("title", "Untitled Scene"),
            summary=data.get("summary", ""),
            location=location,
            characters=characters,
            emotional_tone=data.get("emotional_tone", "dramatic"),
            emotional_arc=data.get("emotional_arc", []),
            dialogue_tone=data.get("dialogue_tone", ""),
            scene_type=data.get("scene_type", "dialogue"),
            dialogue_plan=dialogue_plan,
            camera_language=data.get("camera_language", "cinematic direction"),
            style_notes=data.get("style_notes", "cinematic, high quality"),
            visual_tone=data.get("visual_tone", ""),
            palette=data.get("palette", []),
            environment_props=data.get("environment_props", []),
            wardrobe_choices=wardrobe_choices,
            continuity_rules=continuity_rules,
            continuity_policy=continuity_policy,
            forbidden_drift_conditions=data.get("forbidden_drift_conditions", []),
            shot_count_hint=data.get("shot_count_hint", 5),
        )

    def _build_fallback(self, concept: str, target_duration: float = 60.0) -> SceneBible:
        words = concept.strip().split()
        location_name = " ".join(words[:6]).title() if words else "Scene Location"
        shot_hint = max(5, min(120, int(target_duration / 4.0)))

        return SceneBible(
            title=concept[:60],
            summary=concept,
            location=LocationBible(
                name=location_name,
                description=concept,
                time_of_day="afternoon",
                weather="clear",
                lighting="natural ambient lighting with soft shadows",
                atmosphere="calm, contemplative atmosphere",
                palette=["warm amber", "soft blue", "neutral wood"],
                visual_tone="grounded realistic slice-of-life mood",
                forbidden_drift_conditions=[
                    "do not change the location layout between shots",
                    "do not change the lighting time of day",
                ],
            ),
            characters=[
                CharacterBible(
                    name="Character A",
                    appearance="young person, expressive features, warm demeanor",
                    outfit="casual stylish outfit, comfortable and natural",
                    hairstyle="dark hair, shoulder length, flowing naturally",
                    eye_color="brown",
                    emotional_baseline="calm",
                    body_type="average build",
                ),
                CharacterBible(
                    name="Character B",
                    appearance="person with approachable look, friendly expression",
                    outfit="casual outfit, relaxed fit",
                    hairstyle="black hair, medium length, neatly kept",
                    eye_color="dark",
                    emotional_baseline="friendly",
                    body_type="average build",
                ),
            ],
            emotional_tone="warm",
            emotional_arc=["quiet introduction", "emotional admission", "gentle resolution"],
            dialogue_tone="intimate and sincere",
            scene_type="dialogue",
            dialogue_plan=[
                DialogueLine(speaker="Character A", text="Hey, it's nice to see you here.", emotion="warm", action="turning to face the other person"),
                DialogueLine(speaker="Character B", text="I was hoping I'd run into you.", emotion="happy", action="smiling and stepping closer"),
                DialogueLine(speaker="Character A", text="There's something I've been wanting to say.", emotion="thoughtful", action="pausing and looking ahead"),
                DialogueLine(speaker="Character B", text="I'm listening.", emotion="attentive", action="nodding gently"),
            ],
            camera_language="start with a wide establishing shot, then medium shots for dialogue",
            style_notes="cinematic style, natural lighting, high production quality",
            visual_tone="tender golden-hour drama",
            palette=["golden sunset", "soft navy", "warm skin tones"],
            environment_props=["school railing", "breeze-shifted paper", "roof access door"],
            wardrobe_choices=[
                WardrobeChoice(character_name="Character A", outfit_name="casual stylish outfit", description="casual stylish outfit, comfortable and natural"),
                WardrobeChoice(character_name="Character B", outfit_name="casual outfit", description="casual outfit, relaxed fit"),
            ],
            continuity_rules=[
                "Characters maintain consistent appearance throughout",
                "Lighting stays consistent with the established time of day",
                "Background environment remains coherent across shots",
            ],
            continuity_policy=[
                SceneContinuityRule(rule="Characters maintain consistent appearance throughout", category="character", severity="must"),
                SceneContinuityRule(rule="Lighting stays consistent with the established time of day", category="lighting", severity="must"),
                SceneContinuityRule(rule="Background environment remains coherent across shots", category="location", severity="must"),
            ],
            forbidden_drift_conditions=[
                "Do not change wardrobe mid-scene",
                "Do not replace the environment with a different place",
            ],
            shot_count_hint=shot_hint,
        )
