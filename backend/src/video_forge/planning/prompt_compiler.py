from __future__ import annotations

import logging
from typing import Any

from video_forge.core.enums import VideoStyle
from video_forge.core.schemas.scene import CharacterBible, LocationBible, SceneBible

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Animation style anchors (Animagine / cel-shaded pipeline)
# ---------------------------------------------------------------------------
ANIME_STYLE_ANCHOR = (
    "2D anime cel-shaded art style, clean sharp linework, vibrant flat colors, "
    "expressive anime eyes, Japanese animation aesthetic, studio-quality anime production, "
    "consistent cel shading with defined ink outlines"
)

SHARP_ANIME_FRAME_ANCHOR = (
    "crisp anime frame, stable character identity, stable costume continuity, "
    "stable prop continuity, coherent background perspective, controlled camera motion"
)

ANIMAGE_SCENE_ANCHOR = (
    "anime screencap, anime scene still, consistent character design, consistent location continuity"
)

ANIMAGE_QUALITY_TAGS = "masterpiece, high score, great score, absurdres"

ANIMAGE_NEGATIVE_PROMPT = (
    "lowres, worst quality, bad quality, blurry, distorted anatomy, extra fingers, extra limbs, "
    "text, watermark, logo, photorealistic, 3d render, live action, western cartoon, nsfw"
)

ANIME_NEGATIVE_ANCHOR = (
    "photorealistic, live action, 3D render, gaussian blur, real human skin texture, "
    "western cartoon, blurry, out of focus, soft focus, photography, "
    "realistic skin pores, film grain, lens flare, depth of field bokeh"
)

# ---------------------------------------------------------------------------
# Realistic style anchors (photorealistic / live-action pipeline)
# ---------------------------------------------------------------------------
REALISTIC_STYLE_ANCHOR = (
    "cinematic photorealistic scene, natural lighting, film-quality production, "
    "detailed skin textures, realistic environment, professional cinematography, "
    "accurate human proportions, lifelike materials and fabrics"
)

SHARP_REALISTIC_FRAME_ANCHOR = (
    "sharp focus, stable character identity, stable costume continuity, "
    "stable prop continuity, coherent background perspective, controlled camera motion"
)

REALISTIC_SCENE_ANCHOR = (
    "cinematic still, photorealistic scene, consistent character design, consistent location continuity"
)

REALISTIC_QUALITY_TAGS = "best quality, high resolution, sharp focus, detailed"

REALISTIC_NEGATIVE_PROMPT = (
    "lowres, worst quality, bad quality, blurry, distorted anatomy, extra fingers, extra limbs, "
    "text, watermark, logo, cartoon, anime, 2d, cel-shaded, flat colors, linework, illustration, "
    "painting, sketch, nsfw"
)

REALISTIC_NEGATIVE_ANCHOR = (
    "cartoon, anime, 2d, cel-shaded, flat colors, linework, illustration, painting, sketch, "
    "manga, comic, cel animation, vibrant flat colors, stylized, abstract, "
    "unrealistic lighting, plastic skin, doll-like"
)

# ---------------------------------------------------------------------------
# Shared anchors
# ---------------------------------------------------------------------------
WIDESCREEN_CINEMATIC_ANCHOR = (
    "cinematic widescreen composition, 16:9 layout, letterbox framing"
)

SCENE_NEGATIVE_BASE = (
    "internal emotional state labels, readable text, visible logos, watermarks, "
    "complex physics, chaotic particle motion, overloaded scene with too many characters, "
    "conflicting lighting sources, multiple art styles in one frame, "
    "static image with no motion, slideshow effect, morphing faces, identity change, "
    "costume change mid-shot, extra limbs, deformed hands, blurry, low quality"
)

ANTI_BLUR_NEGATIVE_BLOCK = (
    "mushy frames, muddy details, blur smear, soft focus haze, "
    "loss of edge definition, unstable costume details, unstable background layout"
)


def get_style_anchor(style: VideoStyle) -> str:
    return ANIME_STYLE_ANCHOR if style == VideoStyle.ANIMATION else REALISTIC_STYLE_ANCHOR


def get_frame_anchor(style: VideoStyle) -> str:
    return SHARP_ANIME_FRAME_ANCHOR if style == VideoStyle.ANIMATION else SHARP_REALISTIC_FRAME_ANCHOR


def get_scene_anchor(style: VideoStyle) -> str:
    return ANIMAGE_SCENE_ANCHOR if style == VideoStyle.ANIMATION else REALISTIC_SCENE_ANCHOR


def get_quality_tags(style: VideoStyle) -> str:
    return ANIMAGE_QUALITY_TAGS if style == VideoStyle.ANIMATION else REALISTIC_QUALITY_TAGS


def get_image_negative(style: VideoStyle) -> str:
    return ANIMAGE_NEGATIVE_PROMPT if style == VideoStyle.ANIMATION else REALISTIC_NEGATIVE_PROMPT


def get_video_negative_anchor(style: VideoStyle) -> str:
    return ANIME_NEGATIVE_ANCHOR if style == VideoStyle.ANIMATION else REALISTIC_NEGATIVE_ANCHOR

SHOT_NEGATIVE_EXTRAS: dict[str, str] = {
    "dialogue_closeup": "distant shot, full body visible, back of head only, no face",
    "reaction": "distant shot, full body visible, no face, blank expression",
    "emotional_closeup": "distant shot, wide angle, blank face, no emotion visible",
    "establishing": "extreme close-up, single face filling frame, tight crop",
    "action_wide": "completely static, frozen pose, no movement at all",
    "tracking_run": "completely static, frozen pose, character standing still, no leg movement",
    "dramatic_zoom": "slow gradual movement, wide shot staying wide, no zoom at all",
    "speed_line": "completely static, frozen pose, no motion blur, no speed effect",
    "pan_across": "locked static frame, extreme close-up, no horizontal movement",
    "aerial": "ground-level shot, extreme close-up, no overhead perspective",
    "character_intro": "back of head only, no reveal, mundane entrance, character already present",
    "power_up": "completely static, no energy effects, no particles, no transformation",
    "silhouette": "fully lit front, no backlighting, no shadow, no dramatic contrast",
}


class PromptCompiler:
    """Builds LTX-2.3-native flowing paragraph prompts from shot data.

    Per the LTX-2.3 prompting guide, prompts should be a single flowing
    paragraph in present tense covering 6 key elements: shot establishment,
    scene setting, action description, character definition, camera movement,
    and audio cues. Quality tags like 'masterpiece' or '8k' are avoided
    because LTX uses Gemma 3 text encoding where they add no value.
    """

    def __init__(self, style: VideoStyle = VideoStyle.REALISTIC) -> None:
        self.style = style

    def compile_shot_prompt(
        self,
        shot_data: dict[str, Any],
        bible: SceneBible,
        prev_shot_summary: str = "",
        backend: str = "ltx23",
        concept: str = "",
        compiled_package: Any = None,
    ) -> tuple[str, str]:
        shot_type = shot_data.get("shot_type", "medium_two_shot")

        context = self._build_context(shot_data, bible, prev_shot_summary, concept=concept)

        if compiled_package and getattr(compiled_package, "prompt_fragments", None):
            existing = context.get("character_detail", "")
            asset_tags = ", ".join(compiled_package.prompt_fragments[:6])
            context["character_detail"] = f"{existing}, {asset_tags}".strip(", ") if existing else asset_tags

        positive = self._build_paragraph(shot_type, context)

        negative = self._compile_negative(shot_type)
        return positive, negative

    def compile_image_prompt(
        self,
        shot_data: dict[str, Any],
        bible: SceneBible,
        *,
        source_role: str = "shot_anchor",
        character_override: CharacterBible | None = None,
        include_quality_tags: bool = True,
        compiled_package: Any = None,
    ) -> tuple[str, str]:
        shot_type = shot_data.get("shot_type", "medium_two_shot")
        primary_char = character_override
        if primary_char is None:
            for name in shot_data.get("characters", []):
                primary_char = bible.character_by_name(name)
                if primary_char:
                    break

        secondary_names = [
            name for name in shot_data.get("characters", [])
            if not primary_char or name.lower() != primary_char.name.lower()
        ]
        location = bible.location
        wardrobe = bible.wardrobe_for(primary_char.name) if primary_char else None

        tags: list[str] = [
            get_scene_anchor(self.style),
            "safe",
            source_role.replace("_", " "),
            shot_type.replace("_", " "),
        ]

        if primary_char:
            tags.extend(filter(None, [
                primary_char.name,
                primary_char.appearance,
                primary_char.hairstyle,
                primary_char.eye_color,
                wardrobe.description if wardrobe and wardrobe.description else primary_char.outfit,
            ]))
        if secondary_names:
            tags.append("supporting characters " + ", ".join(secondary_names))

        tags.extend(filter(None, [
            location.name,
            location.visual_tone,
            ", ".join(location.palette) if location.palette else "",
            ", ".join(location.key_props) if location.key_props else "",
            shot_data.get("character_action", ""),
            shot_data.get("emotional_beat", bible.emotional_tone),
            shot_data.get("camera_language", bible.camera_language),
        ]))

        # Inject asset-derived tags from the compiled shot package.
        if compiled_package and getattr(compiled_package, "prompt_fragments", None):
            tags.extend(compiled_package.prompt_fragments[:8])

        unique_tags: list[str] = []
        seen: set[str] = set()
        for tag in tags:
            cleaned = _safe(tag)
            if not cleaned:
                continue
            key = cleaned.lower()
            if key in seen:
                continue
            seen.add(key)
            unique_tags.append(cleaned)

        if include_quality_tags:
            unique_tags.append(get_quality_tags(self.style))

        negative_parts = [get_image_negative(self.style)]
        shot_extra = SHOT_NEGATIVE_EXTRAS.get(shot_type, "")
        if shot_extra:
            negative_parts.append(shot_extra)
        if location.forbidden_drift_conditions:
            negative_parts.append(", ".join(location.forbidden_drift_conditions))
        if bible.forbidden_drift_conditions:
            negative_parts.append(", ".join(bible.forbidden_drift_conditions))

        return ", ".join(unique_tags), ", ".join(filter(None, negative_parts))

    def _build_paragraph(self, shot_type: str, ctx: dict[str, str]) -> str:
        """Build a flowing paragraph prompt following LTX 6-element structure.

        Every prompt is book-ended with style anchors so the video model
        stays consistent with the chosen visual style throughout.
        The scene's overall narrative is embedded as a grounding sentence so the
        model understands what the scene is about regardless of shot type.
        """
        builder = _PARAGRAPH_BUILDERS.get(shot_type, _build_medium_two_shot)
        core = builder(ctx)

        extra_style = _safe(ctx.get("style_notes", ""))
        style_prefix = f"{get_style_anchor(self.style)}, {get_frame_anchor(self.style)}, {WIDESCREEN_CINEMATIC_ANCHOR}"
        if extra_style and extra_style.lower() not in style_prefix.lower():
            style_prefix = f"{style_prefix}, {extra_style}"

        narrative = _safe(ctx.get("scene_narrative", ""))
        if narrative:
            return f"{style_prefix}. Scene context: {narrative}. {core}"
        return f"{style_prefix}. {core}"

    def _build_context(
        self,
        shot_data: dict[str, Any],
        bible: SceneBible,
        prev_shot_summary: str,
        concept: str = "",
    ) -> dict[str, str]:
        characters_in_shot = shot_data.get("characters", [])
        primary_char = None
        secondary_char = None

        if characters_in_shot:
            primary_char = bible.character_by_name(characters_in_shot[0])
            if len(characters_in_shot) > 1:
                secondary_char = bible.character_by_name(characters_in_shot[1])

        if not primary_char and bible.characters:
            primary_char = bible.characters[0]
            if len(bible.characters) > 1:
                secondary_char = bible.characters[1]

        dialogue_line = shot_data.get("dialogue_line", "")
        narration_line = shot_data.get("narration_line", "")
        emotion = shot_data.get("emotional_beat", bible.emotional_tone)
        action = shot_data.get("character_action", "")
        camera = shot_data.get("camera_language", bible.camera_language)
        motion = shot_data.get("motion_guidance", "")

        loc = bible.location
        scene_narrative = (
            concept.strip()
            or _safe(getattr(bible, "summary", ""))
            or _safe(getattr(bible, "title", ""))
        )

        context: dict[str, str] = {
            "location_name": loc.name,
            "location_desc": loc.prompt_description,
            "location_bg": f"{loc.name}, {loc.description}" if loc.description else loc.name,
            "time_of_day": getattr(loc, "time_of_day", ""),
            "weather": getattr(loc, "weather", ""),
            "lighting": loc.lighting or "soft ambient light",
            "atmosphere": loc.atmosphere or bible.emotional_tone,
            "key_props": ", ".join(getattr(loc, "key_props", []) or []),
            "style_notes": bible.style_notes,
            "emotion": emotion,
            "action": action or "standing naturally",
            "camera_movement": camera,
            "motion_desc": motion or action or "natural movement",
            "body_language": self._infer_body_language(emotion, action),
            "facial_action": self._infer_facial_action(emotion, dialogue_line),
            "gesture": self._infer_gesture(action, emotion),
            "eye_direction": self._infer_eye_direction(shot_data),
            "subtle_motion": self._infer_subtle_motion(emotion),
            "dialogue_line": dialogue_line,
            "narration_line": narration_line,
            "insert_focus": shot_data.get("insert_focus", "important object in scene"),
            "characters_present": "",
            "primary_character": "",
            "primary_name": "",
            "secondary_character": "",
            "secondary_name": "",
            "prev_shot_summary": prev_shot_summary,
            "scene_narrative": scene_narrative,
        }

        if primary_char:
            context["primary_character"] = primary_char.prompt_description
            context["primary_name"] = primary_char.name
        if secondary_char:
            context["secondary_character"] = secondary_char.prompt_description
            context["secondary_name"] = secondary_char.name

        char_descs = []
        if primary_char:
            char_descs.append(primary_char.prompt_description)
        if secondary_char:
            char_descs.append(secondary_char.prompt_description)
        context["characters_present"] = " and ".join(char_descs) if char_descs else "characters"

        return context

    def _compile_negative(self, shot_type: str) -> str:
        neg = f"{SCENE_NEGATIVE_BASE}, {ANTI_BLUR_NEGATIVE_BLOCK}, {get_video_negative_anchor(self.style)}"
        extra = SHOT_NEGATIVE_EXTRAS.get(shot_type, "")
        if extra:
            neg = f"{neg}, {extra}"
        return neg

    def _infer_body_language(self, emotion: str, action: str) -> str:
        emotion_map = {
            "angry": "tense posture with clenched fists",
            "sad": "slumped shoulders with head slightly bowed",
            "happy": "relaxed open posture with easy stance",
            "nervous": "fidgeting and shifting weight between feet",
            "determined": "straight posture with firm forward stance",
            "surprised": "leaning back slightly with widened stance",
            "fearful": "defensive posture with arms drawn close",
            "calm": "relaxed natural posture with steady breathing",
        }
        if action:
            return action
        for key, desc in emotion_map.items():
            if key in emotion.lower():
                return desc
        return "natural posture with subtle breathing"

    def _infer_facial_action(self, emotion: str, dialogue: str) -> str:
        parts = []
        emotion_faces = {
            "angry": "furrowed brows and intense narrowed eyes",
            "sad": "downcast eyes with a slight frown",
            "happy": "a soft warm smile with bright eyes",
            "nervous": "darting eyes and tightly pressed lips",
            "determined": "a focused piercing gaze with set jaw",
            "surprised": "wide eyes and raised brows",
            "fearful": "wide eyes with trembling lips",
            "calm": "a relaxed expression with gentle gaze",
        }
        for key, desc in emotion_faces.items():
            if key in emotion.lower():
                parts.append(desc)
                break
        if not parts:
            parts.append("an expressive face")
        if dialogue:
            parts.append("mouth moving naturally while speaking")
        return ", ".join(parts)

    def _infer_gesture(self, action: str, emotion: str) -> str:
        if action and any(w in action.lower() for w in ["point", "reach", "grab", "hold", "wave"]):
            return action
        gesture_map = {
            "angry": "clenching a fist or pointing accusingly",
            "sad": "a hand pressed to the chest or wiping an eye",
            "explaining": "gesturing with open hands while speaking",
            "nervous": "wringing hands or touching hair nervously",
        }
        for key, desc in gesture_map.items():
            if key in emotion.lower() or key in (action or "").lower():
                return desc
        return "natural hand gestures"

    def _infer_eye_direction(self, shot_data: dict[str, Any]) -> str:
        if shot_data.get("dialogue_line"):
            return "looking directly at the conversation partner"
        return "looking ahead thoughtfully"

    def _infer_subtle_motion(self, emotion: str) -> str:
        motion_map = {
            "sad": "slight trembling as a tear forms",
            "angry": "jaw clenching with nostrils flaring",
            "happy": "eyes brightening as the smile widens",
            "nervous": "a visible swallow and slight eye twitch",
            "surprised": "eyes widening slowly in realization",
        }
        for key, desc in motion_map.items():
            if key in emotion.lower():
                return desc
        return "subtle breathing and natural micro-expressions"


def _safe(val: str) -> str:
    """Return val stripped or empty string — prevents None from leaking."""
    return (val or "").strip()


# ---------------------------------------------------------------------------
# Existing 9 builders — rewritten per the LTX-2.3 prompting guide for richer
# cinematography terms, temporal flow, post-movement descriptions, audio cues,
# depth-of-field / film characteristics, and physical emotional cues.
# ---------------------------------------------------------------------------

def _build_establishing(ctx: dict[str, str]) -> str:
    s = []
    time_weather = ""
    if _safe(ctx["time_of_day"]) and _safe(ctx["weather"]):
        time_weather = f" during a {ctx['weather']} {ctx['time_of_day']}"
    elif _safe(ctx["time_of_day"]):
        time_weather = f" during {ctx['time_of_day']}"

    s.append(
        f"A wide cinematic establishing shot slowly reveals {ctx['location_desc']}{time_weather}, "
        f"the frame stretching across foreground textures to distant background layers."
    )
    if _safe(ctx["lighting"]):
        s.append(
            f"{ctx['lighting']} washes over every surface, casting long shadows "
            f"that define the depth of the environment."
        )
    if _safe(ctx["atmosphere"]):
        s.append(
            f"Visible atmospheric effects — {ctx['atmosphere']} — drift through the air, "
            f"with {ctx.get('key_props', 'environmental details')} grounding the scene."
        )
    if _safe(ctx["characters_present"]) and ctx["characters_present"] != "characters":
        s.append(
            f"In the distance, {ctx['characters_present']} are gradually revealed "
            f"as small figures within the vast setting."
        )
    s.append(
        f"The camera {ctx['camera_movement'] or 'pans slowly left to right across the full landscape'}, "
        f"coming to rest on the central focal point of the environment."
    )
    s.append(
        f"Ambient sounds of {_ambient_for_location(ctx)} fill the air, "
        f"establishing the acoustic space of the scene."
    )
    return " ".join(s)


def _build_medium_two_shot(ctx: dict[str, str]) -> str:
    s = []
    primary = ctx.get("primary_name") or "The first character"
    s.append(
        f"A medium shot frames {ctx['primary_character'] or 'the main character'} "
        f"and {ctx['secondary_character'] or 'the other character'} together from the waist up, "
        f"their spatial relationship visible against {ctx['location_bg']}."
    )
    s.append(
        f"{ctx['lighting']} illuminates both figures, casting subtle shadows that "
        f"emphasize the distance and dynamic between them."
    )
    s.append(
        f"{primary} gradually shifts into {ctx['body_language']}, "
        f"displaying {ctx['facial_action']} as clothing and hair settle with the movement."
    )
    if _safe(ctx["dialogue_line"]):
        s.append(
            f'{primary} speaks: "{ctx["dialogue_line"]}", '
            f"mouth moving naturally while {ctx['gesture']}, "
            f"the words carrying clear intent."
        )
    else:
        s.append(
            f"Both characters interact with {ctx['motion_desc']}, "
            f"their body language gradually reflecting the {ctx['emotion']} mood "
            f"through posture shifts and micro-gestures."
        )
    s.append(
        f"The camera {ctx['camera_movement'] or 'holds steady at medium distance with shallow depth of field'}, "
        f"keeping both figures in focus."
    )
    s.append(f"Soft {_ambient_for_location(ctx)} underscores the moment.")
    return " ".join(s)


def _build_dialogue_closeup(ctx: dict[str, str]) -> str:
    s = []
    name = ctx.get("primary_name") or "The character"
    s.append(
        f"A tight close-up with shallow depth of field isolates "
        f"{ctx['primary_character'] or 'the speaking character'}, "
        f"framed from the shoulders up, the blurred background of {ctx['location_bg']} "
        f"creating cinematic separation."
    )
    s.append(
        f"{name} displays {ctx['facial_action']}, every micro-expression rendered "
        f"in detail — the {ctx['emotion']} emotion visible in the tension of the jaw, "
        f"the brightness of the eyes, and the set of the brows."
    )
    if _safe(ctx["dialogue_line"]):
        s.append(
            f'{name} speaks aloud: "{ctx["dialogue_line"]}", '
            f"lips and mouth moving with natural articulation, "
            f"while {ctx['gesture']}."
        )
    else:
        s.append(
            f"{name} speaks animatedly, mouth moving with fluid lip sync, "
            f"while {ctx['gesture']} emphasizes each word."
        )
    s.append(
        f"{ctx['lighting']} falls across the face at an angle, catching the "
        f"texture of the skin and the glint in the eyes."
    )
    s.append(
        f"The camera {ctx['camera_movement'] or 'slowly dollies in toward the face over several seconds'}, "
        f"settling into an intimate framing where only the face fills the frame."
    )
    s.append(
        f"The voice resonates clearly above {_ambient_for_location(ctx)}, "
        f"each syllable distinct."
    )
    return " ".join(s)


def _build_over_shoulder(ctx: dict[str, str]) -> str:
    s = []
    primary = ctx.get("primary_name") or "The character facing camera"
    secondary = ctx.get("secondary_name") or "the other character"
    s.append(
        f"An over-the-shoulder shot frames {secondary}'s shoulder and hair in the soft "
        f"foreground blur, while {ctx['primary_character'] or primary} faces the camera "
        f"in sharp focus within {ctx['location_bg']}."
    )
    s.append(
        f"{primary} gradually reveals {ctx['facial_action']}, "
        f"the {ctx['emotion']} mood building visibly in the set of the jaw and gaze."
    )
    if _safe(ctx["dialogue_line"]):
        s.append(
            f'{primary} responds: "{ctx["dialogue_line"]}", '
            f"weight shifting forward slightly with {ctx['gesture']}."
        )
    else:
        s.append(
            f"{primary} {ctx['action']}, the spatial depth between the two figures "
            f"reinforcing the conversational tension."
        )
    s.append(
        f"{ctx['lighting']} sculpts both figures, rim-lighting the foreground "
        f"shoulder while fully illuminating the speaker's face."
    )
    s.append(
        f"The camera {ctx['camera_movement'] or 'holds steady with rack focus shifting subtly between the two characters'}, "
        f"the background figure softening as the speaker sharpens."
    )
    s.append(f"Ambient {_ambient_for_location(ctx)} sits softly beneath the dialogue.")
    return " ".join(s)


def _build_reaction(ctx: dict[str, str]) -> str:
    s = []
    name = ctx.get("primary_name") or "The character"
    s.append(
        f"A quick close-up reaction shot snaps to {ctx['primary_character'] or 'the character'}, "
        f"catching the exact moment emotion shifts across the face in {ctx['location_bg']}."
    )
    s.append(
        f"{name}'s eyes are {ctx['eye_direction']}, pupils dilating slightly, "
        f"showing {ctx['subtle_motion']} over the span of a heartbeat."
    )
    s.append(
        f"The {ctx['emotion']} response becomes visible through {ctx['facial_action']}, "
        f"accompanied by {ctx['body_language']} that ripples through the shoulders and hands."
    )
    s.append(
        f"{ctx['lighting']} catches the moisture in the eyes and the tension "
        f"in the facial muscles."
    )
    s.append(
        f"The camera {ctx['camera_movement'] or 'holds tight with no movement, letting the expression speak'}."
    )
    s.append(
        f"A beat of weighted silence hangs in the air, punctuated only by "
        f"{_ambient_for_location(ctx)}."
    )
    return " ".join(s)


def _build_insert(ctx: dict[str, str]) -> str:
    s = []
    s.append(
        f"A macro insert shot with extreme shallow depth of field isolates "
        f"{ctx['insert_focus']} in razor-sharp detail within {ctx['location_bg']}, "
        f"the background dissolving into a bokeh wash of color."
    )
    s.append(
        f"{ctx['lighting']} plays across the surface, emphasizing every texture — "
        f"scratches, grain, reflections — while the {ctx['atmosphere']} mood "
        f"permeates the color temperature."
    )
    s.append(
        f"The camera {ctx['camera_movement'] or 'racks focus slowly from background to foreground, settling on the detail'}, "
        f"the object becoming the clearest element in the frame."
    )
    s.append(
        f"The ambient sound of {_ambient_for_location(ctx)} continues softly, "
        f"blending with the quiet immediate sounds of the object."
    )
    return " ".join(s)


def _build_action_wide(ctx: dict[str, str]) -> str:
    s = []
    name = ctx.get("primary_name") or "The character"
    s.append(
        f"A dynamic wide shot with a low camera angle captures "
        f"{ctx['primary_character'] or 'the character'} in full-body motion "
        f"across {ctx['location_desc']}, dust and particles lifting from the ground."
    )
    s.append(
        f"{name} {ctx['action']}, body moving with explosive force, "
        f"clothing and hair trailing with the momentum as {ctx['motion_desc']} "
        f"unfolds over several seconds."
    )
    s.append(
        f"The {ctx['emotion']} intensity radiates through {ctx['body_language']}, "
        f"every muscle group engaged and visible."
    )
    s.append(
        f"The camera {ctx['camera_movement'] or 'tracks dynamically alongside the action with handheld energy'}, "
        f"catching motion blur on the fastest movements while {ctx['lighting']} "
        f"rakes across the scene."
    )
    s.append(
        f"Impact sounds, fabric whipping, and the rush of movement cut through "
        f"{_ambient_for_location(ctx)}."
    )
    return " ".join(s)


def _build_transition(ctx: dict[str, str]) -> str:
    s = []
    s.append(
        f"A lingering transition shot drifts slowly across {ctx['location_desc']}, "
        f"the {ctx['atmosphere']} atmosphere settling as the moment fades."
    )
    if _safe(ctx["lighting"]):
        s.append(
            f"The {ctx['lighting']} shifts gradually, the color temperature changing "
            f"to mark a passage in mood or time."
        )
    if _safe(ctx["key_props"]):
        s.append(
            f"Environmental details — {ctx['key_props']} — catch the light briefly "
            f"before passing out of frame."
        )
    s.append(
        f"The camera {ctx['camera_movement'] or 'pulls back slowly with a gentle crane movement'}, "
        f"the framing widening to release the previous scene's tension."
    )
    s.append(
        f"The sounds of {_ambient_for_location(ctx)} fade gradually into quiet, "
        f"creating a seamless acoustic bridge."
    )
    return " ".join(s)


def _build_emotional_closeup(ctx: dict[str, str]) -> str:
    s = []
    name = ctx.get("primary_name") or "The character"
    s.append(
        f"An extreme close-up lingers on {ctx['primary_character'] or 'the character'}, "
        f"filling the frame with the face, the background of {ctx['location_bg']} "
        f"dissolving into a soft painterly blur with shallow depth of field."
    )
    s.append(
        f"{name}'s eyes are the focal point — {ctx['subtle_motion']}, "
        f"with {ctx['facial_action']} playing across the features in slow, deliberate waves."
    )
    if _safe(ctx["dialogue_line"]):
        s.append(
            f'{name} whispers: "{ctx["dialogue_line"]}", '
            f"lips barely moving, voice trembling with raw emotion."
        )
    s.append(
        f"The {ctx['lighting']} casts a soft, diffused glow across the face, "
        f"catching the moisture on eyelashes and the tension along the jawline."
    )
    s.append(
        f"The camera {ctx['camera_movement'] or 'holds perfectly still for several seconds, letting the emotion breathe'}, "
        f"the stillness itself becoming part of the storytelling."
    )
    s.append(
        f"Near-silence surrounds the moment, broken only by the quiet sound of "
        f"breathing and distant {_ambient_for_location(ctx)}."
    )
    return " ".join(s)


# ---------------------------------------------------------------------------
# 8 new builders for the added anime-specific shot types
# ---------------------------------------------------------------------------

def _build_tracking_run(ctx: dict[str, str]) -> str:
    s = []
    name = ctx.get("primary_name") or "The character"
    s.append(
        f"A tracking shot runs alongside {ctx['primary_character'] or 'the character'} "
        f"at full sprint through {ctx['location_desc']}, "
        f"the camera matching pace with the runner's stride."
    )
    s.append(
        f"{name}'s legs pump rhythmically, arms cutting through the air, "
        f"hair and clothing streaming backward with the velocity, "
        f"face showing {ctx['facial_action']}."
    )
    s.append(
        f"The background of {ctx['location_bg']} blurs with motion parallax — "
        f"foreground objects streak past while distant elements scroll more slowly, "
        f"under {ctx['lighting']}."
    )
    s.append(
        f"The camera {ctx['camera_movement'] or 'tracks at a low angle alongside the runner, gradually pulling ahead'}, "
        f"the framing widening to show the path stretching out ahead."
    )
    s.append(
        f"Rapid footfalls, heavy breathing, and the rush of wind fill the audio "
        f"over {_ambient_for_location(ctx)}."
    )
    return " ".join(s)


def _build_dramatic_zoom(ctx: dict[str, str]) -> str:
    s = []
    name = ctx.get("primary_name") or "The character"
    s.append(
        f"A sudden dramatic zoom snaps from a medium framing into an extreme "
        f"close-up of {ctx['primary_character'] or 'the character'} in {ctx['location_bg']}, "
        f"the background compressing rapidly with the zoom."
    )
    s.append(
        f"{name}'s {ctx['facial_action']} fills the frame as the zoom completes — "
        f"pupils contracting, the {ctx['emotion']} realization hitting visibly, "
        f"every pore and strand of hair razor-sharp."
    )
    s.append(
        f"{ctx['lighting']} catches the flash of emotion at the moment of impact, "
        f"rim light outlining the profile."
    )
    s.append(
        f"The camera {ctx['camera_movement'] or 'zooms in rapidly over one second, locking onto the eyes'}, "
        f"settling into a held close-up that traps the intensity."
    )
    s.append(
        f"A sharp percussive sound accent punctuates the zoom, then fades to "
        f"{_ambient_for_location(ctx)}."
    )
    return " ".join(s)


def _build_speed_line(ctx: dict[str, str]) -> str:
    s = []
    name = ctx.get("primary_name") or "The character"
    s.append(
        f"A high-velocity action shot captures {ctx['primary_character'] or 'the character'} "
        f"mid-dash through {ctx['location_desc']}, radial motion blur streaking "
        f"outward from the center of the frame."
    )
    s.append(
        f"{name} launches forward with {ctx['action']}, body angled aggressively, "
        f"clothing and hair blown back in sharp diagonal lines by the sheer speed, "
        f"face locked in {ctx['facial_action']}."
    )
    s.append(
        f"The environment reduces to streaked colors and light under {ctx['lighting']}, "
        f"only the character remaining in sharp focus at the center."
    )
    s.append(
        f"The camera {ctx['camera_movement'] or 'tracks at high speed with slight handheld shake'}, "
        f"the frame vibrating with kinetic energy."
    )
    s.append(
        f"A whooshing rush of displaced air and a sharp impact sound layer over "
        f"{_ambient_for_location(ctx)}."
    )
    return " ".join(s)


def _build_pan_across(ctx: dict[str, str]) -> str:
    s = []
    s.append(
        f"A slow panoramic shot sweeps horizontally across {ctx['location_desc']}, "
        f"revealing the full breadth of the environment from left to right."
    )
    s.append(
        f"{ctx['lighting']} paints the scene as it gradually unfolds — textures "
        f"of surfaces, the color palette of the setting, and {ctx.get('key_props', 'environmental details')} "
        f"passing through the frame in sequence."
    )
    if _safe(ctx["atmosphere"]):
        s.append(
            f"Visible {ctx['atmosphere']} drifts through the air, caught in the light, "
            f"adding depth and dimension to each layer of the scene."
        )
    if _safe(ctx["characters_present"]) and ctx["characters_present"] != "characters":
        s.append(
            f"Partway through the pan, {ctx['characters_present']} come into view, "
            f"positioned naturally within the environment."
        )
    s.append(
        f"The camera {ctx['camera_movement'] or 'pans steadily from left to right on a smooth track'}, "
        f"coming to rest on the scene's visual anchor point."
    )
    s.append(
        f"A rich layer of {_ambient_for_location(ctx)} builds steadily as the "
        f"environment is revealed."
    )
    return " ".join(s)


def _build_aerial(ctx: dict[str, str]) -> str:
    s = []
    s.append(
        f"An overhead aerial shot looks straight down upon {ctx['location_desc']}, "
        f"the geometry of the environment laid out in a bird's-eye pattern."
    )
    if _safe(ctx["characters_present"]) and ctx["characters_present"] != "characters":
        s.append(
            f"From above, {ctx['characters_present']} appear as small but distinct figures, "
            f"their positions and spacing revealing the relationship between them."
        )
    s.append(
        f"{ctx['lighting']} casts defined shadows downward, mapping the topography "
        f"of the scene and highlighting {ctx.get('key_props', 'structural features')}."
    )
    if _safe(ctx["atmosphere"]):
        s.append(
            f"Wisps of {ctx['atmosphere']} are visible from above, drifting across "
            f"the scene and adding a sense of scale."
        )
    s.append(
        f"The camera {ctx['camera_movement'] or 'descends slowly in a vertical crane movement, the ground growing closer'}, "
        f"the overhead perspective gradually resolving into recognizable detail."
    )
    s.append(
        f"Wind and the broad, open-air quality of {_ambient_for_location(ctx)} "
        f"dominate the soundscape."
    )
    return " ".join(s)


def _build_character_intro(ctx: dict[str, str]) -> str:
    s = []
    name = ctx.get("primary_name") or "The character"
    s.append(
        f"A dramatic low-angle reveal shot tilts upward to introduce "
        f"{ctx['primary_character'] or 'the character'} standing in {ctx['location_bg']}, "
        f"the camera starting at ground level near the feet."
    )
    s.append(
        f"The tilt gradually reveals {name} in full — boots, clothing fabric catching the light, "
        f"hands at rest or poised, then the torso and finally the face with {ctx['facial_action']}, "
        f"hair moving in a gentle breeze."
    )
    s.append(
        f"{ctx['lighting']} rims the figure from behind, creating a glowing outline "
        f"that separates {name} from the {ctx['atmosphere']} background."
    )
    s.append(
        f"The camera {ctx['camera_movement'] or 'tilts upward slowly over three seconds, then holds on the face'}, "
        f"framing the character as a commanding presence."
    )
    s.append(
        f"A low dramatic hum and the stir of wind punctuate the entrance, "
        f"mixing with {_ambient_for_location(ctx)}."
    )
    return " ".join(s)


def _build_power_up(ctx: dict[str, str]) -> str:
    s = []
    name = ctx.get("primary_name") or "The character"
    s.append(
        f"A medium shot centers on {ctx['primary_character'] or 'the character'} "
        f"in {ctx['location_bg']} as energy begins to radiate outward from the body, "
        f"particles of light rising from the ground."
    )
    s.append(
        f"{name}'s stance widens, fists clenching, as {ctx['facial_action']} "
        f"intensifies — eyes glowing, hair lifting and crackling with energy, "
        f"clothing rippling outward from an invisible force."
    )
    s.append(
        f"The surrounding environment responds: dust spirals upward, small debris lifts, "
        f"and the {ctx['lighting']} shifts to a brighter, more saturated color temperature "
        f"that floods the frame."
    )
    s.append(
        f"The camera {ctx['camera_movement'] or 'circles slowly around the character as the energy peaks'}, "
        f"the rotation adding to the building intensity."
    )
    s.append(
        f"A rising tonal hum builds to a crescendo, mixed with crackling energy sounds "
        f"that overpower {_ambient_for_location(ctx)}."
    )
    return " ".join(s)


def _build_silhouette(ctx: dict[str, str]) -> str:
    s = []
    name = ctx.get("primary_name") or "The character"
    s.append(
        f"A wide shot frames {ctx['primary_character'] or 'the character'} as a stark "
        f"silhouette against a vivid backlit sky or bright background in "
        f"{ctx['location_bg']}, the figure rendered entirely in dark outline."
    )
    s.append(
        f"Only the contour of {name} is visible — the posture, the shape of hair "
        f"and clothing, and the pose of {ctx['body_language']} — "
        f"communicating the {ctx['emotion']} mood through pure form."
    )
    s.append(
        f"The backlighting source burns intensely — {ctx['lighting']} — "
        f"casting rays around the figure's edges and flooding the upper frame."
    )
    if _safe(ctx["atmosphere"]):
        s.append(
            f"Particles of {ctx['atmosphere']} catch the backlight, glowing as they "
            f"drift across the silhouetted figure."
        )
    s.append(
        f"The camera {ctx['camera_movement'] or 'holds static, the stillness amplifying the dramatic weight of the image'}."
    )
    s.append(
        f"A quiet, resonant tone underscores the visual, blending with "
        f"{_ambient_for_location(ctx)}."
    )
    return " ".join(s)


# ---------------------------------------------------------------------------
# Ambient audio helper — expanded with more location and weather variants
# ---------------------------------------------------------------------------

def _ambient_for_location(ctx: dict[str, str]) -> str:
    location = ctx.get("location_name", "").lower()
    weather = ctx.get("weather", "").lower()
    time_val = ctx.get("time_of_day", "").lower()

    if "forest" in location or "garden" in location or "park" in location:
        base = "rustling leaves, creaking branches, and distant birdsong"
    elif "school" in location or "classroom" in location or "hallway" in location:
        base = "echoing footsteps on hard flooring, muffled chatter behind walls, and distant bell tones"
    elif "street" in location or "city" in location or "alley" in location:
        base = "distant traffic hum, occasional horn blasts, and scattered footsteps on pavement"
    elif "rooftop" in location or "balcony" in location:
        base = "open-air wind and distant city murmur rising from below"
    elif "beach" in location or "ocean" in location or "shore" in location:
        base = "rhythmic crashing waves, wet sand fizzing, and distant seagull calls"
    elif "temple" in location or "shrine" in location:
        base = "wind chimes, rustling bamboo, and the soft creak of wooden structures"
    elif "cave" in location or "tunnel" in location or "underground" in location:
        base = "dripping water echoing off stone walls and a low resonant hum"
    elif "arena" in location or "stadium" in location or "battlefield" in location:
        base = "wind sweeping across open ground and the distant creak of structures"
    elif "room" in location or "apartment" in location or "house" in location or "interior" in location:
        base = "muffled ambient hum, the tick of a clock, and soft creaking floorboards"
    elif "rain" in weather:
        base = "steady rainfall pattering on surfaces and water running off edges"
    elif "night" in time_val:
        base = "chirping crickets, a gentle night breeze, and distant nocturnal sounds"
    elif "morning" in time_val or "dawn" in time_val:
        base = "early-morning birdsong, a soft breeze through foliage, and dew dripping"
    elif "sunset" in time_val or "evening" in time_val:
        base = "cicadas, a warm evening breeze, and the ambient hum of dusk"
    else:
        base = "the natural sounds of the surrounding environment"

    if "rain" in weather and "rain" not in base:
        base = f"gentle rain mixed with {base}"
    if "wind" in weather or "storm" in weather:
        base = f"gusting wind alongside {base}"
    if "snow" in weather:
        base = f"muted snowfall and crunching frost alongside {base}"

    return base


# ---------------------------------------------------------------------------
# Builder registry — maps shot_type string keys to builder functions
# ---------------------------------------------------------------------------

_PARAGRAPH_BUILDERS: dict[str, Any] = {
    "establishing": _build_establishing,
    "medium_two_shot": _build_medium_two_shot,
    "dialogue_closeup": _build_dialogue_closeup,
    "over_shoulder": _build_over_shoulder,
    "reaction": _build_reaction,
    "insert": _build_insert,
    "action_wide": _build_action_wide,
    "transition": _build_transition,
    "emotional_closeup": _build_emotional_closeup,
    "tracking_run": _build_tracking_run,
    "dramatic_zoom": _build_dramatic_zoom,
    "speed_line": _build_speed_line,
    "pan_across": _build_pan_across,
    "aerial": _build_aerial,
    "character_intro": _build_character_intro,
    "power_up": _build_power_up,
    "silhouette": _build_silhouette,
}
