from __future__ import annotations

import logging

import httpx

from video_forge.core.schemas.research import RawTrendRecord
from video_forge.research.sources.base import TrendSource

logger = logging.getLogger(__name__)

YOUTUBE_API_BASE = "https://www.googleapis.com/youtube/v3"


class YouTubeSource(TrendSource):
    def __init__(self, api_key: str):
        self.api_key = api_key

    @property
    def source_name(self) -> str:
        return "youtube"

    async def fetch_trends(
        self,
        max_results: int = 50,
        region: str = "global",
        language: str = "en",
    ) -> list[RawTrendRecord]:
        if not self.api_key:
            logger.warning("YouTube API key not configured, skipping")
            return []

        records: list[RawTrendRecord] = []
        records.extend(await self._fetch_popular(region, max_results // 2))
        records.extend(await self._fetch_search_trending(region, language, max_results // 2))
        return records[:max_results]

    async def _fetch_popular(self, region: str, limit: int) -> list[RawTrendRecord]:
        region_code = "US" if region == "global" else region.upper()[:2]
        params = {
            "part": "snippet,statistics",
            "chart": "mostPopular",
            "regionCode": region_code,
            "videoCategoryId": "1",
            "maxResults": str(min(limit, 50)),
            "key": self.api_key,
        }

        try:
            async with httpx.AsyncClient(timeout=30) as client:
                resp = await client.get(f"{YOUTUBE_API_BASE}/videos", params=params)
                resp.raise_for_status()
                data = resp.json()
        except Exception as e:
            logger.error("YouTube popular fetch failed: %s", e)
            return []

        records: list[RawTrendRecord] = []
        for item in data.get("items", []):
            snippet = item.get("snippet", {})
            stats = item.get("statistics", {})
            view_count = int(stats.get("viewCount", 0))
            records.append(RawTrendRecord(
                source=self.source_name,
                topic=snippet.get("title", ""),
                title=snippet.get("title", ""),
                description=snippet.get("description", "")[:500],
                url=f"https://youtube.com/watch?v={item['id']}",
                region=region,
                raw_score=view_count / 1_000_000,
                metadata={
                    "channel": snippet.get("channelTitle", ""),
                    "published_at": snippet.get("publishedAt", ""),
                    "view_count": view_count,
                    "like_count": int(stats.get("likeCount", 0)),
                    "category": snippet.get("categoryId", ""),
                },
            ))
        return records

    async def _fetch_search_trending(
        self, region: str, language: str, limit: int
    ) -> list[RawTrendRecord]:
        region_code = "US" if region == "global" else region.upper()[:2]
        params = {
            "part": "snippet",
            "q": "trending viral",
            "type": "video",
            "order": "viewCount",
            "publishedAfter": self._recent_iso(),
            "regionCode": region_code,
            "relevanceLanguage": language,
            "maxResults": str(min(limit, 50)),
            "key": self.api_key,
        }

        try:
            async with httpx.AsyncClient(timeout=30) as client:
                resp = await client.get(f"{YOUTUBE_API_BASE}/search", params=params)
                resp.raise_for_status()
                data = resp.json()
        except Exception as e:
            logger.error("YouTube search fetch failed: %s", e)
            return []

        records: list[RawTrendRecord] = []
        for item in data.get("items", []):
            snippet = item.get("snippet", {})
            video_id = item.get("id", {}).get("videoId", "")
            records.append(RawTrendRecord(
                source=self.source_name,
                topic=snippet.get("title", ""),
                title=snippet.get("title", ""),
                description=snippet.get("description", "")[:500],
                url=f"https://youtube.com/watch?v={video_id}" if video_id else "",
                region=region,
                raw_score=0.5,
                metadata={
                    "channel": snippet.get("channelTitle", ""),
                    "published_at": snippet.get("publishedAt", ""),
                    "category": "video_search",
                },
            ))
        return records

    @staticmethod
    def _recent_iso() -> str:
        from datetime import datetime, timedelta
        return (datetime.utcnow() - timedelta(days=7)).strftime("%Y-%m-%dT00:00:00Z")
