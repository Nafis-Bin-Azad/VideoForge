from __future__ import annotations

from pydantic import BaseModel, Field


class WardrobeChoice(BaseModel):
    character_name: str
    outfit_name: str = ""
    description: str = ""
    tags: list[str] = Field(default_factory=list)


class SceneContinuityRule(BaseModel):
    rule: str
    severity: str = "must"
    category: str = "general"


class DialogueLine(BaseModel):
    speaker: str
    text: str
    emotion: str = "neutral"
    action: str = ""
    shot_hint: str = ""
    subtitle_text: str = ""
    voice_direction: str = ""


class CharacterBible(BaseModel):
    name: str
    appearance: str = ""
    outfit: str = ""
    hairstyle: str = ""
    eye_color: str = ""
    distinguishing_features: str = ""
    emotional_baseline: str = "calm"
    body_type: str = ""
    voice_id: str = "default"
    reference_image_paths: list[str] = Field(default_factory=list)
    character_id: str = ""
    registry_tags: list[str] = Field(default_factory=list)
    personality_tags: list[str] = Field(default_factory=list)
    outfit_variants: list[str] = Field(default_factory=list)
    expression_pack: list[str] = Field(default_factory=list)
    pose_pack: list[str] = Field(default_factory=list)
    lora_name: str = ""
    lora_strength: float = 1.0

    @property
    def prompt_description(self) -> str:
        parts = [self.name]
        if self.appearance:
            parts.append(self.appearance)
        if self.hairstyle:
            parts.append(f"{self.hairstyle} hair")
        if self.eye_color:
            parts.append(f"{self.eye_color} eyes")
        if self.outfit:
            parts.append(f"wearing {self.outfit}")
        if self.distinguishing_features:
            parts.append(self.distinguishing_features)
        return ", ".join(parts)


class LocationBible(BaseModel):
    name: str
    description: str = ""
    time_of_day: str = "afternoon"
    weather: str = "clear"
    lighting: str = "natural"
    atmosphere: str = ""
    key_props: list[str] = Field(default_factory=list)
    palette: list[str] = Field(default_factory=list)
    visual_tone: str = ""
    alternate_angle_notes: list[str] = Field(default_factory=list)
    forbidden_drift_conditions: list[str] = Field(default_factory=list)
    reference_image_path: str = ""

    @property
    def prompt_description(self) -> str:
        parts = [self.name]
        if self.description:
            parts.append(self.description)
        parts.append(f"{self.time_of_day} lighting")
        if self.weather != "clear":
            parts.append(self.weather)
        if self.atmosphere:
            parts.append(self.atmosphere)
        if self.key_props:
            parts.append(", ".join(self.key_props))
        return ", ".join(parts)


class SceneBible(BaseModel):
    title: str
    summary: str = ""
    location: LocationBible
    characters: list[CharacterBible] = Field(default_factory=list)
    emotional_tone: str = "dramatic"
    emotional_arc: list[str] = Field(default_factory=list)
    dialogue_tone: str = ""
    scene_type: str = "dialogue"
    dialogue_plan: list[DialogueLine] = Field(default_factory=list)
    camera_language: str = "cinematic direction"
    style_notes: str = "cinematic, high quality production"
    visual_tone: str = ""
    palette: list[str] = Field(default_factory=list)
    environment_props: list[str] = Field(default_factory=list)
    wardrobe_choices: list[WardrobeChoice] = Field(default_factory=list)
    continuity_rules: list[str] = Field(default_factory=list)
    continuity_policy: list[SceneContinuityRule] = Field(default_factory=list)
    forbidden_drift_conditions: list[str] = Field(default_factory=list)
    shot_count_hint: int = 5

    def character_by_name(self, name: str) -> CharacterBible | None:
        for c in self.characters:
            if c.name.lower() == name.lower():
                return c
        return None

    def wardrobe_for(self, name: str) -> WardrobeChoice | None:
        for outfit in self.wardrobe_choices:
            if outfit.character_name.lower() == name.lower():
                return outfit
        return None
