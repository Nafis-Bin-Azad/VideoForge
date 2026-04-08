from __future__ import annotations

import logging
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from video_forge.assets.background_manager import BackgroundManager
from video_forge.assets.character_manager import CharacterManager
from video_forge.assets.lora_manager import LoRAManager
from video_forge.assets.prop_manager import PropManager
from video_forge.assets.style_manager import StyleManager
from video_forge.assets.voice_manager import VoiceManager
from video_forge.core.schemas.asset import (
    BackgroundAsset,
    CharacterCard,
    PropAsset,
    ValidationIssue,
    VoiceAsset,
)

logger = logging.getLogger(__name__)

_registry: AssetRegistry | None = None


class AssetRegistry:
    """Unified facade that aggregates all asset managers under a single entry point.

    Usage:
        registry = get_asset_registry()
        bg = await registry.backgrounds.resolve(session, "ramen_shop")
        voice = await registry.voices.get_primary_for_character(session, char_id)
        issues = await registry.validate_all(session)
    """

    def __init__(self) -> None:
        self.characters = CharacterManager()
        self.backgrounds = BackgroundManager()
        self.voices = VoiceManager()
        self.props = PropManager()
        self.styles = StyleManager()
        self.loras = LoRAManager()

    async def resolve_character(
        self, session: AsyncSession, identifier: str
    ) -> CharacterCard | None:
        """Resolve a character by id, name, mention_handle, or builtin_slug."""
        cards = await self.characters.resolve_mentions(session, [identifier])
        return cards[0] if cards else None

    async def resolve_background(
        self, session: AsyncSession, identifier: str
    ) -> BackgroundAsset | None:
        return await self.backgrounds.resolve(session, identifier)

    async def resolve_voice(
        self, session: AsyncSession, identifier: str
    ) -> VoiceAsset | None:
        return await self.voices.resolve(session, identifier)

    async def resolve_prop(
        self, session: AsyncSession, identifier: str
    ) -> PropAsset | None:
        return await self.props.resolve(session, identifier)

    async def validate_all(self, session: AsyncSession) -> list[ValidationIssue]:
        """Run validation across all asset types and return every issue found."""
        issues: list[ValidationIssue] = []

        issues.extend(await self._validate_characters(session))
        issues.extend(await self.backgrounds.validate(session))
        issues.extend(await self.voices.validate(session))
        issues.extend(await self.props.validate(session))

        return issues

    async def validate_token_usage(
        self, session: AsyncSession, text: str
    ) -> list[ValidationIssue]:
        """Parse token syntax from text and report any unresolvable asset references."""
        from video_forge.assets.token_parser import TokenParser
        from video_forge.assets.token_resolver import TokenResolver

        parse_result = TokenParser().parse(text)
        resolver = TokenResolver(self)
        resolved = await resolver.resolve(session, parse_result)

        issues: list[ValidationIssue] = []

        for parse_error in parse_result.errors:
            issues.append(ValidationIssue(
                severity="error", asset_type="token",
                asset_id="", asset_name="",
                issue=f"Token parse error: {parse_error}",
            ))

        for token in resolved.unresolved:
            issues.append(ValidationIssue(
                severity="error", asset_type=token.token_type,
                asset_id=token.asset_id, asset_name=token.asset_id,
                issue=f"Unresolved @{token.token_type}({token.asset_id}) — no matching asset found",
            ))

        for warning in resolved.warnings:
            issues.append(ValidationIssue(
                severity="warning", asset_type="token",
                asset_id="", asset_name="",
                issue=warning,
            ))

        return issues

    async def _validate_characters(self, session: AsyncSession) -> list[ValidationIssue]:
        issues: list[ValidationIssue] = []
        for card in await self.characters.list_all(session):
            if not card.images:
                issues.append(ValidationIssue(
                    severity="error", asset_type="character",
                    asset_id=card.character_id, asset_name=card.name,
                    issue="Character has no reference images",
                ))
        return issues


def get_asset_registry() -> AssetRegistry:
    global _registry
    if _registry is None:
        _registry = AssetRegistry()
    return _registry
