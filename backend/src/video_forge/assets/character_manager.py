from __future__ import annotations

import json
import logging
import re
import shutil
import uuid
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from video_forge.config import get_settings
from video_forge.assets.default_characters import get_default_character_blueprints
from video_forge.core.models.asset import CharacterRefModel
from video_forge.core.schemas.asset import CharacterCard, CharacterRefImage

logger = logging.getLogger(__name__)


class CharacterPack:
    def __init__(self, name: str, base_dir: Path):
        self.name = name
        self.base_dir = base_dir
        self.image_paths: list[str] = []
        self.lora_path: str = ""
        self.metadata: dict[str, Any] = {}

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "base_dir": str(self.base_dir),
            "image_paths": self.image_paths,
            "lora_path": self.lora_path,
            "metadata": self.metadata,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "CharacterPack":
        pack = cls(
            name=data["name"],
            base_dir=Path(data["base_dir"]),
        )
        pack.image_paths = data.get("image_paths", [])
        pack.lora_path = data.get("lora_path", "")
        pack.metadata = data.get("metadata", {})
        return pack


class CharacterManager:
    _RICH_METADATA_FIELDS = {
        "age_range",
        "gender_presentation",
        "hairstyle",
        "eye_color",
        "default_outfits",
        "alternate_outfits",
        "personality_tags",
        "expression_pack",
        "pose_pack",
        "voice_id",
        "default_voice_style",
        "lora_slot",
        "source_type",
        "is_builtin",
        "builtin_slug",
        "registry_tags",
        "training_status",
        "training_job_id",
        "ready_for_mentions",
        "mention_handle",
    }

    @staticmethod
    def make_mention_handle(name: str, builtin_slug: str = "") -> str:
        if builtin_slug:
            return builtin_slug.strip().lower()
        slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
        return slug or f"character-{uuid.uuid4().hex[:8]}"

    async def create(self, session: AsyncSession, card: CharacterCard) -> CharacterCard:
        card.character_id = card.character_id or str(uuid.uuid4())
        card.mention_handle = card.mention_handle or self.make_mention_handle(card.name, card.builtin_slug)
        if card.is_builtin:
            card.training_status = "ready"
            card.ready_for_mentions = True

        metadata = self._serialize_metadata(card)
        model = CharacterRefModel(
            id=card.character_id,
            name=card.name,
            description=card.description,
            images_json=json.dumps([img.model_dump() for img in card.images]),
            default_prompt_tokens_json=json.dumps(card.default_prompt_tokens),
            lora_id=card.lora_id,
            lora_strength=card.lora_strength,
            metadata_json=json.dumps(metadata),
        )
        session.add(model)
        await session.flush()
        logger.info("Created character ref: %s (%s)", card.name, card.character_id)
        return card

    async def get(self, session: AsyncSession, character_id: str) -> CharacterCard | None:
        result = await session.execute(
            select(CharacterRefModel).where(CharacterRefModel.id == character_id)
        )
        model = result.scalar_one_or_none()
        if model is None:
            return None
        return self._to_card(model)

    async def list_all(self, session: AsyncSession) -> list[CharacterCard]:
        result = await session.execute(select(CharacterRefModel))
        return [self._to_card(m) for m in result.scalars().all()]

    async def list_ready_for_mentions(self, session: AsyncSession) -> list[CharacterCard]:
        cards = await self.list_all(session)
        ready = [card for card in cards if card.ready_for_mentions]
        return sorted(ready, key=lambda card: (not card.is_builtin, card.name.lower()))

    async def search_mentions(
        self, session: AsyncSession, query: str = "", limit: int = 12
    ) -> list[CharacterCard]:
        ready_cards = await self.list_ready_for_mentions(session)
        needle = (query or "").strip().lower()
        if not needle:
            return ready_cards[:limit]

        ranked: list[tuple[int, CharacterCard]] = []
        for card in ready_cards:
            haystacks = [
                card.name.lower(),
                card.mention_handle.lower(),
                card.builtin_slug.lower(),
                " ".join(card.registry_tags).lower(),
            ]
            score = 99
            for hay in haystacks:
                if not hay:
                    continue
                if hay.startswith(needle):
                    score = min(score, 0)
                elif needle in hay:
                    score = min(score, 1)
            if score < 99:
                ranked.append((score, card))

        ranked.sort(key=lambda item: (item[0], not item[1].is_builtin, item[1].name.lower()))
        return [card for _, card in ranked[:limit]]

    async def resolve_mentions(
        self, session: AsyncSession, mentions: list[str]
    ) -> list[CharacterCard]:
        tokens = {
            str(token).strip().lstrip("@").lower()
            for token in mentions
            if str(token).strip()
        }
        if not tokens:
            return []

        ready_cards = await self.list_ready_for_mentions(session)
        resolved: list[CharacterCard] = []
        for card in ready_cards:
            if (
                card.character_id.lower() in tokens
                or card.name.lower() in tokens
                or card.mention_handle.lower() in tokens
                or card.builtin_slug.lower() in tokens
            ):
                resolved.append(card)
        return resolved

    async def delete(self, session: AsyncSession, character_id: str) -> bool:
        result = await session.execute(
            select(CharacterRefModel).where(CharacterRefModel.id == character_id)
        )
        model = result.scalar_one_or_none()
        if model is None:
            return False
        await session.delete(model)
        return True

    async def add_image(
        self, session: AsyncSession, character_id: str, image: CharacterRefImage
    ) -> CharacterCard | None:
        card = await self.get(session, character_id)
        if card is None:
            return None
        card.images.append(image)
        result = await session.execute(
            select(CharacterRefModel).where(CharacterRefModel.id == character_id)
        )
        model = result.scalar_one_or_none()
        if model:
            model.images_json = json.dumps([img.model_dump() for img in card.images])
        return card

    async def update(self, session: AsyncSession, card: CharacterCard) -> CharacterCard | None:
        result = await session.execute(
            select(CharacterRefModel).where(CharacterRefModel.id == card.character_id)
        )
        model = result.scalar_one_or_none()
        if model is None:
            return None

        model.name = card.name
        model.description = card.description
        card.mention_handle = card.mention_handle or self.make_mention_handle(card.name, card.builtin_slug)
        model.images_json = json.dumps([img.model_dump() for img in card.images])
        model.default_prompt_tokens_json = json.dumps(card.default_prompt_tokens)
        model.lora_id = card.lora_id
        model.lora_strength = card.lora_strength
        model.metadata_json = json.dumps(self._serialize_metadata(card))
        await session.flush()
        return card

    async def bootstrap_defaults(self, session: AsyncSession, overwrite: bool = False) -> dict[str, Any]:
        existing = await self.list_all(session)
        existing_by_slug = {
            card.builtin_slug: card for card in existing if card.builtin_slug
        }
        existing_builtin_names = {
            card.name.lower(): card for card in existing if card.is_builtin
        }

        created = 0
        updated = 0
        skipped = 0
        managed_cards: list[CharacterCard] = []

        for blueprint in get_default_character_blueprints():
            match = existing_by_slug.get(blueprint.builtin_slug) or existing_builtin_names.get(blueprint.name.lower())
            if match is None:
                await self.create(session, blueprint)
                created += 1
                managed_cards.append(blueprint)
                continue

            if overwrite:
                blueprint.character_id = match.character_id
                # Preserve any existing generated images and LoRA linkage when reapplying metadata.
                blueprint.images = match.images or blueprint.images
                blueprint.lora_id = match.lora_id or blueprint.lora_id
                blueprint.lora_strength = match.lora_strength or blueprint.lora_strength
                await self.update(session, blueprint)
                updated += 1
                managed_cards.append(blueprint)
            else:
                skipped += 1
                managed_cards.append(match)

        return {
            "created": created,
            "updated": updated,
            "skipped": skipped,
            "characters": managed_cards,
        }

    async def list_builtins(self, session: AsyncSession) -> list[CharacterCard]:
        cards = await self.list_all(session)
        return [card for card in cards if card.is_builtin]

    def _to_card(self, model: CharacterRefModel) -> CharacterCard:
        images_data = json.loads(model.images_json) if model.images_json else []
        metadata = json.loads(model.metadata_json or "{}")
        rich_metadata, extra_metadata = self._split_metadata(metadata)
        return CharacterCard(
            character_id=model.id,
            name=model.name,
            description=model.description,
            images=[CharacterRefImage(**img) for img in images_data],
            default_prompt_tokens=json.loads(model.default_prompt_tokens_json or "[]"),
            age_range=rich_metadata.get("age_range", ""),
            gender_presentation=rich_metadata.get("gender_presentation", ""),
            hairstyle=rich_metadata.get("hairstyle", ""),
            eye_color=rich_metadata.get("eye_color", ""),
            default_outfits=rich_metadata.get("default_outfits", []),
            alternate_outfits=rich_metadata.get("alternate_outfits", []),
            personality_tags=rich_metadata.get("personality_tags", []),
            expression_pack=rich_metadata.get("expression_pack", []),
            pose_pack=rich_metadata.get("pose_pack", []),
            voice_id=rich_metadata.get("voice_id", ""),
            default_voice_style=rich_metadata.get("default_voice_style", ""),
            lora_slot=rich_metadata.get("lora_slot", ""),
            source_type=rich_metadata.get("source_type", "user"),
            is_builtin=bool(rich_metadata.get("is_builtin", False)),
            builtin_slug=rich_metadata.get("builtin_slug", ""),
            registry_tags=rich_metadata.get("registry_tags", []),
            lora_id=model.lora_id,
            lora_strength=model.lora_strength,
            training_status=rich_metadata.get("training_status", "ready"),
            training_job_id=rich_metadata.get("training_job_id"),
            ready_for_mentions=bool(rich_metadata.get("ready_for_mentions", True)),
            mention_handle=rich_metadata.get("mention_handle", self.make_mention_handle(model.name, rich_metadata.get("builtin_slug", ""))),
            metadata=extra_metadata,
            created_at=model.created_at,
        )

    def _serialize_metadata(self, card: CharacterCard) -> dict[str, Any]:
        metadata = dict(card.metadata)
        metadata.update({
            "age_range": card.age_range,
            "gender_presentation": card.gender_presentation,
            "hairstyle": card.hairstyle,
            "eye_color": card.eye_color,
            "default_outfits": [item.model_dump() for item in card.default_outfits],
            "alternate_outfits": [item.model_dump() for item in card.alternate_outfits],
            "personality_tags": card.personality_tags,
            "expression_pack": [item.model_dump() for item in card.expression_pack],
            "pose_pack": [item.model_dump() for item in card.pose_pack],
            "voice_id": card.voice_id,
            "default_voice_style": card.default_voice_style,
            "lora_slot": card.lora_slot,
            "source_type": card.source_type,
            "is_builtin": card.is_builtin,
            "builtin_slug": card.builtin_slug,
            "registry_tags": card.registry_tags,
            "training_status": card.training_status,
            "training_job_id": card.training_job_id,
            "ready_for_mentions": card.ready_for_mentions,
            "mention_handle": card.mention_handle or self.make_mention_handle(card.name, card.builtin_slug),
        })
        return metadata

    def _split_metadata(self, metadata: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
        rich: dict[str, Any] = {}
        extra = dict(metadata)
        for key in self._RICH_METADATA_FIELDS:
            if key not in extra:
                continue
            rich[key] = extra.pop(key)
        return rich, extra

    def _pack_dir(self) -> Path:
        settings = get_settings()
        base = Path(settings.storage.data_dir) / "character_packs"
        base.mkdir(parents=True, exist_ok=True)
        return base

    def upload_character_images(
        self, name: str, source_paths: list[str]
    ) -> CharacterPack:
        pack_base = self._pack_dir() / name
        pack_base.mkdir(parents=True, exist_ok=True)

        copied: list[str] = []
        for src in source_paths:
            src_path = Path(src)
            if not src_path.exists():
                logger.warning("Character image not found: %s", src)
                continue
            dest = pack_base / src_path.name
            shutil.copy2(str(src_path), str(dest))
            copied.append(str(dest))

        pack = CharacterPack(name=name, base_dir=pack_base)
        pack.image_paths = copied
        manifest = pack_base / "pack.json"
        manifest.write_text(json.dumps(pack.to_dict(), indent=2))
        logger.info("Created character pack '%s' with %d images", name, len(copied))
        return pack

    def get_character_pack(self, name: str) -> CharacterPack | None:
        pack_base = self._pack_dir() / name
        manifest = pack_base / "pack.json"
        if not manifest.exists():
            return None
        data = json.loads(manifest.read_text())
        return CharacterPack.from_dict(data)

    def register_character_lora(self, name: str, lora_path: str) -> bool:
        pack = self.get_character_pack(name)
        if pack is None:
            logger.warning("Character pack '%s' not found", name)
            return False
        pack.lora_path = lora_path
        manifest = pack.base_dir / "pack.json"
        manifest.write_text(json.dumps(pack.to_dict(), indent=2))
        logger.info("Registered LoRA for character '%s': %s", name, lora_path)
        return True

    def list_packs(self) -> list[CharacterPack]:
        packs: list[CharacterPack] = []
        pack_dir = self._pack_dir()
        if not pack_dir.exists():
            return packs
        for child in sorted(pack_dir.iterdir()):
            if child.is_dir():
                manifest = child / "pack.json"
                if manifest.exists():
                    try:
                        data = json.loads(manifest.read_text())
                        packs.append(CharacterPack.from_dict(data))
                    except Exception as e:
                        logger.warning("Invalid pack at %s: %s", child, e)
        return packs
