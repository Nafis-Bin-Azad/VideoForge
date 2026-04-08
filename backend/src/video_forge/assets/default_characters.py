from __future__ import annotations

from video_forge.core.schemas.asset import (
    CharacterCard,
    ExpressionPreset,
    OutfitVariant,
    PosePreset,
)


def get_default_character_blueprints() -> list[CharacterCard]:
    return [
        CharacterCard(
            name="Aiko Hoshina",
            description="An energetic schoolgirl lead with bright expressions and a fearless streak.",
            age_range="late teen",
            gender_presentation="feminine",
            hairstyle="long chestnut twin tails with loose ribbon ties",
            eye_color="amber",
            default_prompt_tokens=[
                "aiko hoshina",
                "energetic schoolgirl",
                "long chestnut twin tails",
                "amber eyes",
            ],
            default_outfits=[
                OutfitVariant(
                    name="school uniform",
                    description="navy sailor uniform with cream trim, red ribbon, pleated skirt",
                    tags=["school", "lead", "default"],
                    default_for_modes=["user_scene", "ai_assisted", "character_driven"],
                )
            ],
            alternate_outfits=[
                OutfitVariant(
                    name="casual hoodie",
                    description="oversized coral hoodie, dark shorts, striped socks",
                    tags=["casual", "comfort"],
                ),
                OutfitVariant(
                    name="festival yukata",
                    description="peach floral yukata with a soft gold obi",
                    tags=["festival", "special"],
                ),
            ],
            personality_tags=["energetic", "impulsive", "warm", "determined"],
            expression_pack=[
                ExpressionPreset(name="bright grin", prompt_tags=["smile", "sparkling eyes"]),
                ExpressionPreset(name="stubborn glare", prompt_tags=["pout", "determined stare"]),
                ExpressionPreset(name="teary resolve", prompt_tags=["watery eyes", "steady mouth"]),
            ],
            pose_pack=[
                PosePreset(name="forward lean", prompt_tags=["leaning forward", "animated hands"]),
                PosePreset(name="hands on hips", prompt_tags=["confident stance"]),
                PosePreset(name="booth sit", prompt_tags=["seated in booth", "one hand on table"]),
            ],
            default_voice_style="youthful bright alto",
            source_type="builtin",
            is_builtin=True,
            builtin_slug="aiko-hoshina",
            registry_tags=["lead", "schoolgirl", "default-cast"],
        ),
        CharacterCard(
            name="Ren Takase",
            description="A quiet serious male lead who carries calm intensity even in stillness.",
            age_range="late teen",
            gender_presentation="masculine",
            hairstyle="short indigo hair swept neatly to one side",
            eye_color="steel blue",
            default_prompt_tokens=[
                "ren takase",
                "serious male lead",
                "short indigo hair",
                "steel blue eyes",
            ],
            default_outfits=[
                OutfitVariant(
                    name="school blazer",
                    description="charcoal school blazer, loosened tie, white shirt, dark slacks",
                    tags=["school", "lead", "default"],
                    default_for_modes=["user_scene", "ai_assisted", "character_driven"],
                )
            ],
            alternate_outfits=[
                OutfitVariant(
                    name="street coat",
                    description="dark long coat over layered knitwear",
                    tags=["urban", "serious"],
                ),
                OutfitVariant(
                    name="training wear",
                    description="simple black training jacket and track pants",
                    tags=["training"],
                ),
            ],
            personality_tags=["stoic", "protective", "observant", "reserved"],
            expression_pack=[
                ExpressionPreset(name="measured stare", prompt_tags=["calm eyes", "neutral mouth"]),
                ExpressionPreset(name="soft concern", prompt_tags=["gentle gaze", "slight frown"]),
                ExpressionPreset(name="flustered glance", prompt_tags=["averted eyes", "subtle blush"]),
            ],
            pose_pack=[
                PosePreset(name="quiet stand", prompt_tags=["relaxed standing pose", "hands in pockets"]),
                PosePreset(name="table sit", prompt_tags=["seated at booth", "shoulders squared"]),
                PosePreset(name="protective reach", prompt_tags=["reaching forward", "steady posture"]),
            ],
            default_voice_style="calm low tenor",
            source_type="builtin",
            is_builtin=True,
            builtin_slug="ren-takase",
            registry_tags=["lead", "serious", "default-cast"],
        ),
        CharacterCard(
            name="Mika Fuwa",
            description="A playful female best friend with sharp comic timing and affectionate chaos.",
            age_range="late teen",
            gender_presentation="feminine",
            hairstyle="short rose-pink bob with a clipped side bang",
            eye_color="violet",
            default_prompt_tokens=[
                "mika fuwa",
                "playful best friend",
                "short rose pink bob",
                "violet eyes",
            ],
            default_outfits=[
                OutfitVariant(
                    name="cardigan uniform",
                    description="cream cardigan over a school blouse and plaid skirt",
                    tags=["school", "supporting", "default"],
                )
            ],
            alternate_outfits=[
                OutfitVariant(
                    name="street fashion",
                    description="mint jacket, layered tee, skirt with leggings",
                    tags=["casual", "stylish"],
                ),
                OutfitVariant(
                    name="apron helper",
                    description="simple cafe apron over rolled-sleeve blouse",
                    tags=["work", "slice-of-life"],
                ),
            ],
            personality_tags=["playful", "loyal", "nosy", "expressive"],
            expression_pack=[
                ExpressionPreset(name="mischievous grin", prompt_tags=["smirk", "raised brow"]),
                ExpressionPreset(name="fake innocence", prompt_tags=["wide eyes", "hands clasped"]),
                ExpressionPreset(name="supportive smile", prompt_tags=["soft smile", "kind eyes"]),
            ],
            pose_pack=[
                PosePreset(name="peace sign", prompt_tags=["peace sign", "tilted head"]),
                PosePreset(name="lean over table", prompt_tags=["leaning over booth", "playful posture"]),
                PosePreset(name="surprised recoil", prompt_tags=["hands up", "stepping back"]),
            ],
            default_voice_style="bright playful soprano",
            source_type="builtin",
            is_builtin=True,
            builtin_slug="mika-fuwa",
            registry_tags=["best-friend", "comic-relief", "default-cast"],
        ),
        CharacterCard(
            name="Kaede Shigure",
            description="An older mentor figure with composed warmth and a quietly imposing presence.",
            age_range="adult",
            gender_presentation="androgynous masculine",
            hairstyle="dark ash hair tied in a loose low ponytail",
            eye_color="warm brown",
            default_prompt_tokens=[
                "kaede shigure",
                "mentor teacher",
                "dark ash low ponytail",
                "warm brown eyes",
            ],
            default_outfits=[
                OutfitVariant(
                    name="teacher attire",
                    description="long cardigan, fitted shirt, narrow slacks, practical shoes",
                    tags=["teacher", "mentor", "default"],
                )
            ],
            alternate_outfits=[
                OutfitVariant(
                    name="field coat",
                    description="olive field coat with scarf and satchel",
                    tags=["mentor", "travel"],
                ),
                OutfitVariant(
                    name="dojo wear",
                    description="dark training gi with simple sash",
                    tags=["training", "mentor"],
                ),
            ],
            personality_tags=["wise", "patient", "dry humor", "grounded"],
            expression_pack=[
                ExpressionPreset(name="calm smile", prompt_tags=["gentle smile", "steady gaze"]),
                ExpressionPreset(name="stern correction", prompt_tags=["serious mouth", "focused eyes"]),
                ExpressionPreset(name="quiet pride", prompt_tags=["soft eyes", "small smile"]),
            ],
            pose_pack=[
                PosePreset(name="arms folded", prompt_tags=["arms crossed", "balanced posture"]),
                PosePreset(name="seated mentor", prompt_tags=["composed seated pose", "hands folded"]),
                PosePreset(name="guiding gesture", prompt_tags=["open palm gesture", "teaching stance"]),
            ],
            default_voice_style="measured warm baritone",
            source_type="builtin",
            is_builtin=True,
            builtin_slug="kaede-shigure",
            registry_tags=["mentor", "teacher", "default-cast"],
        ),
        CharacterCard(
            name="Toma Arashi",
            description="A hot-headed rival with restless energy and a proud streak.",
            age_range="late teen",
            gender_presentation="masculine",
            hairstyle="spiky dark red hair with uneven fringe",
            eye_color="gold",
            default_prompt_tokens=[
                "toma arashi",
                "hot headed rival",
                "spiky dark red hair",
                "gold eyes",
            ],
            default_outfits=[
                OutfitVariant(
                    name="rival jacket",
                    description="black school jacket worn open over dark shirt, fingerless gloves",
                    tags=["rival", "default"],
                )
            ],
            alternate_outfits=[
                OutfitVariant(
                    name="fighter warmup",
                    description="sleeveless warmup jacket and athletic pants",
                    tags=["fighter", "action"],
                ),
                OutfitVariant(
                    name="festival streetwear",
                    description="dark patterned haori over casual street clothes",
                    tags=["festival", "rival"],
                ),
            ],
            personality_tags=["hot-headed", "competitive", "honest", "dramatic"],
            expression_pack=[
                ExpressionPreset(name="defiant glare", prompt_tags=["intense stare", "furrowed brows"]),
                ExpressionPreset(name="cocky grin", prompt_tags=["confident smirk"]),
                ExpressionPreset(name="shaken silence", prompt_tags=["wide eyes", "tight lips"]),
            ],
            pose_pack=[
                PosePreset(name="challenger stance", prompt_tags=["ready stance", "one foot forward"]),
                PosePreset(name="slouched sit", prompt_tags=["slouched booth sit", "arms crossed"]),
                PosePreset(name="pointed accusation", prompt_tags=["pointing gesture", "leaning forward"]),
            ],
            default_voice_style="rough youthful tenor",
            source_type="builtin",
            is_builtin=True,
            builtin_slug="toma-arashi",
            registry_tags=["rival", "fighter", "default-cast"],
        ),
    ]
