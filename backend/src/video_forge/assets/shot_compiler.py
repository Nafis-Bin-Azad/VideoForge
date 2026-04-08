from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from video_forge.assets.token_parser import ParseResult, TokenParser
from video_forge.assets.token_resolver import (
    ResolvedAssetSet,
    ResolvedBackground,
    ResolvedCharacter,
    ResolvedProp,
    ResolvedVoice,
    TokenResolver,
)

if TYPE_CHECKING:
    from video_forge.assets.registry import AssetRegistry

logger = logging.getLogger(__name__)

# Model route identifiers for downstream generation routing.
MODEL_ROUTE_IDENTITY_PRESERVING = "identity_preserving"
MODEL_ROUTE_IMAGE_TO_VIDEO = "image_to_video"
MODEL_ROUTE_TEXT_TO_VIDEO = "text_to_video"
MODEL_ROUTE_TALKING_HEAD = "talking_head"


class CompiledShotPackage(BaseModel):
    """Normalised output of the shot compiler.

    Downstream pipeline stages (prompt compiler, image/video generation) consume
    this structure directly instead of re-parsing raw text.
    """

    shot_text: str
    characters: list[ResolvedCharacter]
    background: ResolvedBackground | None = None
    voices: list[ResolvedVoice]
    props: list[ResolvedProp]
    speaker_map: dict[int, str]

    # Aggregated image paths suitable for Wan2GP image_refs input.
    image_refs: list[str]

    # LoRA entries formatted for Wan2GP: [{path, strength}]
    lora_refs: list[dict[str, object]]

    # Voice entries for TTS/audio stage: [{character_id, wav_path}]
    voice_refs: list[dict[str, str]]

    # Prompt fragments collected from asset metadata for injection into prompt compiler.
    prompt_fragments: list[str]

    # Routing hint for model selection (text_to_video / image_to_video / identity_preserving / talking_head).
    suggested_model_route: str

    warnings: list[str]
    unresolved: list[str]
    fallback_choices: dict[str, str]

    class Config:
        arbitrary_types_allowed = True


class ShotCompiler:
    """Transforms raw shot text (with asset tokens) into a CompiledShotPackage.

    Usage:
        compiler = ShotCompiler(registry)
        package = await compiler.compile(session, "Scene text with @char(sakura) @bg(ramen_shop, night)")
    """

    def __init__(self, registry: AssetRegistry) -> None:
        self._registry = registry
        self._parser = TokenParser()
        self._resolver = TokenResolver(registry)

    async def compile(
        self,
        session: AsyncSession,
        shot_text: str,
        extra_character_ids: list[str] | None = None,
    ) -> CompiledShotPackage:
        """Parse tokens, resolve assets, and build the compiled package.

        Args:
            session: Active database session.
            shot_text: Raw shot description which may include @-tokens.
            extra_character_ids: Additional character ids to include that were
                specified outside the token syntax (e.g. via the characters UI).
        """
        parse_result = self._parser.parse(shot_text)

        # Inject extra character tokens that were not in the text.
        if extra_character_ids:
            for char_id in extra_character_ids:
                already_present = any(
                    t.token_type == "char" and t.asset_id == char_id
                    for t in parse_result.tokens
                )
                if not already_present:
                    from video_forge.assets.token_parser import AssetToken
                    parse_result.tokens.insert(0, AssetToken(
                        token_type="char",
                        raw=f"@char({char_id})",
                        asset_id=char_id,
                        variant="",
                        position=-1,
                    ))

        resolved = await self._resolver.resolve(session, parse_result)

        return self._build_package(parse_result.cleaned_text, resolved, parse_result.errors)

    async def compile_from_resolved(
        self, cleaned_text: str, resolved: ResolvedAssetSet, parse_errors: list[str]
    ) -> CompiledShotPackage:
        """Build a package directly from an already-resolved asset set."""
        return self._build_package(cleaned_text, resolved, parse_errors)

    def _build_package(
        self,
        cleaned_text: str,
        resolved: ResolvedAssetSet,
        parse_errors: list[str],
    ) -> CompiledShotPackage:
        warnings = list(parse_errors) + resolved.warnings
        unresolved_labels = [t.raw for t in resolved.unresolved]
        fallback_choices: dict[str, str] = {}

        # Aggregate image refs: character refs first, then background plate.
        image_refs: list[str] = []
        for rc in resolved.characters:
            for path in rc.selected_refs:
                if path and path not in image_refs:
                    image_refs.append(path)
        if resolved.background and resolved.background.plate_path:
            plate = resolved.background.plate_path
            if plate not in image_refs:
                image_refs.append(plate)
        for rp in resolved.props:
            if rp.image_path and rp.image_path not in image_refs:
                image_refs.append(rp.image_path)

        # Aggregate LoRA refs.
        lora_refs: list[dict[str, object]] = []
        for rc in resolved.characters:
            if rc.lora:
                lora_refs.append({
                    "path": rc.lora.path,
                    "strength": rc.lora.default_strength,
                    "character_id": rc.card.character_id,
                })

        # Aggregate voice refs.
        voice_refs: list[dict[str, str]] = []
        for rv in resolved.voices:
            voice_refs.append({
                "character_id": rv.character_id,
                "wav_path": rv.wav_path,
            })

        # Aggregate prompt fragments.
        prompt_fragments: list[str] = []
        for rc in resolved.characters:
            for tag in rc.prompt_tags:
                if tag and tag not in prompt_fragments:
                    prompt_fragments.append(tag)
        if resolved.background:
            frag = resolved.background.prompt_fragment
            if frag and frag not in prompt_fragments:
                prompt_fragments.append(frag)
        for rp in resolved.props:
            frag = rp.prompt_fragment
            if frag and frag not in prompt_fragments:
                prompt_fragments.append(frag)

        # Record fallback choices for characters that had default outfits applied.
        for rc in resolved.characters:
            if not rc.selected_outfit and rc.card.default_outfits:
                fallback_choices[rc.card.character_id] = (
                    f"outfit:{rc.card.default_outfits[0].name}"
                )

        route = self._determine_model_route(resolved)

        return CompiledShotPackage(
            shot_text=cleaned_text,
            characters=resolved.characters,
            background=resolved.background,
            voices=resolved.voices,
            props=resolved.props,
            speaker_map=resolved.speaker_map,
            image_refs=image_refs,
            lora_refs=lora_refs,
            voice_refs=voice_refs,
            prompt_fragments=prompt_fragments,
            suggested_model_route=route,
            warnings=warnings,
            unresolved=unresolved_labels,
            fallback_choices=fallback_choices,
        )

    def _determine_model_route(self, resolved: ResolvedAssetSet) -> str:
        """Select generation route based on what assets are present.

        Priority:
        1. Characters with image refs → identity_preserving (most constrained).
        2. Voices present (dialogue scene) → talking_head (future support).
        3. Background plate only → image_to_video.
        4. No images at all → text_to_video.
        """
        has_char_refs = any(rc.selected_refs for rc in resolved.characters)
        has_voice = bool(resolved.voices)
        has_background_plate = (
            resolved.background is not None and bool(resolved.background.plate_path)
        )

        if has_char_refs:
            return MODEL_ROUTE_IDENTITY_PRESERVING
        if has_voice and not has_char_refs:
            return MODEL_ROUTE_TALKING_HEAD
        if has_background_plate:
            return MODEL_ROUTE_IMAGE_TO_VIDEO
        return MODEL_ROUTE_TEXT_TO_VIDEO


def get_shot_compiler(registry: AssetRegistry | None = None) -> ShotCompiler:
    if registry is None:
        from video_forge.assets.registry import get_asset_registry
        registry = get_asset_registry()
    return ShotCompiler(registry)
