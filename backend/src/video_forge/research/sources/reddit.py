from __future__ import annotations

import logging
from datetime import datetime

import httpx

from video_forge.core.schemas.research import RawTrendRecord
from video_forge.research.sources.base import TrendSource

logger = logging.getLogger(__name__)

REDDIT_OAUTH_URL = "https://oauth.reddit.com"
REDDIT_TOKEN_URL = "https://www.reddit.com/api/v1/access_token"

TRENDING_SUBREDDITS = ["videos", "movies", "television", "documentary", "TrueOffMyChest", "worldnews", "technology", "science", "entertainment", "todayilearned"]


class RedditSource(TrendSource):
    def __init__(self, client_id: str = "", client_secret: str = ""):
        self.client_id = client_id
        self.client_secret = client_secret
        self._token: str | None = None

    @property
    def source_name(self) -> str:
        return "reddit"

    async def fetch_trends(
        self,
        max_results: int = 50,
        region: str = "global",
        language: str = "en",
    ) -> list[RawTrendRecord]:
        if not self.client_id or not self.client_secret:
            return await self._fetch_public(max_results, region)

        await self._authenticate()
        return await self._fetch_authenticated(max_results, region)

    async def _authenticate(self) -> None:
        try:
            async with httpx.AsyncClient(timeout=15) as client:
                resp = await client.post(
                    REDDIT_TOKEN_URL,
                    auth=(self.client_id, self.client_secret),
                    data={"grant_type": "client_credentials"},
                    headers={"User-Agent": "VideoForge/0.1"},
                )
                resp.raise_for_status()
                self._token = resp.json().get("access_token")
        except Exception as e:
            logger.error("Reddit auth failed: %s", e)
            self._token = None

    async def _fetch_authenticated(self, max_results: int, region: str) -> list[RawTrendRecord]:
        if not self._token:
            return await self._fetch_public(max_results, region)

        records: list[RawTrendRecord] = []
        per_sub = max(max_results // len(TRENDING_SUBREDDITS), 5)

        async with httpx.AsyncClient(timeout=30) as client:
            for sub in TRENDING_SUBREDDITS:
                try:
                    resp = await client.get(
                        f"{REDDIT_OAUTH_URL}/r/{sub}/hot",
                        params={"limit": str(per_sub)},
                        headers={
                            "Authorization": f"Bearer {self._token}",
                            "User-Agent": "VideoForge/0.1",
                        },
                    )
                    resp.raise_for_status()
                    data = resp.json()
                    records.extend(self._parse_listing(data, sub, region))
                except Exception as e:
                    logger.warning("Reddit fetch r/%s failed: %s", sub, e)

        return records[:max_results]

    async def _fetch_public(self, max_results: int, region: str) -> list[RawTrendRecord]:
        records: list[RawTrendRecord] = []
        per_sub = max(max_results // len(TRENDING_SUBREDDITS), 5)

        async with httpx.AsyncClient(timeout=30) as client:
            for sub in TRENDING_SUBREDDITS:
                try:
                    resp = await client.get(
                        f"https://www.reddit.com/r/{sub}/hot.json",
                        params={"limit": str(per_sub)},
                        headers={"User-Agent": "VideoForge/0.1"},
                    )
                    resp.raise_for_status()
                    data = resp.json()
                    records.extend(self._parse_listing(data, sub, region))
                except Exception as e:
                    logger.warning("Reddit public fetch r/%s failed: %s", sub, e)

        return records[:max_results]

    def _parse_listing(self, data: dict, subreddit: str, region: str) -> list[RawTrendRecord]:
        records: list[RawTrendRecord] = []
        for child in data.get("data", {}).get("children", []):
            post = child.get("data", {})
            if post.get("stickied"):
                continue
            score = post.get("score", 0)
            records.append(RawTrendRecord(
                source=self.source_name,
                topic=post.get("title", ""),
                title=post.get("title", ""),
                description=(post.get("selftext", "") or "")[:500],
                url=f"https://reddit.com{post.get('permalink', '')}",
                region=region,
                raw_score=float(score),
                metadata={
                    "subreddit": subreddit,
                    "score": score,
                    "num_comments": post.get("num_comments", 0),
                    "upvote_ratio": post.get("upvote_ratio", 0.0),
                    "created_utc": post.get("created_utc", 0),
                    "flair": post.get("link_flair_text", ""),
                },
            ))
        return records
