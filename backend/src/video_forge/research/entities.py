from __future__ import annotations

import logging
from enum import StrEnum

from pydantic import BaseModel, Field

from video_forge.core.enums import ModelRole
from video_forge.core.schemas.research import TrendCluster
from video_forge.providers.llm.base import LLMMessage, LLMSettings
from video_forge.providers.llm.registry import get_llm_registry

logger = logging.getLogger(__name__)


class EntityType(StrEnum):
    CHARACTER = "character"
    FRANCHISE = "franchise"
    CREATOR = "creator"
    STUDIO = "studio"
    GENRE = "genre"
    THEME = "theme"


class Entity(BaseModel):
    name: str
    entity_type: EntityType
    source: str = ""
    confidence: float = 0.0
    aliases: list[str] = Field(default_factory=list)


class _EntityBatch(BaseModel):
    entities: list[Entity] = Field(default_factory=list)


class EntityExtractor:
    """LLM-based named entity extraction from trend text."""

    async def extract_entities(self, text: str, source: str = "inline") -> list[Entity]:
        if not text.strip():
            return []
        try:
            registry = get_llm_registry()
            provider, settings = registry.get_provider_for_role(ModelRole.METADATA)
        except Exception as e:
            logger.warning("EntityExtractor: LLM unavailable: %s", e)
            return []

        prompt = (
            "Extract named entities relevant to video trends from the text.\n"
            "Entity types: character, franchise, creator, studio, genre, theme.\n"
            "Return JSON {\"entities\": [{\"name\", \"entity_type\", \"confidence\", \"aliases\"}]}.\n"
            f"Source label: {source}\n\n"
            f"TEXT:\n{text[:12000]}"
        )

        response = await provider.generate_structured(
            [LLMMessage(role="user", content=prompt)],
            _EntityBatch,
            LLMSettings(model=settings.model, temperature=0.1, max_tokens=min(settings.max_tokens, 4096)),
            system_prompt="You return compact JSON only. Use lowercase entity_type enum values.",
        )
        try:
            batch = _EntityBatch.model_validate(response)
        except Exception:
            logger.warning("EntityExtractor: parse failed, returning empty")
            return []

        out: list[Entity] = []
        for ent in batch.entities:
            out.append(ent.model_copy(update={"source": ent.source or source}))
        return out

    async def extract_from_clusters(self, clusters: list[TrendCluster]) -> list[Entity]:
        chunks: list[str] = []
        for c in clusters:
            parts = [
                c.canonical_topic,
                " ".join(c.aliases),
                " ".join(c.recommended_genres),
                c.emotional_tone,
            ]
            for r in c.raw_records[:5]:
                parts.extend([r.title, r.description, r.topic])
            chunks.append("\n".join(p for p in parts if p))

        text = "\n\n".join(chunks)[:20000]
        return await self.extract_entities(text, source="trend_clusters")
