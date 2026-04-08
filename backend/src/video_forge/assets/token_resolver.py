from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from video_forge.assets.token_parser import AssetToken, ParseResult
from video_forge.core.schemas.asset import (
    BackgroundAsset,
    CharacterCard,
    ExpressionPreset,
    LoRAEntry,
    OutfitVariant,
    PropAsset,
    VoiceAsset,
)

if TYPE_CHECKING:
    from video_forge.assets.registry import AssetRegistry

logger = logging.getLogger(__name__)


class ResolvedCharacter(BaseModel):
    card: CharacterCard
    selected_refs: list[str]
    selected_outfit: OutfitVariant | None = None
    selected_expression: ExpressionPreset | None = None
    lora: LoRAEntry | None = None
    prompt_tags: list[str]


class ResolvedBackground(BaseModel):
    asset: BackgroundAsset
    plate_path: str
    variant_used: str
    prompt_fragment: str


class ResolvedVoice(BaseModel):
    asset: VoiceAsset
    character_id: str
    wav_path: str


class ResolvedProp(BaseModel):
    asset: PropAsset
    image_path: str
    prompt_fragment: str


class ResolvedAssetSet(BaseModel):
    characters: list[ResolvedCharacter]
    background: ResolvedBackground | None = None
    voices: list[ResolvedVoice]
    props: list[ResolvedProp]
    speaker_map: dict[int, str]
    warnings: list[str]
    unresolved: list[AssetToken]


class TokenResolver:
    """Resolves a ParseResult into concrete asset data using the AssetRegistry.

    Conflict resolution rules
    --------------------------
    * Duplicate @char(same_id) → deduplicate, add warning.
    * Multiple @bg tokens → last one wins, add warning.
    * @outfit/@expr for a character not in the shot → add to unresolved, add warning.
    * @voice for character with no VoiceAsset → fall back to card.default_voice_style, warn.
    * Speaker slot assigned by order of first @voice appearance.
    """

    def __init__(self, registry: AssetRegistry) -> None:
        self._registry = registry

    async def resolve(
        self, session: AsyncSession, parse_result: ParseResult
    ) -> ResolvedAssetSet:
        warnings: list[str] = []
        unresolved: list[AssetToken] = []

        char_tokens = [t for t in parse_result.tokens if t.token_type == "char"]
        bg_tokens = [t for t in parse_result.tokens if t.token_type == "bg"]
        voice_tokens = [t for t in parse_result.tokens if t.token_type == "voice"]
        outfit_tokens = [t for t in parse_result.tokens if t.token_type == "outfit"]
        expr_tokens = [t for t in parse_result.tokens if t.token_type == "expr"]
        prop_tokens = [t for t in parse_result.tokens if t.token_type == "prop"]

        # --- Characters ---
        characters = await self._resolve_characters(
            session, char_tokens, outfit_tokens, expr_tokens, warnings, unresolved
        )

        # --- Background ---
        background = await self._resolve_background(
            session, bg_tokens, warnings, unresolved
        )

        # --- Voices ---
        voices = await self._resolve_voices(
            session, voice_tokens, characters, warnings, unresolved
        )

        # --- Props ---
        props = await self._resolve_props(
            session, prop_tokens, warnings, unresolved
        )

        # --- Speaker map ---
        speaker_map = self._build_speaker_map(voice_tokens, voices)

        return ResolvedAssetSet(
            characters=characters,
            background=background,
            voices=voices,
            props=props,
            speaker_map=speaker_map,
            warnings=warnings,
            unresolved=unresolved,
        )

    async def _resolve_characters(
        self,
        session: AsyncSession,
        char_tokens: list[AssetToken],
        outfit_tokens: list[AssetToken],
        expr_tokens: list[AssetToken],
        warnings: list[str],
        unresolved: list[AssetToken],
    ) -> list[ResolvedCharacter]:
        seen_ids: set[str] = set()
        resolved: list[ResolvedCharacter] = []

        for token in char_tokens:
            if token.asset_id in seen_ids:
                warnings.append(
                    f"Duplicate @char({token.asset_id}) — using first occurrence only."
                )
                continue
            seen_ids.add(token.asset_id)

            card = await self._registry.resolve_character(session, token.asset_id)
            if card is None:
                warnings.append(
                    f"@char({token.asset_id}) could not be resolved to any character."
                )
                unresolved.append(token)
                continue

            outfit = self._pick_outfit(card, outfit_tokens, token.asset_id, warnings, unresolved)
            expression = self._pick_expression(card, expr_tokens, token.asset_id, warnings, unresolved)

            # Fetch linked LoRA if available.
            lora: LoRAEntry | None = None
            if card.lora_id:
                lora = await self._registry.loras.get(session, card.lora_id)

            ref_images = [img.path for img in card.images if img.path]
            prompt_tags = list(card.default_prompt_tokens)
            if expression:
                prompt_tags.extend(expression.prompt_tags)
            if outfit:
                prompt_tags.extend(outfit.tags)

            resolved.append(ResolvedCharacter(
                card=card,
                selected_refs=ref_images,
                selected_outfit=outfit,
                selected_expression=expression,
                lora=lora,
                prompt_tags=prompt_tags,
            ))

        return resolved

    def _pick_outfit(
        self,
        card: CharacterCard,
        outfit_tokens: list[AssetToken],
        char_id: str,
        warnings: list[str],
        unresolved: list[AssetToken],
    ) -> OutfitVariant | None:
        for token in outfit_tokens:
            if token.asset_id != char_id:
                continue
            all_outfits = card.default_outfits + card.alternate_outfits
            for outfit in all_outfits:
                if outfit.name.lower() == token.variant.lower():
                    return outfit
            warnings.append(
                f"@outfit({char_id}, {token.variant}) — outfit '{token.variant}' "
                f"not found on character '{card.name}'."
            )
            unresolved.append(token)
        return None

    def _pick_expression(
        self,
        card: CharacterCard,
        expr_tokens: list[AssetToken],
        char_id: str,
        warnings: list[str],
        unresolved: list[AssetToken],
    ) -> ExpressionPreset | None:
        for token in expr_tokens:
            if token.asset_id != char_id:
                continue
            for expr in card.expression_pack:
                if expr.name.lower() == token.variant.lower():
                    return expr
            warnings.append(
                f"@expr({char_id}, {token.variant}) — expression '{token.variant}' "
                f"not found in expression_pack for '{card.name}'."
            )
            unresolved.append(token)
        return None

    async def _resolve_background(
        self,
        session: AsyncSession,
        bg_tokens: list[AssetToken],
        warnings: list[str],
        unresolved: list[AssetToken],
    ) -> ResolvedBackground | None:
        if not bg_tokens:
            return None

        if len(bg_tokens) > 1:
            ignored = [f"@bg({t.asset_id})" for t in bg_tokens[:-1]]
            warnings.append(
                f"Multiple @bg tokens; only the last one is used. "
                f"Ignored: {', '.join(ignored)}."
            )

        token = bg_tokens[-1]
        asset = await self._registry.resolve_background(session, token.asset_id)
        if asset is None:
            warnings.append(
                f"@bg({token.asset_id}) could not be resolved to any background."
            )
            unresolved.append(token)
            return None

        plate_path = asset.get_variant_path(token.variant)
        if token.variant and not any(v.key == token.variant for v in asset.variants):
            warnings.append(
                f"@bg({token.asset_id}, {token.variant}) — variant '{token.variant}' "
                f"not found; using canonical plate."
            )

        prompt_fragment = asset.fallback_prompt or asset.description
        return ResolvedBackground(
            asset=asset,
            plate_path=plate_path,
            variant_used=token.variant or "default",
            prompt_fragment=prompt_fragment,
        )

    async def _resolve_voices(
        self,
        session: AsyncSession,
        voice_tokens: list[AssetToken],
        resolved_chars: list[ResolvedCharacter],
        warnings: list[str],
        unresolved: list[AssetToken],
    ) -> list[ResolvedVoice]:
        resolved: list[ResolvedVoice] = []
        char_id_map = {rc.card.character_id: rc.card for rc in resolved_chars}
        char_handle_map = {rc.card.mention_handle: rc.card for rc in resolved_chars}

        for token in voice_tokens:
            voice_asset = await self._registry.resolve_voice(session, token.asset_id)

            # If no explicit voice asset, look up by character id.
            if voice_asset is None:
                card = char_id_map.get(token.asset_id) or char_handle_map.get(token.asset_id)
                if card:
                    voice_asset = await self._registry.voices.get_primary_for_character(
                        session, card.character_id
                    )

            if voice_asset is None:
                card = char_id_map.get(token.asset_id) or char_handle_map.get(token.asset_id)
                fallback_style = card.default_voice_style if card else ""
                if fallback_style:
                    warnings.append(
                        f"@voice({token.asset_id}) — no VoiceAsset found; "
                        f"will use default_voice_style '{fallback_style}' from character card."
                    )
                else:
                    warnings.append(
                        f"@voice({token.asset_id}) — no VoiceAsset and no default_voice_style; "
                        "TTS will use a generic voice."
                    )
                    unresolved.append(token)
                continue

            wav_path = voice_asset.source_wav or ""
            linked_char_id = voice_asset.character_id or token.asset_id
            resolved.append(ResolvedVoice(
                asset=voice_asset,
                character_id=linked_char_id,
                wav_path=wav_path,
            ))

        return resolved

    async def _resolve_props(
        self,
        session: AsyncSession,
        prop_tokens: list[AssetToken],
        warnings: list[str],
        unresolved: list[AssetToken],
    ) -> list[ResolvedProp]:
        resolved: list[ResolvedProp] = []
        for token in prop_tokens:
            asset = await self._registry.resolve_prop(session, token.asset_id)
            if asset is None:
                warnings.append(
                    f"@prop({token.asset_id}) could not be resolved to any prop."
                )
                unresolved.append(token)
                continue
            resolved.append(ResolvedProp(
                asset=asset,
                image_path=asset.image_path,
                prompt_fragment=asset.prompt_fragment or asset.description,
            ))
        return resolved

    def _build_speaker_map(
        self,
        voice_tokens: list[AssetToken],
        resolved_voices: list[ResolvedVoice],
    ) -> dict[int, str]:
        """Assign speaker slot numbers in the order @voice tokens appear."""
        resolved_char_ids = {rv.character_id for rv in resolved_voices}
        slot = 1
        speaker_map: dict[int, str] = {}
        seen: set[str] = set()
        for token in voice_tokens:
            char_id = token.asset_id
            if char_id not in seen and char_id in resolved_char_ids:
                speaker_map[slot] = char_id
                seen.add(char_id)
                slot += 1
        return speaker_map
