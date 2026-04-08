from __future__ import annotations

import json
import logging
import uuid
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from video_forge.core.models.asset import PropModel
from video_forge.core.schemas.asset import PropAsset, PropCreate, ValidationIssue

logger = logging.getLogger(__name__)


class PropManager:
    """CRUD and query operations for PropAsset entities persisted in SQLite."""

    async def create(self, session: AsyncSession, data: PropCreate) -> PropAsset:
        prop_id = str(uuid.uuid4())
        model = PropModel(
            id=prop_id,
            name=data.name,
            description=data.description,
            image_path=data.image_path,
            prompt_fragment=data.prompt_fragment,
            tags_json=json.dumps(data.tags),
            metadata_json=json.dumps(data.metadata),
        )
        session.add(model)
        await session.flush()
        logger.info("Created prop asset: %s (%s)", data.name, prop_id)
        return self._to_asset(model)

    async def get(self, session: AsyncSession, prop_id: str) -> PropAsset | None:
        result = await session.execute(
            select(PropModel).where(PropModel.id == prop_id)
        )
        model = result.scalar_one_or_none()
        return self._to_asset(model) if model else None

    async def list_all(self, session: AsyncSession) -> list[PropAsset]:
        result = await session.execute(select(PropModel))
        return [self._to_asset(m) for m in result.scalars().all()]

    async def search(
        self, session: AsyncSession, query: str = "", tags: list[str] | None = None, limit: int = 25
    ) -> list[PropAsset]:
        all_assets = await self.list_all(session)
        needle = query.strip().lower()

        def matches(asset: PropAsset) -> bool:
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

    async def resolve(self, session: AsyncSession, identifier: str) -> PropAsset | None:
        """Resolve by prop_id, then by name slug match."""
        asset = await self.get(session, identifier)
        if asset:
            return asset
        all_assets = await self.list_all(session)
        needle = identifier.strip().lower().replace("-", "_").replace(" ", "_")
        for asset in all_assets:
            slug = asset.name.lower().replace(" ", "_").replace("-", "_")
            if slug == needle:
                return asset
        return None

    async def update(
        self, session: AsyncSession, prop_id: str, data: dict[str, Any]
    ) -> PropAsset | None:
        result = await session.execute(
            select(PropModel).where(PropModel.id == prop_id)
        )
        model = result.scalar_one_or_none()
        if model is None:
            return None

        for field in ("name", "description", "image_path", "prompt_fragment"):
            if field in data:
                setattr(model, field, data[field])
        if "tags" in data:
            model.tags_json = json.dumps(data["tags"])
        if "metadata" in data:
            model.metadata_json = json.dumps(data["metadata"])

        await session.flush()
        return self._to_asset(model)

    async def delete(self, session: AsyncSession, prop_id: str) -> bool:
        result = await session.execute(
            select(PropModel).where(PropModel.id == prop_id)
        )
        model = result.scalar_one_or_none()
        if model is None:
            return False
        await session.delete(model)
        return True

    async def validate(self, session: AsyncSession) -> list[ValidationIssue]:
        issues: list[ValidationIssue] = []
        for asset in await self.list_all(session):
            if asset.image_path and not Path(asset.image_path).exists():
                issues.append(ValidationIssue(
                    severity="warning", asset_type="prop",
                    asset_id=asset.prop_id, asset_name=asset.name,
                    issue=f"image_path does not exist on disk: {asset.image_path}",
                ))
        return issues

    def _to_asset(self, model: PropModel) -> PropAsset:
        return PropAsset(
            prop_id=model.id,
            name=model.name,
            description=model.description,
            image_path=model.image_path or "",
            prompt_fragment=model.prompt_fragment or "",
            tags=json.loads(model.tags_json or "[]"),
            metadata=json.loads(model.metadata_json or "{}"),
            created_at=model.created_at,
        )
