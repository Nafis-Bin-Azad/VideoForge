from __future__ import annotations

import logging
from datetime import datetime, timedelta

import httpx

from video_forge.core.schemas.research import RawTrendRecord
from video_forge.research.sources.base import TrendSource

logger = logging.getLogger(__name__)

NEWS_API_TOP_HEADLINES = "https://newsapi.org/v2/top-headlines"
NEWS_API_EVERYTHING = "https://newsapi.org/v2/everything"


class NewsAPISource(TrendSource):
    def __init__(self, api_key: str):
        self.api_key = api_key

    @property
    def source_name(self) -> str:
        return "news_api"

    async def fetch_trends(
        self,
        max_results: int = 50,
        region: str = "global",
        language: str = "en",
    ) -> list[RawTrendRecord]:
        if not self.api_key:
            logger.warning("NewsAPI key not configured, skipping")
            return []

        records: list[RawTrendRecord] = []
        records.extend(await self._fetch_headlines(region, language, max_results // 2))
        records.extend(await self._fetch_trending_topics(language, max_results // 2))
        return records[:max_results]

    async def _fetch_headlines(
        self, region: str, language: str, limit: int
    ) -> list[RawTrendRecord]:
        country = "us" if region == "global" else region.lower()[:2]
        params = {
            "country": country,
            "pageSize": min(limit, 100),
            "apiKey": self.api_key,
        }

        try:
            async with httpx.AsyncClient(timeout=30) as client:
                resp = await client.get(NEWS_API_TOP_HEADLINES, params=params)
                resp.raise_for_status()
                data = resp.json()
        except Exception as e:
            logger.error("NewsAPI headlines fetch failed: %s", e)
            return []

        records: list[RawTrendRecord] = []
        for article in data.get("articles", []):
            records.append(RawTrendRecord(
                source=self.source_name,
                topic=article.get("title", ""),
                title=article.get("title", ""),
                description=article.get("description", "") or "",
                url=article.get("url", ""),
                region=region,
                raw_score=1.0,
                metadata={
                    "author": article.get("author", ""),
                    "source_name": article.get("source", {}).get("name", ""),
                    "published_at": article.get("publishedAt", ""),
                },
            ))
        return records

    async def _fetch_trending_topics(self, language: str, limit: int) -> list[RawTrendRecord]:
        since = (datetime.utcnow() - timedelta(days=1)).strftime("%Y-%m-%d")
        params = {
            "q": "trending OR viral OR breaking",
            "language": language,
            "from": since,
            "sortBy": "popularity",
            "pageSize": min(limit, 100),
            "apiKey": self.api_key,
        }

        try:
            async with httpx.AsyncClient(timeout=30) as client:
                resp = await client.get(NEWS_API_EVERYTHING, params=params)
                resp.raise_for_status()
                data = resp.json()
        except Exception as e:
            logger.error("NewsAPI everything fetch failed: %s", e)
            return []

        records: list[RawTrendRecord] = []
        for article in data.get("articles", []):
            records.append(RawTrendRecord(
                source=self.source_name,
                topic=article.get("title", ""),
                title=article.get("title", ""),
                description=article.get("description", "") or "",
                url=article.get("url", ""),
                region="global",
                raw_score=0.8,
                metadata={
                    "source_name": article.get("source", {}).get("name", ""),
                    "published_at": article.get("publishedAt", ""),
                    "category": "news_trending",
                },
            ))
        return records
