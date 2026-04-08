from __future__ import annotations

import logging
import uuid
from collections import defaultdict
from datetime import datetime

from video_forge.core.enums import ModelRole
from video_forge.core.schemas.research import (
    AudienceAppealReport,
    RawTrendRecord,
    TrendCluster,
    TrendInsight,
)
from video_forge.providers.llm.base import LLMMessage
from video_forge.providers.llm.registry import get_llm_registry

logger = logging.getLogger(__name__)


class ResearchPipeline:
    def __init__(self, similarity_threshold: float = 0.7, min_cluster_size: int = 2):
        self.similarity_threshold = similarity_threshold
        self.min_cluster_size = min_cluster_size

    async def process(self, raw_trends: list[RawTrendRecord]) -> tuple[
        list[RawTrendRecord],
        list[TrendCluster],
        list[TrendInsight],
    ]:
        normalized = self._normalize(raw_trends)
        deduplicated = self._deduplicate(normalized)
        clusters = self._cluster(deduplicated)
        scored_clusters = self._score_clusters(clusters)
        insights = await self._enrich_clusters(scored_clusters)
        return deduplicated, scored_clusters, insights

    def _normalize(self, records: list[RawTrendRecord]) -> list[RawTrendRecord]:
        normalized: list[RawTrendRecord] = []
        for r in records:
            clean_topic = r.topic.strip()
            if not clean_topic:
                continue
            normalized.append(r.model_copy(update={"topic": clean_topic}))
        return normalized

    def _deduplicate(self, records: list[RawTrendRecord]) -> list[RawTrendRecord]:
        seen: dict[str, RawTrendRecord] = {}
        for r in records:
            key = r.topic.lower().strip()
            if key in seen:
                if r.raw_score > seen[key].raw_score:
                    seen[key] = r
            else:
                seen[key] = r
        return list(seen.values())

    def _cluster(self, records: list[RawTrendRecord]) -> list[TrendCluster]:
        topic_groups: dict[str, list[RawTrendRecord]] = defaultdict(list)

        for record in records:
            words = set(record.topic.lower().split())
            placed = False
            for key in list(topic_groups.keys()):
                key_words = set(key.lower().split())
                if len(words & key_words) >= max(1, min(len(words), len(key_words)) // 2):
                    topic_groups[key].append(record)
                    placed = True
                    break
            if not placed:
                topic_groups[record.topic].append(record)

        clusters: list[TrendCluster] = []
        for canonical, group_records in topic_groups.items():
            sources = list({r.source for r in group_records})
            aliases = list({r.topic for r in group_records if r.topic != canonical})
            max_score = max((r.raw_score for r in group_records), default=0.0)
            latest = max((r.timestamp for r in group_records), default=datetime.utcnow())

            clusters.append(TrendCluster(
                cluster_id=str(uuid.uuid4()),
                canonical_topic=canonical,
                aliases=aliases,
                source_coverage=sources,
                region=group_records[0].region if group_records else "global",
                recency=latest,
                momentum=max_score,
                raw_records=group_records,
                composite_score=0.0,
            ))

        return clusters

    def _score_clusters(self, clusters: list[TrendCluster]) -> list[TrendCluster]:
        for cluster in clusters:
            source_diversity = len(cluster.source_coverage) / 5.0
            recency_factor = 1.0
            volume_factor = min(len(cluster.raw_records) / 10.0, 1.0)
            momentum_norm = min(cluster.momentum / 100000.0, 1.0)

            cluster.composite_score = round(
                (source_diversity * 0.3 + recency_factor * 0.2 +
                 volume_factor * 0.25 + momentum_norm * 0.25) * 10,
                2,
            )

        clusters.sort(key=lambda c: c.composite_score, reverse=True)
        return clusters

    async def _enrich_clusters(self, clusters: list[TrendCluster]) -> list[TrendInsight]:
        insights: list[TrendInsight] = []

        registry = get_llm_registry()
        provider, settings = registry.get_provider_for_role(ModelRole.SUMMARIZER)

        for cluster in clusters[:10]:
            topic_context = f"Topic: {cluster.canonical_topic}\n"
            topic_context += f"Aliases: {', '.join(cluster.aliases[:5])}\n"
            topic_context += f"Sources: {', '.join(cluster.source_coverage)}\n"
            for rec in cluster.raw_records[:3]:
                if rec.description:
                    topic_context += f"- {rec.description[:200]}\n"

            prompt = (
                f"Analyze this trending topic for video content potential:\n\n{topic_context}\n\n"
                "Provide:\n1. Why people care about this\n2. Emotional drivers\n"
                "3. Visual motifs for video\n4. Story potential (1-10)\n"
                "5. Any sensitivity/risk markers\n"
                "Keep response concise."
            )

            try:
                response = await provider.generate(
                    [LLMMessage(role="user", content=prompt)],
                    settings,
                    system_prompt="You are a trend analyst specializing in video content creation.",
                )

                insights.append(TrendInsight(
                    cluster_id=cluster.cluster_id,
                    why_people_care=response.content[:500],
                    story_potential=cluster.composite_score,
                    source_urls=[r.url for r in cluster.raw_records[:5] if r.url],
                ))
            except Exception as e:
                logger.warning("Enrichment failed for cluster %s: %s", cluster.canonical_topic, e)
                insights.append(TrendInsight(cluster_id=cluster.cluster_id))

        return insights
