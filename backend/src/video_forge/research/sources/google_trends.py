from __future__ import annotations

import logging
from datetime import datetime

import httpx

from video_forge.core.schemas.research import RawTrendRecord
from video_forge.research.sources.base import TrendSource

logger = logging.getLogger(__name__)

GOOGLE_TRENDS_RSS = "https://trends.google.com/trending/rss?geo={geo}"


class GoogleTrendsSource(TrendSource):
    @property
    def source_name(self) -> str:
        return "google_trends"

    async def fetch_trends(
        self,
        max_results: int = 50,
        region: str = "global",
        language: str = "en",
    ) -> list[RawTrendRecord]:
        geo = "US" if region == "global" else region.upper()
        url = GOOGLE_TRENDS_RSS.format(geo=geo)

        try:
            async with httpx.AsyncClient(timeout=30) as client:
                response = await client.get(url)
                response.raise_for_status()
                return self._parse_rss(response.text, region, max_results)
        except Exception as e:
            logger.error("Google Trends fetch failed: %s", e)
            return []

    def _parse_rss(self, xml_text: str, region: str, max_results: int) -> list[RawTrendRecord]:
        import xml.etree.ElementTree as ET

        records: list[RawTrendRecord] = []
        try:
            root = ET.fromstring(xml_text)
            channel = root.find("channel")
            if channel is None:
                return records

            for item in channel.findall("item")[:max_results]:
                title = item.findtext("title", "")
                description = item.findtext("description", "")
                link = item.findtext("link", "")
                pub_date = item.findtext("pubDate", "")

                traffic_el = item.find("{https://trends.google.com/trending/rss}approx_traffic")
                traffic_str = traffic_el.text if traffic_el is not None else "0"
                score = self._parse_traffic(traffic_str)

                records.append(RawTrendRecord(
                    source=self.source_name,
                    topic=title,
                    title=title,
                    description=description,
                    url=link,
                    region=region,
                    raw_score=score,
                    metadata={"traffic": traffic_str, "pub_date": pub_date},
                ))
        except ET.ParseError as e:
            logger.warning("Failed to parse Google Trends RSS: %s", e)

        return records

    @staticmethod
    def _parse_traffic(traffic_str: str) -> float:
        cleaned = traffic_str.replace("+", "").replace(",", "").strip()
        if cleaned.endswith("K"):
            return float(cleaned[:-1]) * 1000
        if cleaned.endswith("M"):
            return float(cleaned[:-1]) * 1_000_000
        try:
            return float(cleaned)
        except ValueError:
            return 0.0
