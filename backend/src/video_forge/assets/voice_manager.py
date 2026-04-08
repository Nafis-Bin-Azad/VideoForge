from __future__ import annotations

import json
import logging
import uuid
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from video_forge.core.models.asset import VoiceModel
from video_forge.core.schemas.asset import ValidationIssue, VoiceAsset, VoiceCreate

logger = logging.getLogger(__name__)


class VoiceManager:
    """CRUD and query operations for VoiceAsset entities persisted in SQLite."""

    async def create(self, session: AsyncSession, data: VoiceCreate) -> VoiceAsset:
        voice_id = str(uuid.uuid4())
        model = VoiceModel(
            id=voice_id,
            name=data.name,
            character_id=data.character_id,
            source_wav=data.source_wav,
            alternate_wavs_json=json.dumps(data.alternate_wavs),
            language=data.language,
            emotional_range_notes=data.emotional_range_notes,
            tts_backend=data.tts_backend,
            approved=data.approved,
            model_preferences_json=json.dumps(data.model_preferences),
            normalization_json=json.dumps(data.normalization),
            quality_score=data.quality_score,
            notes=data.notes,
            metadata_json=json.dumps(data.metadata),
        )
        session.add(model)
        await session.flush()
        logger.info("Created voice asset: %s (%s)", data.name, voice_id)
        return self._to_asset(model)

    async def get(self, session: AsyncSession, voice_id: str) -> VoiceAsset | None:
        result = await session.execute(
            select(VoiceModel).where(VoiceModel.id == voice_id)
        )
        model = result.scalar_one_or_none()
        return self._to_asset(model) if model else None

    async def list_all(self, session: AsyncSession) -> list[VoiceAsset]:
        result = await session.execute(select(VoiceModel))
        return [self._to_asset(m) for m in result.scalars().all()]

    async def list_for_character(
        self, session: AsyncSession, character_id: str
    ) -> list[VoiceAsset]:
        result = await session.execute(
            select(VoiceModel).where(VoiceModel.character_id == character_id)
        )
        return [self._to_asset(m) for m in result.scalars().all()]

    async def get_primary_for_character(
        self, session: AsyncSession, character_id: str
    ) -> VoiceAsset | None:
        voices = await self.list_for_character(session, character_id)
        if not voices:
            return None
        return max(voices, key=lambda v: v.quality_score)

    async def resolve(self, session: AsyncSession, identifier: str) -> VoiceAsset | None:
        """Resolve by voice_id, then by name, then by linked character_id."""
        asset = await self.get(session, identifier)
        if asset:
            return asset
        all_assets = await self.list_all(session)
        needle = identifier.strip().lower()
        for asset in all_assets:
            if asset.name.lower() == needle:
                return asset
            if asset.character_id and asset.character_id == identifier:
                return asset
        return None

    async def link_character(
        self, session: AsyncSession, voice_id: str, character_id: str
    ) -> VoiceAsset | None:
        result = await session.execute(
            select(VoiceModel).where(VoiceModel.id == voice_id)
        )
        model = result.scalar_one_or_none()
        if model is None:
            return None
        model.character_id = character_id
        await session.flush()
        logger.info("Linked voice %s to character %s", voice_id, character_id)
        return self._to_asset(model)

    async def update(
        self, session: AsyncSession, voice_id: str, data: dict[str, Any]
    ) -> VoiceAsset | None:
        result = await session.execute(
            select(VoiceModel).where(VoiceModel.id == voice_id)
        )
        model = result.scalar_one_or_none()
        if model is None:
            return None

        for field in ("name", "character_id", "source_wav", "notes", "language", "emotional_range_notes", "tts_backend"):
            if field in data:
                setattr(model, field, data[field])
        if "quality_score" in data:
            model.quality_score = float(data["quality_score"])
        if "approved" in data:
            model.approved = bool(data["approved"])
        if "alternate_wavs" in data:
            model.alternate_wavs_json = json.dumps(data["alternate_wavs"])
        if "model_preferences" in data:
            model.model_preferences_json = json.dumps(data["model_preferences"])
        if "normalization" in data:
            model.normalization_json = json.dumps(data["normalization"])
        if "metadata" in data:
            model.metadata_json = json.dumps(data["metadata"])

        await session.flush()
        return self._to_asset(model)

    async def delete(self, session: AsyncSession, voice_id: str) -> bool:
        result = await session.execute(
            select(VoiceModel).where(VoiceModel.id == voice_id)
        )
        model = result.scalar_one_or_none()
        if model is None:
            return False
        await session.delete(model)
        return True

    async def validate(self, session: AsyncSession) -> list[ValidationIssue]:
        issues: list[ValidationIssue] = []
        for asset in await self.list_all(session):
            if not asset.source_wav:
                issues.append(ValidationIssue(
                    severity="warning", asset_type="voice",
                    asset_id=asset.voice_id, asset_name=asset.name,
                    issue="No source_wav set; TTS will use text-only synthesis",
                ))
            elif not Path(asset.source_wav).exists():
                issues.append(ValidationIssue(
                    severity="warning", asset_type="voice",
                    asset_id=asset.voice_id, asset_name=asset.name,
                    issue=f"source_wav does not exist on disk: {asset.source_wav}",
                ))
            if not asset.character_id:
                issues.append(ValidationIssue(
                    severity="warning", asset_type="voice",
                    asset_id=asset.voice_id, asset_name=asset.name,
                    issue="Voice is not linked to any character",
                ))
        return issues

    def _to_asset(self, model: VoiceModel) -> VoiceAsset:
        return VoiceAsset(
            voice_id=model.id,
            name=model.name,
            character_id=model.character_id or "",
            source_wav=model.source_wav or "",
            alternate_wavs=json.loads(model.alternate_wavs_json or "[]"),
            language=model.language or "en",
            emotional_range_notes=model.emotional_range_notes or "",
            tts_backend=model.tts_backend or "edge_tts",
            approved=bool(model.approved),
            model_preferences=json.loads(model.model_preferences_json or "{}"),
            normalization=json.loads(model.normalization_json or "{}"),
            quality_score=model.quality_score,
            notes=model.notes or "",
            metadata=json.loads(model.metadata_json or "{}"),
            created_at=model.created_at,
        )
