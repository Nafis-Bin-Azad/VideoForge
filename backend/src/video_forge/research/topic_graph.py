from __future__ import annotations

import json
import logging
import uuid
from typing import Any

from pydantic import BaseModel, Field

from video_forge.core.enums import ModelRole
from video_forge.core.schemas.research import TrendCluster
from video_forge.providers.llm.base import LLMMessage, LLMSettings
from video_forge.providers.llm.registry import get_llm_registry

logger = logging.getLogger(__name__)


class TopicGraph:
    """Adjacency-list graph of topics with optional LLM-derived edges."""

    def __init__(self, graph_id: str | None = None) -> None:
        self.graph_id = graph_id or str(uuid.uuid4())
        self._adj: dict[str, dict[str, float]] = {}
        self._topics: dict[str, dict[str, Any]] = {}

    def add_topic(self, name: str, metadata: dict[str, Any] | None = None) -> None:
        key = name.strip()
        if not key:
            return
        self._topics.setdefault(key, {})
        if metadata:
            self._topics[key].update(metadata)
        self._adj.setdefault(key, {})

    def add_relation(self, a: str, b: str, weight: float = 1.0) -> None:
        if not a.strip() or not b.strip() or a == b:
            return
        self.add_topic(a)
        self.add_topic(b)
        self._adj.setdefault(a, {})[b] = max(weight, self._adj[a].get(b, 0.0))
        self._adj.setdefault(b, {})[a] = max(weight, self._adj[b].get(a, 0.0))

    def get_related(self, topic: str, min_weight: float = 0.0) -> list[tuple[str, float]]:
        edges = self._adj.get(topic, {})
        return sorted(
            ((t, w) for t, w in edges.items() if w >= min_weight),
            key=lambda x: -x[1],
        )

    def get_graph_data(self) -> dict[str, Any]:
        return {
            "graph_id": self.graph_id,
            "topics": dict(self._topics),
            "adjacency": {k: dict(v) for k, v in self._adj.items()},
        }

    def to_json(self) -> str:
        return json.dumps(self.get_graph_data(), ensure_ascii=False)

    @classmethod
    def from_json(cls, raw: str) -> TopicGraph:
        data = json.loads(raw)
        g = cls(graph_id=data.get("graph_id"))
        g._topics = dict(data.get("topics", {}))
        g._adj = {k: dict(v) for k, v in data.get("adjacency", {}).items()}
        return g

    async def build_from_clusters(self, clusters: list[TrendCluster]) -> None:
        topics = [c.canonical_topic for c in clusters if c.canonical_topic]
        for t in topics:
            self.add_topic(t, {"cluster_ids": [c.cluster_id for c in clusters if c.canonical_topic == t]})
        await self._llm_expand_relations(clusters)

    async def _llm_expand_relations(self, clusters: list[TrendCluster]) -> None:
        if len(clusters) < 2:
            return
        try:
            registry = get_llm_registry()
            provider, settings = registry.get_provider_for_role(ModelRole.METADATA)
        except Exception as e:
            logger.warning("TopicGraph: LLM unavailable, skipping relation extraction: %s", e)
            return

        lines = []
        for c in clusters[:40]:
            lines.append(f"- {c.canonical_topic}: momentum={c.momentum:.3f}; aliases={c.aliases[:5]}")

        prompt = (
            "Given these trend clusters, list undirected relationships between distinct topics.\n"
            "Respond with JSON: {\"relations\": [{\"a\": str, \"b\": str, \"weight\": float, \"note\": str}]}\n"
            "Only include pairs that are meaningfully related for content planning.\n\n"
            + "\n".join(lines)
        )

        class _RelPayload(BaseModel):
            relations: list[dict[str, Any]] = Field(default_factory=list)

        response = await provider.generate_structured(
            [LLMMessage(role="user", content=prompt)],
            _RelPayload,
            LLMSettings(model=settings.model, temperature=0.2, max_tokens=min(settings.max_tokens, 4096)),
            system_prompt="You extract concise topic relationships as JSON only.",
        )
        try:
            payload = _RelPayload.model_validate(response)
        except Exception:
            logger.warning("TopicGraph: failed to parse LLM relation payload")
            return

        for item in payload.relations:
            a = str(item.get("a", "")).strip()
            b = str(item.get("b", "")).strip()
            w = float(item.get("weight", 1.0))
            if a and b:
                self.add_relation(a, b, weight=max(0.0, w))
