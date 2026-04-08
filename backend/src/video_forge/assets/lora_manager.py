from __future__ import annotations

import json
import logging
import uuid
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from video_forge.config import get_settings
from video_forge.core.models.asset import LoRAModel
from video_forge.core.schemas.asset import LoRAEntry

logger = logging.getLogger(__name__)

LORA_EXTENSIONS = {".safetensors", ".pt", ".ckpt", ".bin"}


class LoRAManager:
    async def scan_folder(self, session: AsyncSession, folder: str | None = None) -> list[LoRAEntry]:
        settings = get_settings()
        lora_dir = Path(folder or settings.storage.lora_dir)

        if not lora_dir.exists():
            logger.info("LoRA directory does not exist: %s", lora_dir)
            return []

        discovered: list[LoRAEntry] = []
        for path in lora_dir.rglob("*"):
            if path.suffix.lower() not in LORA_EXTENSIONS:
                continue

            existing = await session.execute(
                select(LoRAModel).where(LoRAModel.path == str(path))
            )
            if existing.scalar_one_or_none():
                continue

            entry = LoRAEntry(
                lora_id=str(uuid.uuid4()),
                name=path.stem,
                filename=path.name,
                path=str(path),
                model_family=self._guess_family(path),
            )

            meta_path = path.with_suffix(".json")
            if meta_path.exists():
                try:
                    meta = json.loads(meta_path.read_text())
                    entry.trigger_words = meta.get("trigger_words", [])
                    entry.description = meta.get("description", "")
                    entry.tags = meta.get("tags", [])
                    entry.default_strength = meta.get("default_strength", 0.8)
                    entry.model_family = meta.get("model_family", entry.model_family)
                except Exception as exc:
                    logger.warning("Failed to parse LoRA sidecar metadata %s: %s", meta_path, exc)

            model = LoRAModel(
                id=entry.lora_id,
                name=entry.name,
                filename=entry.filename,
                path=entry.path,
                model_family=entry.model_family,
                trigger_words_json=json.dumps(entry.trigger_words),
                default_strength=entry.default_strength,
                description=entry.description,
                tags_json=json.dumps(entry.tags),
            )
            session.add(model)
            discovered.append(entry)

        if discovered:
            await session.flush()
            logger.info("Discovered %d new LoRAs in %s", len(discovered), lora_dir)

        return discovered

    async def register(self, session: AsyncSession, entry: LoRAEntry) -> LoRAEntry:
        entry.lora_id = entry.lora_id or str(uuid.uuid4())
        model = LoRAModel(
            id=entry.lora_id,
            name=entry.name,
            filename=entry.filename,
            path=entry.path,
            model_family=entry.model_family,
            trigger_words_json=json.dumps(entry.trigger_words),
            default_strength=entry.default_strength,
            min_strength=entry.min_strength,
            max_strength=entry.max_strength,
            description=entry.description,
            tags_json=json.dumps(entry.tags),
            compatibility_notes=entry.compatibility_notes,
            trained_locally=entry.trained_locally,
            training_job_id=entry.training_job_id,
            metadata_json=json.dumps(entry.metadata),
        )
        session.add(model)
        await session.flush()
        return entry

    async def get(self, session: AsyncSession, lora_id: str) -> LoRAEntry | None:
        result = await session.execute(
            select(LoRAModel).where(LoRAModel.id == lora_id)
        )
        model = result.scalar_one_or_none()
        return self._to_entry(model) if model else None

    async def list_all(self, session: AsyncSession) -> list[LoRAEntry]:
        result = await session.execute(select(LoRAModel))
        return [self._to_entry(m) for m in result.scalars().all()]

    async def delete(self, session: AsyncSession, lora_id: str) -> bool:
        result = await session.execute(
            select(LoRAModel).where(LoRAModel.id == lora_id)
        )
        model = result.scalar_one_or_none()
        if model is None:
            return False
        await session.delete(model)
        return True

    def _to_entry(self, model: LoRAModel) -> LoRAEntry:
        return LoRAEntry(
            lora_id=model.id,
            name=model.name,
            filename=model.filename,
            path=model.path,
            model_family=model.model_family,
            trigger_words=json.loads(model.trigger_words_json or "[]"),
            default_strength=model.default_strength,
            min_strength=model.min_strength,
            max_strength=model.max_strength,
            description=model.description,
            tags=json.loads(model.tags_json or "[]"),
            compatibility_notes=model.compatibility_notes,
            trained_locally=model.trained_locally,
            training_job_id=model.training_job_id,
            metadata=json.loads(model.metadata_json or "{}"),
            created_at=model.created_at,
        )

    @staticmethod
    def _guess_family(path: Path) -> str:
        name_lower = path.stem.lower()
        if "sdxl" in name_lower or "xl" in name_lower:
            return "sdxl"
        if "flux" in name_lower:
            return "flux"
        if "sd15" in name_lower or "sd1" in name_lower:
            return "sd15"
        return "unknown"
