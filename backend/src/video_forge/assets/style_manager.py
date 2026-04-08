from __future__ import annotations

import json
import logging
import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from video_forge.core.models.asset import StylePackModel
from video_forge.core.schemas.asset import StylePack, StylePackImage

logger = logging.getLogger(__name__)


class StyleManager:
    async def create(self, session: AsyncSession, pack: StylePack) -> StylePack:
        pack.pack_id = pack.pack_id or str(uuid.uuid4())

        model = StylePackModel(
            id=pack.pack_id,
            name=pack.name,
            description=pack.description,
            images_json=json.dumps([img.model_dump() for img in pack.images]),
            style_descriptors_json=json.dumps(pack.style_descriptors),
            prompt_prefix=pack.prompt_prefix,
            prompt_suffix=pack.prompt_suffix,
            negative_prompt_additions=pack.negative_prompt_additions,
            lora_ids_json=json.dumps(pack.lora_ids),
            embedding_placeholder=pack.embedding_placeholder,
            metadata_json=json.dumps(pack.metadata),
        )
        session.add(model)
        await session.flush()
        logger.info("Created style pack: %s (%s)", pack.name, pack.pack_id)
        return pack

    async def get(self, session: AsyncSession, pack_id: str) -> StylePack | None:
        result = await session.execute(
            select(StylePackModel).where(StylePackModel.id == pack_id)
        )
        model = result.scalar_one_or_none()
        if model is None:
            return None
        return self._to_pack(model)

    async def list_all(self, session: AsyncSession) -> list[StylePack]:
        result = await session.execute(select(StylePackModel))
        return [self._to_pack(m) for m in result.scalars().all()]

    async def delete(self, session: AsyncSession, pack_id: str) -> bool:
        result = await session.execute(
            select(StylePackModel).where(StylePackModel.id == pack_id)
        )
        model = result.scalar_one_or_none()
        if model is None:
            return False
        await session.delete(model)
        return True

    def _to_pack(self, model: StylePackModel) -> StylePack:
        images_data = json.loads(model.images_json or "[]")
        return StylePack(
            pack_id=model.id,
            name=model.name,
            description=model.description,
            images=[StylePackImage(**img) for img in images_data],
            style_descriptors=json.loads(model.style_descriptors_json or "[]"),
            prompt_prefix=model.prompt_prefix,
            prompt_suffix=model.prompt_suffix,
            negative_prompt_additions=model.negative_prompt_additions,
            lora_ids=json.loads(model.lora_ids_json or "[]"),
            embedding_placeholder=model.embedding_placeholder,
            metadata=json.loads(model.metadata_json or "{}"),
            created_at=model.created_at,
        )
