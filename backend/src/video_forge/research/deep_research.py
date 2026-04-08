from __future__ import annotations

import logging
from typing import Any

from video_forge.core.enums import ModelRole
from video_forge.core.schemas.research import TrendCluster, TrendInsight
from video_forge.providers.llm.base import LLMMessage
from video_forge.providers.llm.registry import get_llm_registry

logger = logging.getLogger(__name__)


class DeepResearchEngine:
    """Performs AI-powered deep research on trend clusters using search + LLM synthesis."""

    def __init__(self, max_search_queries: int = 5, max_sources_per_query: int = 10):
        self.max_search_queries = max_search_queries
        self.max_sources_per_query = max_sources_per_query

    async def research_cluster(self, cluster: TrendCluster) -> TrendInsight:
        search_queries = await self._plan_queries(cluster)
        all_results = await self._execute_searches(search_queries)
        insight = await self._synthesize(cluster, all_results)
        return insight

    async def research_topic(self, query: str) -> dict[str, Any]:
        search_queries = [query]
        expansion = await self._expand_query(query)
        search_queries.extend(expansion[:self.max_search_queries - 1])
        all_results = await self._execute_searches(search_queries)
        summary = await self._summarize_results(query, all_results)
        return {
            "query": query,
            "expanded_queries": search_queries,
            "total_sources": len(all_results),
            "summary": summary,
            "sources": [
                {"title": r.get("title", ""), "url": r.get("url", ""), "score": r.get("score", 0)}
                for r in all_results[:20]
            ],
        }

    async def _plan_queries(self, cluster: TrendCluster) -> list[str]:
        queries = [cluster.canonical_topic]

        registry = get_llm_registry()
        provider, settings = registry.get_provider_for_role(ModelRole.METADATA)

        prompt = (
            f"Given the topic '{cluster.canonical_topic}' "
            f"(aliases: {', '.join(cluster.aliases[:5])}), "
            f"generate {self.max_search_queries - 1} search queries to deeply research "
            "its relevance, audience interest, visual potential, and video content potential. "
            "Return one query per line, no numbering."
        )

        try:
            response = await provider.generate(
                [LLMMessage(role="user", content=prompt)],
                settings,
                system_prompt="You are a research query planner.",
            )
            lines = [l.strip() for l in response.content.strip().split("\n") if l.strip()]
            queries.extend(lines[:self.max_search_queries - 1])
        except Exception as e:
            logger.warning("Query planning failed: %s", e)

        return queries

    async def _expand_query(self, query: str) -> list[str]:
        registry = get_llm_registry()
        provider, settings = registry.get_provider_for_role(ModelRole.METADATA)

        prompt = (
            f"Expand this research query into {self.max_search_queries - 1} related search queries "
            f"to gather comprehensive information:\n\n{query}\n\n"
            "Return one query per line."
        )

        try:
            response = await provider.generate(
                [LLMMessage(role="user", content=prompt)],
                settings,
            )
            return [l.strip() for l in response.content.strip().split("\n") if l.strip()]
        except Exception as exc:
            logger.warning("Query expansion failed for '%s': %s", query, exc)
            return []

    async def _execute_searches(self, queries: list[str]) -> list[dict[str, Any]]:
        # Search provider is not active. To re-enable external search, add a
        # search provider under providers/search/, register it in a SearchRegistry,
        # and replace this method body with the search calls.
        logger.debug("Search disabled — %d queries skipped", len(queries))
        return []

    async def _synthesize(
        self, cluster: TrendCluster, search_results: list[dict[str, Any]]
    ) -> TrendInsight:
        registry = get_llm_registry()
        provider, settings = registry.get_provider_for_role(ModelRole.SUMMARIZER)

        context = f"Topic: {cluster.canonical_topic}\n"
        context += f"Aliases: {', '.join(cluster.aliases[:5])}\n\n"
        context += "Research findings:\n"
        for r in search_results[:10]:
            context += f"- [{r.get('title', '')}]({r.get('url', '')}): {r.get('content', '')[:300]}\n"

        prompt = (
            f"Analyze this topic for video content creation:\n\n{context}\n\n"
            "Provide:\n"
            "1. Why people care (2-3 sentences)\n"
            "2. Emotional drivers (list)\n"
            "3. Target audience segments (list)\n"
            "4. Visual motifs suitable for video (list)\n"
            "5. Timeline urgency (is this fleeting or lasting?)\n"
            "6. Virality potential (1-10)\n"
            "7. Story potential (1-10)\n"
            "8. Sensitivity/risk markers (list)\n"
        )

        try:
            response = await provider.generate(
                [LLMMessage(role="user", content=prompt)],
                settings,
                system_prompt="You are an expert video industry analyst and content strategist.",
            )
            return TrendInsight(
                cluster_id=cluster.cluster_id,
                why_people_care=response.content,
                source_urls=[r.get("url", "") for r in search_results[:10] if r.get("url")],
                search_summaries=[r.get("content", "")[:200] for r in search_results[:5]],
            )
        except Exception as e:
            logger.error("Synthesis failed: %s", e)
            return TrendInsight(cluster_id=cluster.cluster_id)

    async def _summarize_results(self, query: str, results: list[dict[str, Any]]) -> str:
        registry = get_llm_registry()
        provider, settings = registry.get_provider_for_role(ModelRole.SUMMARIZER)

        context = f"Research query: {query}\n\nFindings:\n"
        for r in results[:15]:
            context += f"- {r.get('title', '')}: {r.get('content', '')[:200]}\n"

        try:
            response = await provider.generate(
                [LLMMessage(role="user", content=f"Summarize these research findings:\n\n{context}")],
                settings,
                system_prompt="You are a research analyst. Provide a clear, cited summary.",
            )
            return response.content
        except Exception as e:
            logger.error("Summary failed: %s", e)
            return f"Summary unavailable. {len(results)} sources found."
