from __future__ import annotations

import logging

import httpx

from video_forge.core.schemas.research import RawTrendRecord
from video_forge.research.sources.base import TrendSource

logger = logging.getLogger(__name__)

GDELT_DOC_API = "https://api.gdeltproject.org/api/v2/doc/doc"


class GDELTSource(TrendSource):
    @property
    def source_name(self) -> str:
        return "gdelt"

    async def fetch_trends(
        self,
        max_results: int = 50,
        region: str = "global",
        language: str = "en",
    ) -> list[RawTrendRecord]:
        params = {
            "query": "trending OR viral OR technology OR entertainment",
            "mode": "ArtList",
            "maxrecords": str(min(max_results, 250)),
            "format": "json",
            "sort": "DateDesc",
            "sourcelang": language,
        }

        try:
            async with httpx.AsyncClient(timeout=30) as client:
                resp = await client.get(GDELT_DOC_API, params=params)
                resp.raise_for_status()
                data = resp.json()
        except Exception as e:
            logger.error("GDELT fetch failed: %s", e)
            return []

        records: list[RawTrendRecord] = []
        for article in data.get("articles", []):
            title = article.get("title", "")
            records.append(RawTrendRecord(
                source=self.source_name,
                topic=title,
                title=title,
                description="",
                url=article.get("url", ""),
                region=region,
                language=article.get("language", language),
                raw_score=float(article.get("socialimage", 0) or 0),
                metadata={
                    "domain": article.get("domain", ""),
                    "seendate": article.get("seendate", ""),
                    "tone": article.get("tone", ""),
                },
            ))
        return records[:max_results]
