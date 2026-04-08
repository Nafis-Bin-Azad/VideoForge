from __future__ import annotations

import json
import logging
import uuid
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from video_forge.core.models.asset import BackgroundModel
from video_forge.core.schemas.asset import BackgroundAsset, BackgroundCreate, BackgroundVariant, ValidationIssue

logger = logging.getLogger(__name__)


class BackgroundManager:
    """CRUD and query operations for BackgroundAsset entities persisted in SQLite."""

    async def create(self, session: AsyncSession, data: BackgroundCreate) -> BackgroundAsset:
        bg_id = str(uuid.uuid4())
        model = BackgroundModel(
            id=bg_id,
            name=data.name,
            description=data.description,
            plate_path=data.plate_path,
            variants_json="[]",
            fallback_prompt=data.fallback_prompt,
            camera_safe_zones_json=json.dumps(data.camera_safe_zones),
            tags_json=json.dumps(data.tags),
            metadata_json=json.dumps(data.metadata),
        )
        session.add(model)
        await session.flush()
        logger.info("Created background asset: %s (%s)", data.name, bg_id)
        return self._to_asset(model)

    async def get(self, session: AsyncSession, background_id: str) -> BackgroundAsset | None:
        result = await session.execute(
            select(BackgroundModel).where(BackgroundModel.id == background_id)
        )
        model = result.scalar_one_or_none()
        return self._to_asset(model) if model else None

    async def get_by_name(self, session: AsyncSession, name: str) -> BackgroundAsset | None:
        result = await session.execute(
            select(BackgroundModel).where(BackgroundModel.name == name)
        )
        model = result.scalar_one_or_none()
        return self._to_asset(model) if model else None

    async def list_all(self, session: AsyncSession) -> list[BackgroundAsset]:
        result = await session.execute(select(BackgroundModel))
        return [self._to_asset(m) for m in result.scalars().all()]

    async def search(
        self, session: AsyncSession, query: str = "", tags: list[str] | None = None, limit: int = 25
    ) -> list[BackgroundAsset]:
        all_assets = await self.list_all(session)
        needle = query.strip().lower()

        def matches(asset: BackgroundAsset) -> bool:
            if needle:
                searchable = f"{asset.name} {asset.description} {' '.join(asset.tags)}".lower()
                if needle not in searchable:
                    return False
            if tags:
                asset_tag_set = {t.lower() for t in asset.tags}
                if not any(t.lower() in asset_tag_set for t in tags):
                    return False
            return True

        return [a for a in all_assets if matches(a)][:limit]

    async def update(
        self, session: AsyncSession, background_id: str, data: dict[str, Any]
    ) -> BackgroundAsset | None:
        result = await session.execute(
            select(BackgroundModel).where(BackgroundModel.id == background_id)
        )
        model = result.scalar_one_or_none()
        if model is None:
            return None

        for field in ("name", "description", "plate_path", "fallback_prompt"):
            if field in data:
                setattr(model, field, data[field])
        if "camera_safe_zones" in data:
            model.camera_safe_zones_json = json.dumps(data["camera_safe_zones"])
        if "tags" in data:
            model.tags_json = json.dumps(data["tags"])
        if "metadata" in data:
            model.metadata_json = json.dumps(data["metadata"])

        await session.flush()
        return self._to_asset(model)

    async def add_variant(
        self, session: AsyncSession, background_id: str, variant: BackgroundVariant
    ) -> BackgroundAsset | None:
        result = await session.execute(
            select(BackgroundModel).where(BackgroundModel.id == background_id)
        )
        model = result.scalar_one_or_none()
        if model is None:
            return None

        variants: list[dict[str, Any]] = json.loads(model.variants_json or "[]")
        variants = [v for v in variants if v.get("key") != variant.key]
        variants.append(variant.model_dump())
        model.variants_json = json.dumps(variants)
        await session.flush()
        logger.info("Added variant '%s' to background %s", variant.key, background_id)
        return self._to_asset(model)

    async def delete(self, session: AsyncSession, background_id: str) -> bool:
        result = await session.execute(
            select(BackgroundModel).where(BackgroundModel.id == background_id)
        )
        model = result.scalar_one_or_none()
        if model is None:
            return False
        await session.delete(model)
        return True

    async def resolve(
        self, session: AsyncSession, identifier: str
    ) -> BackgroundAsset | None:
        """Resolve by id first, then by name slug match."""
        asset = await self.get(session, identifier)
        if asset:
            return asset
        all_assets = await self.list_all(session)
        needle = identifier.strip().lower().replace("-", "_").replace(" ", "_")
        for asset in all_assets:
            slug = asset.name.lower().replace(" ", "_").replace("-", "_")
            if slug == needle or asset.background_id == identifier:
                return asset
        return None

    async def validate(self, session: AsyncSession) -> list[ValidationIssue]:
        issues: list[ValidationIssue] = []
        for asset in await self.list_all(session):
            if not asset.plate_path:
                issues.append(ValidationIssue(
                    severity="error", asset_type="background",
                    asset_id=asset.background_id, asset_name=asset.name,
                    issue="No canonical plate_path set",
                ))
            elif not Path(asset.plate_path).exists():
                issues.append(ValidationIssue(
                    severity="error", asset_type="background",
                    asset_id=asset.background_id, asset_name=asset.name,
                    issue=f"plate_path does not exist on disk: {asset.plate_path}",
                ))
            for variant in asset.variants:
                if variant.plate_path and not Path(variant.plate_path).exists():
                    issues.append(ValidationIssue(
                        severity="warning", asset_type="background",
                        asset_id=asset.background_id, asset_name=asset.name,
                        issue=f"Variant '{variant.key}' plate_path missing: {variant.plate_path}",
                    ))
        return issues

    def _to_asset(self, model: BackgroundModel) -> BackgroundAsset:
        variants_data = json.loads(model.variants_json or "[]")
        return BackgroundAsset(
            background_id=model.id,
            name=model.name,
            description=model.description,
            plate_path=model.plate_path,
            variants=[BackgroundVariant(**v) for v in variants_data],
            fallback_prompt=model.fallback_prompt,
            camera_safe_zones=json.loads(model.camera_safe_zones_json or "[]"),
            tags=json.loads(model.tags_json or "[]"),
            metadata=json.loads(model.metadata_json or "{}"),
            created_at=model.created_at,
        )
