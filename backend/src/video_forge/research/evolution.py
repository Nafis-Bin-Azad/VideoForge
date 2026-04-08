from __future__ import annotations

import asyncio
import gzip
import json
import logging
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from video_forge.config import get_settings
from video_forge.core.enums import ModelRole
from video_forge.core.schemas.research import ResearchResult, TrendCluster
from video_forge.providers.llm.base import LLMMessage, LLMSettings
from video_forge.providers.llm.registry import get_llm_registry

logger = logging.getLogger(__name__)


@dataclass
class TrendDelta:
    topic: str
    state: str
    previous_score: float | None = None
    current_score: float | None = None


@dataclass
class EvolutionSummary:
    rising: list[str] = field(default_factory=list)
    falling: list[str] = field(default_factory=list)
    stable: list[str] = field(default_factory=list)
    new: list[str] = field(default_factory=list)
    disappeared: list[str] = field(default_factory=list)
    deltas: list[TrendDelta] = field(default_factory=list)


class TrendEvolutionTracker:
    """Compare trend scans over time, persist snapshots, and expand search terms via LLM."""

    def __init__(self, snapshots_root: Path | None = None) -> None:
        settings = get_settings()
        base = Path(settings.storage.data_dir) / "snapshots"
        self._root = snapshots_root or base

    def _snapshot_path(self, source: str, day: date) -> Path:
        safe = source.replace("/", "_").replace("\\", "_")
        return self._root / safe / f"{day.isoformat()}.json.gz"

    async def store_source_snapshot(self, source: str, day: date | None, payload: Any) -> Path:
        d = day or date.today()
        path = self._snapshot_path(source, d)
        path.parent.mkdir(parents=True, exist_ok=True)
        raw = json.dumps(payload, default=_json_default, ensure_ascii=False).encode("utf-8")

        def _write() -> None:
            path.write_bytes(gzip.compress(raw))

        await asyncio.to_thread(_write)
        return path

    def track(
        self,
        current_result: ResearchResult,
        previous_results: list[ResearchResult],
    ) -> EvolutionSummary:
        prev_topics: dict[str, float] = {}
        for pr in previous_results:
            for t, score in self._cluster_scores(pr.clusters).items():
                prev_topics[t] = max(prev_topics.get(t, score), score)

        cur_scores = self._cluster_scores(current_result.clusters)
        summary = EvolutionSummary()

        for t, score in cur_scores.items():
            if t not in prev_topics:
                summary.new.append(t)
                summary.deltas.append(TrendDelta(topic=t, state="new", current_score=score))
            else:
                delta = score - prev_topics[t]
                if delta > 0.05:
                    summary.rising.append(t)
                    summary.deltas.append(
                        TrendDelta(topic=t, state="rising", previous_score=prev_topics[t], current_score=score)
                    )
                elif delta < -0.05:
                    summary.falling.append(t)
                    summary.deltas.append(
                        TrendDelta(topic=t, state="falling", previous_score=prev_topics[t], current_score=score)
                    )
                else:
                    summary.stable.append(t)
                    summary.deltas.append(
                        TrendDelta(topic=t, state="stable", previous_score=prev_topics[t], current_score=score)
                    )

        for t in prev_topics:
            if t not in cur_scores:
                summary.disappeared.append(t)
                summary.deltas.append(TrendDelta(topic=t, state="disappeared", previous_score=prev_topics[t]))

        return summary

    def get_evolution_summary(self, summary: EvolutionSummary) -> dict[str, Any]:
        return {
            "rising": summary.rising,
            "falling": summary.falling,
            "stable": summary.stable,
            "new": summary.new,
            "disappeared": summary.disappeared,
            "deltas": [
                {
                    "topic": d.topic,
                    "state": d.state,
                    "previous_score": d.previous_score,
                    "current_score": d.current_score,
                }
                for d in summary.deltas
            ],
        }

    async def expand_query_terms(self, query: str, max_terms: int = 12) -> list[str]:
        if not query.strip():
            return []
        try:
            registry = get_llm_registry()
            provider, settings = registry.get_provider_for_role(ModelRole.METADATA)
        except Exception as e:
            logger.warning("TrendEvolutionTracker: LLM unavailable for query expansion: %s", e)
            return [query]

        prompt = (
            "Generate related web search terms for trend research.\n"
            f"Seed query: {query}\n"
            f"Return JSON {{\"terms\": [\"...\"]}} with at most {max_terms} short phrases."
        )

        class TermsPayload(BaseModel):
            terms: list[str] = Field(default_factory=list)

        response = await provider.generate_structured(
            [LLMMessage(role="user", content=prompt)],
            TermsPayload,
            LLMSettings(model=settings.model, temperature=0.3, max_tokens=1024),
            system_prompt="Return JSON only.",
        )
        try:
            payload = TermsPayload.model_validate(response)
        except Exception as exc:
            logger.warning("Query expansion response validation failed: %s", exc)
            return [query]
        terms = [t.strip() for t in payload.terms if t.strip()]
        if query not in terms:
            terms.insert(0, query)
        return terms[:max_terms]

    @staticmethod
    def _cluster_scores(clusters: list[TrendCluster]) -> dict[str, float]:
        out: dict[str, float] = {}
        for c in clusters:
            if not c.canonical_topic:
                continue
            out[c.canonical_topic] = float(c.composite_score or c.momentum or 0.0)
        return out


def _json_default(obj: Any) -> Any:
    if isinstance(obj, datetime):
        return obj.isoformat()
    raise TypeError(f"Object of type {type(obj).__name__} is not JSON serializable")
