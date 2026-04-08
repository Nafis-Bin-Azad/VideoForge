"""Prompt engineering module for VideoForge.

Contains three purpose-built classes:

- ``StillPromptBuilder``       — builds still prompts (tags for animation, sentences for realistic)
- ``LTXVideoPromptBuilder``    — builds structured 20-second LTX-2.3 video paragraphs
- ``FastPlannerLLMCaller``     — wraps the single LLM call used during fast-path planning

Also exports ``get_fast_planner_system_prompt`` and helper functions used by
``handlers.py`` so that all prompt engineering lives in one place.
"""
from __future__ import annotations

import json
import logging
import re
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from video_forge.core.schemas.asset import CharacterCard

from video_forge.core.enums import VideoStyle
from video_forge.planning.prompt_compiler import (
    ANIMAGE_NEGATIVE_PROMPT,
    ANIMAGE_QUALITY_TAGS,
    ANIME_NEGATIVE_ANCHOR,
    ANIME_STYLE_ANCHOR,
    ANTI_BLUR_NEGATIVE_BLOCK,
    REALISTIC_NEGATIVE_ANCHOR,
    REALISTIC_NEGATIVE_PROMPT,
    REALISTIC_QUALITY_TAGS,
    REALISTIC_STYLE_ANCHOR,
    SCENE_NEGATIVE_BASE,
    SHARP_ANIME_FRAME_ANCHOR,
    SHARP_REALISTIC_FRAME_ANCHOR,
    WIDESCREEN_CINEMATIC_ANCHOR,
    get_image_negative,
    get_quality_tags,
    get_style_anchor,
    get_frame_anchor,
    get_video_negative_anchor,
)

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# LTX-2.3 video prompt system prompt
# ---------------------------------------------------------------------------

_VIDEO_PROMPT_RULES = (
    "## VIDEO PROMPT -- Official LTX-2.3 Rules\n"
    "Write ONE single flowing paragraph in present tense. **250-350 words** total. Rules:\n"
    "- Front-load the subject and core action -- LTX weighs the beginning heavily.\n"
    "- Use SEVEN explicit time-block sentences covering the full TARGET_DURATION:\n"
    "  For a 20-second clip the blocks are roughly: (0-3s), (3-6s), (6-9s), (9-12s), (12-15s), (15-18s), (18-20s).\n"
    "  Adjust proportionally for other durations.\n"
    "- Each time block MUST contain:\n"
    "  1. Camera/shot description (cinema terms: wide establishing, medium two-shot, close-up, "
    "dolly-in, tracking, handheld, over-the-shoulder, low-angle, bird's-eye)\n"
    "  2. Character action with PHYSICAL emotion cues (eyes glistening, jaw tightens, fists clench)\n"
    "  3. At least one ambient sound or SFX description\n"
    "- CHARACTER: Describe age, hairstyle, outfit. Express emotion through PHYSICAL CUES only.\n"
    "- SPOKEN DIALOGUE (MANDATORY): Include at least 4 distinct lines of dialogue woven across "
    "the time blocks, written inside double quotation marks.\n"
    "- AUDIO / SFX (MANDATORY): Include at least 5 distinct sound descriptions spread across "
    "the timeline (footsteps, wind, rain, fabric rustle, distant traffic, glass breaking, etc.).\n"
    "- No quality tags ('masterpiece', '8k').\n"
    "- Every second of the clip must have described action -- do NOT leave time gaps.\n\n"
)

_REALISTIC_PLANNER_SYSTEM_PROMPT = (
    "You are an expert cinematic video prompt engineer for LTX-2.3.\n\n"

    "## STYLE ANCHOR\n"
    "Every video_prompt MUST begin with this exact prefix (do not alter it):\n"
    '"Cinematic photorealistic scene, natural lighting, film-quality production, '
    "detailed skin textures, realistic environment, professional cinematography, "
    "accurate human proportions, lifelike materials and fabrics, sharp focus, stable character identity, "
    'stable costume continuity, coherent background perspective, cinematic widescreen 16:9 composition."\n\n'

    + _VIDEO_PROMPT_RULES +

    "## IMAGE PROMPT -- Photorealistic Still Description\n"
    "Write image_prompt as a NATURAL LANGUAGE DESCRIPTION (not tags). Structure:\n"
    "  A photorealistic <shot_type> of <character_description> in <location>. "
    "<lighting>. <mood/atmosphere>. <additional details>. Sharp focus, high resolution, detailed.\n"
    "Example:\n"
    "  A photorealistic medium shot of a young woman with shoulder-length brown hair and green eyes, "
    "wearing a dark blazer over a white blouse, standing in a modern office lobby. Soft natural light "
    "from floor-to-ceiling windows. Professional atmosphere. Sharp focus, high resolution, detailed.\n"
    "NEVER use anime tags like '1girl' or quality tags like 'masterpiece'.\n\n"

    "Return JSON only (no markdown fences):\n"
    '{"video_prompt": "full 250-350 word video paragraph starting with the style anchor", '
    '"image_prompt": "natural language photorealistic still description", '
    '"negative_prompt": "comma-separated visual artifacts to avoid"}'
)

_ANIMATION_PLANNER_SYSTEM_PROMPT = (
    "You are an expert anime video prompt engineer for LTX-2.3 and Animagine XL 4.0.\n\n"

    "## ANIME STYLE ANCHOR\n"
    "Every video_prompt MUST begin with this exact prefix (do not alter it):\n"
    '"Anime scene - 2D anime cel-shaded art style, clean sharp linework, vibrant flat colors, '
    "expressive anime eyes, Japanese animation aesthetic, studio-quality anime production, "
    "consistent cel shading with defined ink outlines, crisp anime frame, stable character identity, "
    'stable costume continuity, coherent background perspective, cinematic widescreen 16:9 composition."\n\n'

    + _VIDEO_PROMPT_RULES +

    "## IMAGE PROMPT -- Animagine XL 4.0 Tag Format (MANDATORY)\n"
    "Write image_prompt as a COMMA-SEPARATED TAG LIST (never sentences). Structure:\n"
    "  anime, 2d, cel-shaded, <subject_count_tag>, <character_appearance_tags>, "
    "<scene_setting_tags>, <action_pose_tag>, <lighting_tag>, safe, <quality_tags>\n"
    "REQUIRED first three tags: 'anime, 2d, cel-shaded'\n"
    "REQUIRED character detail tags: hair style + color, eye color, outfit, expression, pose\n"
    "REQUIRED scene tags: location, time of day, weather/mood, lighting style\n"
    "Minimum 15 tags total.\n"
    "Subject count tags: '1girl', '1boy', '2girls', '1girl, 1boy', etc.\n"
    "NEVER write sentences in image_prompt.\n\n"

    "Return JSON only (no markdown fences):\n"
    '{"video_prompt": "full 250-350 word video paragraph starting with the anime style anchor", '
    '"image_prompt": "comma-separated Animagine tag list with minimum 15 tags", '
    '"negative_prompt": "comma-separated visual artifacts to avoid"}'
)


def get_fast_planner_system_prompt(style: VideoStyle = VideoStyle.REALISTIC) -> str:
    if style == VideoStyle.ANIMATION:
        return _ANIMATION_PLANNER_SYSTEM_PROMPT
    return _REALISTIC_PLANNER_SYSTEM_PROMPT


FAST_PLANNER_SYSTEM_PROMPT = _REALISTIC_PLANNER_SYSTEM_PROMPT

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

_JSON_FENCE_RE = re.compile(r"```(?:json)?\s*(.*?)\s*```", re.DOTALL | re.IGNORECASE)


def parse_llm_json(content: str) -> dict[str, Any]:
    """Extract and parse the first JSON object from LLM output.

    Strips markdown fences, then tries to decode.  Returns an empty dict on
    any parse failure so callers can use fallback values safely.
    """
    text = content.strip()
    fence_match = _JSON_FENCE_RE.search(text)
    if fence_match:
        text = fence_match.group(1).strip()

    # Find the first {...} block
    start = text.find("{")
    end = text.rfind("}")
    if start != -1 and end != -1 and end > start:
        text = text[start : end + 1]

    try:
        return json.loads(text)
    except json.JSONDecodeError:
        logger.debug("parse_llm_json: could not decode JSON from LLM output")
        return {}


def build_char_fragment(character_cards: list[CharacterCard] | None) -> str:
    """Return a short textual description of the characters for LLM enrichment."""
    if not character_cards:
        return ""
    parts: list[str] = []
    for card in character_cards:
        desc = (card.description or "")[:120]
        name_desc = f"{card.name}: {desc}".strip(": ")
        if card.hairstyle:
            name_desc += f", {card.hairstyle}"
        if card.eye_color:
            name_desc += f", {card.eye_color} eyes"
        if card.default_outfits:
            outfit_desc = card.default_outfits[0].description[:60]
            if outfit_desc:
                name_desc += f", wearing {outfit_desc}"
        parts.append(name_desc)
    return " Characters present: " + "; ".join(parts) + "."


# ---------------------------------------------------------------------------
# StillPromptBuilder
# ---------------------------------------------------------------------------

class StillPromptBuilder:
    """Builds still image prompts adapted to the chosen visual style.

    Animation style uses tag-based captions (Animagine format).
    Realistic style uses natural-language scene descriptions.
    """

    ANIMATION_STYLE_TAGS = (
        "anime, 2d, cel-shaded, anime key visual, anime screenshot, "
        "anime production art, clean ink outlines, vivid color palette, "
        "expressive anime eyes, detailed anime face, Japanese animation style, "
        "sharp linework, vibrant flat colors"
    )
    REALISTIC_STYLE_PREFIX = (
        "A photorealistic cinematic still with natural lighting, "
        "film-quality detail, realistic skin textures, lifelike materials"
    )
    SAFE_RATING = "safe"

    def __init__(self, style: VideoStyle = VideoStyle.REALISTIC) -> None:
        self.style = style

    @property
    def _quality_tail(self) -> str:
        return get_quality_tags(self.style)

    @property
    def _enhanced_negative(self) -> str:
        base = get_image_negative(self.style)
        common_artifacts = (
            "cgi, 3d model, plastic skin, oversaturated neon, jpeg artifacts, "
            "deformed pupils, broken fingers, fused limbs, ugly face, disfigured, "
            "poorly drawn hands, poorly drawn face, mutation, extra digits"
        )
        return f"{base}, {common_artifacts}"

    def build(
        self,
        concept: str,
        characters: list[CharacterCard] | None = None,
        *,
        shot_type: str = "medium_shot",
    ) -> tuple[str, str]:
        """Return ``(positive_prompt, negative_prompt)``."""
        if self.style == VideoStyle.ANIMATION:
            return self._build_animation(concept, characters, shot_type=shot_type)
        return self._build_realistic(concept, characters, shot_type=shot_type)

    def _build_animation(
        self,
        concept: str,
        characters: list[CharacterCard] | None = None,
        *,
        shot_type: str = "medium_shot",
    ) -> tuple[str, str]:
        tags: list[str] = []
        tags.append(self.ANIMATION_STYLE_TAGS)
        tags.append(self._subject_count_tag(characters))

        if characters:
            for card in characters:
                tags.extend(self._character_tags(card))
        else:
            tags.extend(self._extract_character_detail_tags(concept))

        tags.append(self.SAFE_RATING)
        tags.extend(self._extract_scene_tags(concept))
        tags.extend(self._composition_tags(shot_type))
        tags.extend(self._extract_lighting_tags(concept))
        tags.extend(self._extract_action_tags(concept))
        tags.append(self._quality_tail)

        positive = ", ".join(t for t in tags if t.strip())
        return positive, self._enhanced_negative

    def _build_realistic(
        self,
        concept: str,
        characters: list[CharacterCard] | None = None,
        *,
        shot_type: str = "medium_shot",
    ) -> tuple[str, str]:
        parts: list[str] = [self.REALISTIC_STYLE_PREFIX]
        char_desc = self._describe_characters_realistic(concept, characters)
        if char_desc:
            parts.append(char_desc)
        scene_desc = self._describe_scene_realistic(concept)
        if scene_desc:
            parts.append(scene_desc)
        parts.append(self._quality_tail)
        positive = ". ".join(p.rstrip(".") for p in parts if p.strip()) + "."
        return positive, self._enhanced_negative

    @staticmethod
    def _describe_characters_realistic(
        concept: str, characters: list[CharacterCard] | None
    ) -> str:
        if characters:
            descs = []
            for card in characters:
                desc_parts = [card.name or ""]
                if card.hairstyle:
                    desc_parts.append(card.hairstyle)
                if card.eye_color:
                    desc_parts.append(f"{card.eye_color} eyes")
                if card.default_outfits:
                    desc_parts.append(card.default_outfits[0].description[:80].strip())
                elif card.description:
                    desc_parts.append(card.description[:80].strip())
                descs.append(", ".join(p for p in desc_parts if p))
            return "Featuring " + " and ".join(descs)
        return ""

    @staticmethod
    def _describe_scene_realistic(concept: str) -> str:
        if len(concept) > 10:
            return f"Scene: {concept}"
        return ""

    def _subject_count_tag(self, characters: list[CharacterCard] | None) -> str:
        if not characters:
            return "1girl"
        if len(characters) == 1:
            return self._gender_tag(characters[0])
        if len(characters) == 2:
            a = self._gender_tag(characters[0])
            b = self._gender_tag(characters[1])
            if a == b:
                base_word = "girl" if "girl" in a else "boy"
                return f"2{base_word}s"
            return f"{a}, {b}"
        girls = sum(1 for c in characters if "girl" in self._gender_tag(c))
        boys = len(characters) - girls
        parts: list[str] = []
        if girls:
            parts.append(f"{girls}girl{'s' if girls > 1 else ''}")
        if boys:
            parts.append(f"{boys}boy{'s' if boys > 1 else ''}")
        return ", ".join(parts) if parts else f"{len(characters)}characters"

    @staticmethod
    def _gender_tag(card: CharacterCard) -> str:
        gp = (getattr(card, "gender_presentation", "") or "").lower()
        if any(w in gp for w in ("male", "man", "boy", "he", "his")):
            return "1boy"
        return "1girl"

    @staticmethod
    def _character_tags(card: CharacterCard) -> list[str]:
        tags: list[str] = []
        if card.name:
            tags.append(card.name)
        if card.hairstyle:
            tags.append(card.hairstyle)
        if card.eye_color:
            tags.append(f"{card.eye_color} eyes")
        if card.age_range:
            tags.append(card.age_range)
        if card.default_outfits:
            desc = card.default_outfits[0].description[:80].strip()
            if desc:
                tags.append(desc)
        elif card.description:
            tags.append(card.description[:80].strip())
        expression = getattr(card, "default_expression", "") or ""
        if expression:
            tags.append(expression.strip())
        return [t for t in tags if t.strip()]

    @staticmethod
    def _extract_character_detail_tags(concept: str) -> list[str]:
        """Extract character appearance cues from the concept when no CharacterCard is provided."""
        concept_lower = concept.lower()
        tags: list[str] = []

        hair_map = {
            "black hair": "black hair", "blonde": "blonde hair", "silver hair": "silver hair",
            "white hair": "white hair", "red hair": "red hair", "blue hair": "blue hair",
            "pink hair": "pink hair", "green hair": "green hair", "brown hair": "brown hair",
            "long hair": "long hair", "short hair": "short hair", "ponytail": "ponytail",
            "twin tails": "twintails", "braid": "braid", "bob cut": "bob cut",
        }
        for keyword, tag in hair_map.items():
            if keyword in concept_lower:
                tags.append(tag)

        expression_map = {
            "angry": "angry expression", "sad": "sad expression", "happy": "happy expression",
            "smiling": "smile", "crying": "tears", "determined": "determined expression",
            "scared": "frightened expression", "serious": "serious expression",
            "surprised": "surprised expression", "thoughtful": "pensive expression",
        }
        for keyword, tag in expression_map.items():
            if keyword in concept_lower:
                tags.append(tag)
                break

        outfit_map = {
            "uniform": "school uniform", "suit": "business suit", "dress": "dress",
            "kimono": "kimono", "armor": "armor", "coat": "coat", "hoodie": "hoodie",
            "cape": "cape", "cloak": "cloak", "jacket": "jacket",
        }
        for keyword, tag in outfit_map.items():
            if keyword in concept_lower:
                tags.append(tag)
                break

        return tags

    @staticmethod
    def _extract_scene_tags(concept: str) -> list[str]:
        """Extract ALL matching location, time, mood, and weather tags from the concept."""
        concept_lower = concept.lower()
        tags: list[str] = []

        location_map = {
            "rooftop": "rooftop", "classroom": "classroom", "school": "school hallway",
            "park": "park", "forest": "forest", "beach": "beach",
            "city": "city street", "alley": "alleyway", "cafe": "cafe interior",
            "restaurant": "restaurant interior", "room": "indoor room",
            "temple": "temple grounds", "shrine": "shrine grounds",
            "arena": "arena", "battlefield": "battlefield",
            "laboratory": "laboratory", "lab": "laboratory", "office": "office",
            "train": "train interior", "station": "train station",
            "hospital": "hospital corridor", "library": "library",
            "bridge": "bridge", "mountain": "mountain scenery",
            "river": "riverside", "castle": "castle", "ruins": "ruins",
            "market": "market street", "harbor": "harbor", "dock": "dock",
            "prison": "prison cell", "tower": "tower", "garden": "garden",
            "balcony": "balcony", "corridor": "corridor", "cave": "cave",
            "desert": "desert landscape", "underwater": "underwater scene",
            "space": "outer space", "sky": "sky background",
        }
        for keyword, tag in location_map.items():
            if keyword in concept_lower:
                tags.append(tag)
                break

        time_map = {
            "night": "night sky, starry sky", "evening": "evening light, orange sky",
            "sunset": "sunset, golden hour", "dawn": "dawn, early morning light",
            "morning": "morning light, clear sky", "twilight": "twilight, dim sky",
            "noon": "bright daylight", "midnight": "midnight, dark sky",
        }
        for keyword, tag in time_map.items():
            if keyword in concept_lower:
                tags.append(tag)
                break

        weather_map = {
            "rain": "rain, wet ground, water droplets",
            "snow": "snow, snowflakes, winter",
            "fog": "foggy atmosphere, mist",
            "storm": "storm clouds, lightning",
            "wind": "wind, flowing hair, flowing clothes",
            "cherry blossom": "cherry blossoms, petals falling",
            "autumn": "autumn leaves, fall colors",
        }
        for keyword, tag in weather_map.items():
            if keyword in concept_lower:
                tags.append(tag)

        mood_map = {
            "neon": "neon lights, neon glow, cyberpunk atmosphere",
            "dark": "dramatic lighting, dark atmosphere",
            "bright": "bright colors, vivid atmosphere",
            "gloomy": "gloomy atmosphere, overcast",
            "mystical": "magical atmosphere, glowing particles",
            "peaceful": "serene atmosphere, calm",
        }
        for keyword, tag in mood_map.items():
            if keyword in concept_lower:
                tags.append(tag)
                break

        return tags

    @staticmethod
    def _composition_tags(shot_type: str) -> list[str]:
        """Map shot type to composition/framing tags."""
        shot_map = {
            "establishing": ["wide shot", "landscape", "scenery focus"],
            "full_body": ["full body", "standing", "full figure"],
            "medium_shot": ["upper body", "cowboy shot"],
            "medium_two_shot": ["upper body", "two people", "facing each other"],
            "close_up": ["close-up", "portrait", "face focus"],
            "dialogue_closeup": ["close-up", "face focus", "talking"],
            "emotional_closeup": ["close-up", "face focus", "emotional"],
            "action_wide": ["dynamic angle", "action pose", "motion blur"],
            "tracking_run": ["dynamic angle", "running", "motion blur"],
            "aerial": ["from above", "bird's eye view", "overhead shot"],
            "silhouette": ["silhouette", "backlighting", "dramatic contrast"],
        }
        return shot_map.get(shot_type, ["upper body", "medium shot"])

    @staticmethod
    def _extract_lighting_tags(concept: str) -> list[str]:
        concept_lower = concept.lower()
        tags: list[str] = []
        lighting_map = {
            "sunset": "warm golden light, long shadows",
            "neon": "neon rim lighting, colorful reflections",
            "moon": "moonlight, cool blue tones",
            "fire": "fire light, warm flickering glow",
            "candle": "candlelight, soft warm glow",
            "spotlight": "spotlight, dramatic beam of light",
            "rain": "diffused light through rain",
        }
        for keyword, tag in lighting_map.items():
            if keyword in concept_lower:
                tags.append(tag)
        if not tags:
            tags.append("cinematic lighting")
        return tags

    @staticmethod
    def _extract_action_tags(concept: str) -> list[str]:
        concept_lower = concept.lower()
        tags: list[str] = []
        action_map = {
            "fight": "fighting stance, dynamic pose",
            "run": "running, dynamic pose",
            "walk": "walking",
            "sit": "sitting",
            "stand": "standing",
            "fly": "floating, levitating",
            "cry": "crying, tears streaming",
            "laugh": "laughing, open mouth",
            "hug": "hugging, embrace",
            "kiss": "kissing",
            "sword": "holding sword, weapon",
            "gun": "holding weapon",
            "magic": "casting spell, magical energy",
            "confess": "looking away, blushing",
            "argue": "confrontation, tense stance",
            "chase": "running, looking back",
        }
        for keyword, tag in action_map.items():
            if keyword in concept_lower:
                tags.append(tag)
                break
        return tags


# ---------------------------------------------------------------------------
# LTXVideoPromptBuilder
# ---------------------------------------------------------------------------

class LTXVideoPromptBuilder:
    """Builds structured LTX-2.3 video prompts as a single flowing paragraph.

    Per the official LTX-2.3 prompting guide:
    - Single flowing paragraph in present tense, 250-350 words
    - 7 chronological time blocks covering the full clip
    - Dialogue in quotation marks, explicit audio/SFX at every block
    - No quality tags (Gemma 3 encoding ignores them)
    - Front-load subject and core action
    """

    def __init__(self, style: VideoStyle = VideoStyle.REALISTIC) -> None:
        self.style = style

    @property
    def _style_prefix(self) -> str:
        sa = get_style_anchor(self.style)
        fa = get_frame_anchor(self.style)
        label = "Anime scene - " if self.style == VideoStyle.ANIMATION else "Cinematic scene - "
        return f"{label}{sa}, {fa}, {WIDESCREEN_CINEMATIC_ANCHOR}"

    def build(
        self,
        concept: str,
        duration_seconds: float,
        characters: list[CharacterCard] | None = None,
    ) -> tuple[str, str]:
        """Return ``(video_prompt, negative_prompt)``."""
        elements = self._extract_scene_elements(concept)
        char_intro = self._character_intro(characters)
        char_detail = self._character_detail(characters, concept)
        ambient = self._infer_ambient(concept)
        secondary_sfx = self._infer_secondary_sfx(concept)
        mood_descriptor = elements["mood"]
        location = elements["location"]
        action = elements["action"]
        dialogue_lines = self._generate_dialogue_lines(concept, characters)

        dur = max(8, int(duration_seconds))
        t1 = max(1, dur * 1 // 7)
        t2 = max(t1 + 1, dur * 2 // 7)
        t3 = max(t2 + 1, dur * 3 // 7)
        t4 = max(t3 + 1, dur * 4 // 7)
        t5 = max(t4 + 1, dur * 5 // 7)
        t6 = max(t5 + 1, dur * 6 // 7)

        blocks = [
            f"{self._style_prefix}.",

            f"(0-{t1}s) Wide establishing shot slowly pans across {location}, "
            f"revealing {char_intro} standing amid the scene, {ambient} filling the soundscape, "
            f"the atmosphere is {mood_descriptor}, camera drifts from left to right capturing the environment "
            f"while {secondary_sfx} punctuate the background.",

            f"({t1}-{t2}s) Medium shot as {char_detail} takes a purposeful step forward into the scene, "
            f"{action}, clothes and hair shift with the movement, fabric rustling softly, "
            f'saying {dialogue_lines[0]}, '
            f"voice carrying weight and conviction, footsteps crunching against the ground surface.",

            f"({t2}-{t3}s) Camera pushes in to a medium close-up, catching the character's face in detail, "
            f"eyes narrowing with intensity, jaw muscles tightening subtly, "
            f"shallow depth of field blurs the background into soft color patches, "
            f"{ambient} continues underneath while a faint {secondary_sfx} rises in the distance, "
            f"the character's breathing is audible, controlled and steady.",

            f'({t3}-{t4}s) Over-the-shoulder angle captures the character glancing sideways, '
            f'saying {dialogue_lines[1]}, '
            f"voice dropping to a low determined register, hands clenching at their sides, "
            f"a gust of wind catches their hair and clothing, the camera tracks the movement smoothly, "
            f"{secondary_sfx} growing louder and more distinct.",

            f"({t4}-{t5}s) Dynamic tracking shot follows the character as they turn and move through the space, "
            f"each step deliberate and purposeful, the environment scrolling behind them, "
            f'{ambient} swelling in intensity, saying {dialogue_lines[2]}, '
            f"the words echoing slightly off the surrounding surfaces, "
            f"camera adjusts height to capture both the character and the expansive backdrop.",

            f"({t5}-{t6}s) Slow dolly-in from medium to tight close-up on the character's eyes, "
            f"which reflect the light of the surroundings, irises detailed and expressive, "
            f'whispering {dialogue_lines[3]}, '
            f"barely above the ambient noise, a single tear or bead of sweat catching the light, "
            f"{secondary_sfx} building to a crescendo.",

            f"({t6}-{dur}s) Final wide shot locks into a static cinematic frame, the character stands centered "
            f"in the composition against the vast {location} backdrop, silhouetted partially by the ambient light, "
            f"{ambient} fades to near-silence with only the faintest {secondary_sfx} remaining, "
            f"a moment of absolute stillness before the scene holds on this final powerful image.",
        ]

        prompt = " ".join(blocks)
        negative = f"{SCENE_NEGATIVE_BASE}, {ANTI_BLUR_NEGATIVE_BLOCK}, {get_video_negative_anchor(self.style)}"
        return prompt, negative

    def _character_intro(self, characters: list[CharacterCard] | None) -> str:
        if not characters:
            return "a determined young protagonist with striking features"
        if len(characters) == 1:
            card = characters[0]
            parts = [card.name or "the protagonist"]
            if card.age_range:
                parts.append(f"a {card.age_range}")
            if card.hairstyle:
                parts.append(f"with {card.hairstyle}")
            if card.eye_color:
                parts.append(f"and {card.eye_color} eyes")
            if card.default_outfits:
                desc = card.default_outfits[0].description[:60].strip()
                if desc:
                    parts.append(f"wearing {desc}")
            return " ".join(parts)
        names = " and ".join(c.name or "an unnamed character" for c in characters[:2])
        return f"{names} facing each other in tense proximity"

    def _character_detail(self, characters: list[CharacterCard] | None, concept: str) -> str:
        if characters and len(characters) >= 1:
            card = characters[0]
            parts = [card.name or "the protagonist"]
            if card.hairstyle:
                parts.append(f"({card.hairstyle})")
            return " ".join(parts)
        concept_lower = concept.lower()
        if any(w in concept_lower for w in ("girl", "woman", "she", "her", "female")):
            return "the young woman"
        if any(w in concept_lower for w in ("boy", "man", "he", "him", "male")):
            return "the young man"
        return "the protagonist"

    @staticmethod
    def _extract_scene_elements(concept: str) -> dict[str, str]:
        concept_lower = concept.lower()
        location_map = {
            "rooftop": "a windswept urban rooftop overlooking the city skyline",
            "school": "a long school corridor with polished floors and tall windows",
            "classroom": "a quiet classroom with rows of desks and afternoon light",
            "city": "a bustling city street lined with towering buildings and signage",
            "alley": "a narrow rain-slicked alleyway between concrete buildings",
            "forest": "a dense forest clearing dappled with shafts of natural light",
            "beach": "a wide stretch of sandy beach with rolling ocean waves",
            "park": "a quiet park with old trees and a winding stone path",
            "temple": "an ancient temple courtyard with stone lanterns and moss",
            "shrine": "a traditional shrine gate surrounded by tall cedar trees",
            "rain": "rain-soaked streets glistening under dim lamplight",
            "neon": "a neon-lit urban sprawl pulsing with electric color",
            "night": "a moonlit landscape under a vast star-filled sky",
        }
        location = "an atmospheric cinematic environment with layered depth and detail"
        for keyword, desc in location_map.items():
            if keyword in concept_lower:
                location = desc
                break

        mood_map = {
            "dark": "tense and foreboding", "sad": "melancholy and reflective",
            "happy": "warm and uplifting", "angry": "volatile and confrontational",
            "mysterious": "enigmatic and suspenseful", "peaceful": "serene and contemplative",
            "intense": "gripping and electrifying", "romantic": "tender and intimate",
        }
        mood = "charged with dramatic tension"
        for keyword, desc in mood_map.items():
            if keyword in concept_lower:
                mood = desc
                break

        action_map = {
            "fight": "bracing for a confrontation with fists raised",
            "run": "breaking into a run with urgency",
            "confess": "reaching out with a trembling hand",
            "argue": "gesturing forcefully while speaking",
            "chase": "sprinting forward with desperate energy",
            "walk": "walking with measured deliberate steps",
            "cry": "wiping tears away with the back of a hand",
        }
        action = "shifting weight forward with quiet resolve"
        for keyword, desc in action_map.items():
            if keyword in concept_lower:
                action = desc
                break

        return {"location": location, "mood": mood, "action": action}

    @staticmethod
    def _infer_ambient(concept: str) -> str:
        concept_lower = concept.lower()
        ambient_map = {
            "rain": "rain pattering steadily against surfaces, wet pavement hissing under footfalls, water dripping from eaves",
            "forest": "rustling leaves in a gentle wind, distant birdsong echoing through the canopy, twigs cracking underfoot",
            "city": "distant city traffic hum, scattered pedestrian footsteps, a car horn blaring far away",
            "street": "steady traffic ambience, crosswalk signals clicking, murmured conversations from passersby",
            "school": "echoing footsteps on tile floors, muffled classroom voices behind closed doors, a distant bell chime",
            "classroom": "pencils scratching on paper, a clock ticking on the wall, chairs scraping against the floor",
            "ocean": "rhythmic crashing waves rolling onto shore, seagull cries overhead, wind whipping across open water",
            "beach": "gentle surf washing over sand, seagull calls, wind rustling through coastal grass",
            "night": "chirping crickets pulsing in the darkness, a gentle night breeze stirring leaves, an owl hooting distantly",
            "temple": "wind chimes ringing softly in the breeze, rustling bamboo stalks, a distant prayer bell resonating",
            "shrine": "wooden wind chimes clinking, gravel crunching underfoot, birds rustling in the trees",
            "neon": "electric buzzing from neon signage, bass-heavy music bleeding from a club, puddles splashing underfoot",
        }
        for keyword, desc in ambient_map.items():
            if keyword in concept_lower:
                return desc
        return "subtle ambient environmental sounds, a faint wind carrying distant echoes, the quiet hum of the surroundings"

    @staticmethod
    def _infer_secondary_sfx(concept: str) -> str:
        concept_lower = concept.lower()
        sfx_map = {
            "rain": "thunder rumbling in the distance",
            "fight": "metallic clashing and sharp impacts",
            "sword": "steel ringing against steel",
            "magic": "a crackling arcane energy hum",
            "fire": "flames roaring and wood popping",
            "explosion": "a deep detonation shockwave",
            "wind": "a high-pitched whistling gust",
            "ocean": "a deep foghorn in the distance",
            "city": "a subway train rumbling underground",
            "neon": "an electrical transformer buzzing",
            "school": "a distant school bell ringing",
        }
        for keyword, desc in sfx_map.items():
            if keyword in concept_lower:
                return desc
        return "a subtle atmospheric sound shifting in the background"

    @staticmethod
    def _generate_dialogue_lines(concept: str, characters: list[CharacterCard] | None) -> list[str]:
        concept_lower = concept.lower()
        char_name = "the character"
        if characters and characters[0].name:
            char_name = characters[0].name

        dialogue_sets = {
            "fight": [
                '"I will not back down from this"',
                '"You have no idea what you are dealing with"',
                '"This ends now, once and for all"',
                '"Remember this moment"',
            ],
            "confess": [
                '"I have been wanting to tell you something for a long time"',
                '"My heart has been racing every time I see you"',
                '"Please, just listen to what I have to say"',
                '"I cannot keep this inside any longer"',
            ],
            "sad": [
                '"Why did it have to end like this"',
                '"I thought we had more time together"',
                '"Some things cannot be undone"',
                '"I will carry this with me forever"',
            ],
            "angry": [
                '"This is unforgivable and you know it"',
                '"I trusted you and you threw it all away"',
                '"Do not even try to explain yourself"',
                '"We are done talking"',
            ],
            "chase": [
                '"We have to keep moving, they are right behind us"',
                '"Do not stop no matter what happens"',
                '"Just a little further and we are safe"',
                '"I will not let them catch us"',
            ],
            "mystery": [
                '"Something about this place feels wrong"',
                '"The answers we are looking for are hidden here"',
                '"Stay close and keep your eyes open"',
                '"This was never a coincidence"',
            ],
        }
        for keyword, lines in dialogue_sets.items():
            if keyword in concept_lower:
                return lines

        return [
            '"We cannot stay here any longer, it is time to move"',
            '"Whatever happens next, I will face it head on"',
            '"This is bigger than any of us realize"',
            '"When this is over, everything will have changed"',
        ]

    @staticmethod
    def _truncate(text: str, max_chars: int) -> str:
        if len(text) <= max_chars:
            return text
        return text[:max_chars].rstrip() + "..."


# ---------------------------------------------------------------------------
# Prompt Quality Gate
# ---------------------------------------------------------------------------

_ANIMATION_REQUIRED_IMAGE_KEYWORDS = {"anime", "2d", "cel-shaded"}
_MIN_IMAGE_TAGS = 12
_WORDS_PER_SECOND = 15


def validate_and_enhance_prompt(
    prompt: str,
    prompt_type: str,
    duration_seconds: float = 20.0,
    style: VideoStyle = VideoStyle.REALISTIC,
) -> tuple[str, list[str]]:
    """Validate a prompt and auto-fix common deficiencies.

    Returns ``(enhanced_prompt, list_of_fixes_applied)``.
    ``prompt_type`` must be ``"image"`` or ``"video"``.
    """
    fixes: list[str] = []

    if prompt_type == "image":
        prompt, fixes = _validate_image_prompt(prompt, style)
    elif prompt_type == "video":
        prompt, fixes = _validate_video_prompt(prompt, duration_seconds)

    return prompt, fixes


def _validate_image_prompt(
    prompt: str, style: VideoStyle = VideoStyle.REALISTIC
) -> tuple[str, list[str]]:
    fixes: list[str] = []
    tags = [t.strip() for t in prompt.split(",") if t.strip()]

    present_lower = {t.lower() for t in tags}

    if style == VideoStyle.ANIMATION:
        missing_style = _ANIMATION_REQUIRED_IMAGE_KEYWORDS - present_lower
        if missing_style:
            prefix_tags = sorted(missing_style)
            tags = prefix_tags + tags
            fixes.append(f"added missing animation style tags: {', '.join(prefix_tags)}")

    quality_tags_set = set(get_quality_tags(style).lower().split(", "))
    if not quality_tags_set & present_lower:
        tags.extend(get_quality_tags(style).split(", "))
        fixes.append("appended quality tail tags")

    if len(tags) < _MIN_IMAGE_TAGS:
        padding = ["detailed background", "cinematic lighting", "depth of field"]
        needed = _MIN_IMAGE_TAGS - len(tags)
        tags.extend(padding[:needed])
        fixes.append(f"padded to {_MIN_IMAGE_TAGS} minimum tags")

    for t in tags:
        words = t.split()
        if len(words) > 6:
            fixes.append("image prompt contains sentence-like tags (should be short tags)")
            break

    return ", ".join(tags), fixes


def _validate_video_prompt(prompt: str, duration_seconds: float) -> tuple[str, list[str]]:
    fixes: list[str] = []
    word_count = len(prompt.split())
    min_words = max(100, int(duration_seconds * _WORDS_PER_SECOND * 0.8))

    if word_count < min_words:
        fixes.append(
            f"video prompt has {word_count} words but needs ~{min_words} for "
            f"{duration_seconds:.0f}s clip (target: {_WORDS_PER_SECOND} words/sec)"
        )

    time_block_pattern = re.compile(r"\(\d+[-–]\d+s?\)")
    time_blocks = time_block_pattern.findall(prompt)
    if len(time_blocks) < 5:
        fixes.append(f"only {len(time_blocks)} time blocks found (expected 7)")

    dialogue_count = prompt.count('"') // 2
    if dialogue_count < 2:
        fixes.append(f"only {dialogue_count} dialogue lines found (expected 4+)")

    sfx_keywords = [
        "footstep", "wind", "rain", "echo", "rustle", "crash", "hum", "buzz",
        "clang", "splash", "thunder", "chirp", "creak", "snap", "whisper",
        "roar", "drip", "thud", "click", "slam", "whoosh", "siren",
    ]
    sfx_count = sum(1 for kw in sfx_keywords if kw in prompt.lower())
    if sfx_count < 3:
        fixes.append(f"only {sfx_count} SFX descriptions found (expected 5+)")

    return prompt, fixes


# ---------------------------------------------------------------------------
# FastPlannerLLMCaller
# ---------------------------------------------------------------------------

class FastPlannerLLMCaller:
    """Wraps the single LLM call used in fast-path scene planning.

    Returns ``(video_prompt, image_prompt, negative_prompt)``.
    On any failure returns ``("", "", "")`` so the caller falls back to the
    deterministic builder classes.
    """

    def __init__(self, style: VideoStyle = VideoStyle.REALISTIC) -> None:
        self.style = style

    async def call(
        self,
        concept: str,
        duration: float,
        char_fragment: str,
        job_id: str,
    ) -> tuple[str, str, str]:
        from video_forge.providers.llm.base import LLMMessage
        from video_forge.providers.llm.registry import get_llm_registry

        llm_input = f"TARGET_DURATION: {duration:.0f} seconds\nScene concept: {concept}"
        if char_fragment:
            llm_input += char_fragment

        import asyncio

        system_prompt = get_fast_planner_system_prompt(self.style)
        try:
            registry = get_llm_registry()
            role = "fast_planner" if registry.has_role("fast_planner") else "planner"
            llm_result, llm_meta = await asyncio.wait_for(
                registry.generate_for_role(
                    role,
                    [LLMMessage(content=llm_input)],
                    system_prompt=system_prompt,
                    job_id=job_id,
                ),
                timeout=120,
            )
            parsed = parse_llm_json(llm_result.content)
            video_prompt = str(parsed.get("video_prompt", "") or "").strip()
            image_prompt = str(parsed.get("image_prompt", "") or "").strip()
            negative_prompt = str(parsed.get("negative_prompt", "") or "").strip()
            model_used = (
                getattr(llm_result, "model", "") or llm_meta.get("actual_model", "fast_planner")
            )
            logger.debug(
                "FastPlannerLLMCaller: model=%s video_words=%d image_tags=%d",
                model_used,
                len(video_prompt.split()),
                image_prompt.count(",") + 1 if image_prompt else 0,
            )
            return video_prompt, image_prompt, negative_prompt
        except asyncio.TimeoutError:
            logger.warning("FastPlannerLLMCaller timed out after 120s — using fallback builders")
            return "", "", ""
        except Exception as exc:
            logger.warning("FastPlannerLLMCaller failed (%s) — using fallback builders", exc)
            return "", "", ""
