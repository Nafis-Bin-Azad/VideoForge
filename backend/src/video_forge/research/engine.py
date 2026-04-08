from __future__ import annotations

import asyncio
import logging
import time
import uuid
from typing import Any

from video_forge.config import get_settings
from video_forge.core.schemas.research import RawTrendRecord, ResearchRequest, ResearchResult
from video_forge.research.deep_research import DeepResearchEngine
from video_forge.research.pipeline import ResearchPipeline
from video_forge.research.sources.base import TrendSource

logger = logging.getLogger(__name__)


class ResearchEngine:
    def __init__(self):
        self._sources: dict[str, TrendSource] = {}
        self._pipeline = ResearchPipeline()
        self._deep_research = DeepResearchEngine()

    def register_source(self, source: TrendSource) -> None:
        self._sources[source.source_name] = source
        logger.debug("Registered trend source: %s", source.source_name)

    @property
    def available_sources(self) -> list[str]:
        return list(self._sources.keys())

    async def scan_trends(self, request: ResearchRequest | None = None) -> ResearchResult:
        start = time.time()
        settings = get_settings()
        req = request or ResearchRequest()
        request_id = str(uuid.uuid4())

        source_names = req.sources or settings.research.enabled_sources
        active_sources = [
            s for name, s in self._sources.items()
            if name in source_names
        ]

        if not active_sources:
            logger.warning("No active trend sources configured")
            return ResearchResult(request_id=request_id, total_sources_queried=0)

        all_raw: list[RawTrendRecord] = []
        tasks = []
        for source in active_sources:
            for region in req.regions:
                tasks.append(source.fetch_trends(
                    max_results=req.max_trends,
                    region=region,
                    language=req.language,
                ))

        results = await asyncio.gather(*tasks, return_exceptions=True)
        for result in results:
            if isinstance(result, Exception):
                logger.warning("Trend source failed: %s", result)
            else:
                all_raw.extend(result)

        deduplicated, clusters, insights = await self._pipeline.process(all_raw)

        top_n = min(10, len(clusters))
        top_clusters = clusters[:top_n]

        elapsed = time.time() - start

        return ResearchResult(
            request_id=request_id,
            raw_trends=deduplicated,
            clusters=clusters,
            insights=insights,
            top_clusters=top_clusters,
            total_sources_queried=len(active_sources),
            total_raw_trends=len(all_raw),
            total_clusters=len(clusters),
            processing_time_seconds=round(elapsed, 2),
        )

    async def research_topic(self, query: str) -> dict[str, Any]:
        return await self._deep_research.research_topic(query)

    async def deep_research_cluster(self, cluster_id: str, clusters: list) -> dict[str, Any]:
        target = next((c for c in clusters if c.cluster_id == cluster_id), None)
        if target is None:
            return {"error": f"Cluster {cluster_id} not found"}
        insight = await self._deep_research.research_cluster(target)
        return insight.model_dump()


_engine: ResearchEngine | None = None


def get_research_engine() -> ResearchEngine:
    global _engine
    if _engine is None:
        _engine = ResearchEngine()
    return _engine


async def init_research_engine() -> ResearchEngine:
    engine = get_research_engine()
    settings = get_settings()

    from video_forge.research.sources.google_trends import GoogleTrendsSource
    engine.register_source(GoogleTrendsSource())

    if settings.news_api_key:
        from video_forge.research.sources.news_api import NewsAPISource
        engine.register_source(NewsAPISource(api_key=settings.news_api_key))

    from video_forge.research.sources.gdelt import GDELTSource
    engine.register_source(GDELTSource())

    if settings.youtube_api_key:
        from video_forge.research.sources.youtube import YouTubeSource
        engine.register_source(YouTubeSource(api_key=settings.youtube_api_key))

    from video_forge.research.sources.reddit import RedditSource
    engine.register_source(RedditSource(
        client_id=settings.reddit_client_id,
        client_secret=settings.reddit_client_secret,
    ))

    logger.debug("Research engine initialized with sources: %s", engine.available_sources)
    return engine
