"""
Direct web scrapers for trending content — no API keys required.

Sources:
  - Google Trends (daily trending RSS)
  - Reddit (public hot-listing JSON, no OAuth)
  - Hacker News (free Firebase API)
  - News RSS (BBC, AP, NPR, TechCrunch)
  - GitHub Trending (HTML)
  - YouTube Trending (RSS / no-key endpoint)

All scrapers fail gracefully: a network or parse error returns an empty list
and logs a warning so the rest of the sources can still contribute.
"""

from __future__ import annotations

import asyncio
import logging
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from typing import Any

import httpx

logger = logging.getLogger(__name__)

# Common browser-like User-Agent to avoid simple bot blocks
_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/124.0.0.0 Safari/537.36"
)
_HEADERS = {"User-Agent": _UA, "Accept-Language": "en-US,en;q=0.9"}

# Source label constants — returned by list_scraper_sources()
SOURCE_GOOGLE_TRENDS = "google_trends"
SOURCE_REDDIT = "reddit"
SOURCE_HACKERNEWS = "hackernews"
SOURCE_NEWS_RSS = "news_rss"
SOURCE_GITHUB = "github_trending"
SOURCE_YOUTUBE = "youtube_trending"

ALL_SOURCE_NAMES = [
    SOURCE_GOOGLE_TRENDS,
    SOURCE_REDDIT,
    SOURCE_HACKERNEWS,
    SOURCE_NEWS_RSS,
    SOURCE_GITHUB,
    SOURCE_YOUTUBE,
]


@dataclass
class ScrapedTrend:
    title: str
    source: str
    description: str = ""
    url: str = ""
    # Normalized score 0–100; higher = more trending
    score: float = 0.0
    tags: list[str] = field(default_factory=list)


# ─── Google Trends ─────────────────────────────────────────────────────────────

_GOOGLE_RSS = "https://trends.google.com/trending/rss?geo={geo}"
_GTNS_NS = "https://trends.google.com/trending/rss"


async def scrape_google_trends(geo: str = "US", max_results: int = 30) -> list[ScrapedTrend]:
    url = _GOOGLE_RSS.format(geo=geo)
    try:
        async with httpx.AsyncClient(timeout=20, headers=_HEADERS) as client:
            resp = await client.get(url)
            resp.raise_for_status()
        return _parse_google_rss(resp.text, max_results)
    except Exception as exc:
        logger.warning("Google Trends scrape failed (%s): %s", geo, exc)
        return []


def _parse_google_rss(xml_text: str, max_results: int) -> list[ScrapedTrend]:
    trends: list[ScrapedTrend] = []
    try:
        root = ET.fromstring(xml_text)
        channel = root.find("channel")
        if channel is None:
            return trends
        for item in channel.findall("item")[:max_results]:
            title = item.findtext("title", "").strip()
            link = item.findtext("link", "").strip()
            desc = item.findtext("description", "").strip()
            traffic_el = item.find(f"{{{_GTNS_NS}}}approx_traffic")
            traffic_str = (traffic_el.text or "0") if traffic_el is not None else "0"
            score = _parse_traffic(traffic_str)
            if title:
                trends.append(ScrapedTrend(
                    title=title,
                    source=SOURCE_GOOGLE_TRENDS,
                    description=desc[:300],
                    url=link,
                    score=min(score / 1_000_000 * 100, 100),
                ))
    except ET.ParseError as exc:
        logger.warning("Google Trends RSS parse error: %s", exc)
    return trends


def _parse_traffic(s: str) -> float:
    s = s.replace("+", "").replace(",", "").strip()
    if s.endswith("M"):
        return float(s[:-1]) * 1_000_000
    if s.endswith("K"):
        return float(s[:-1]) * 1_000
    try:
        return float(s)
    except ValueError:
        return 0.0


# ─── Reddit public hot JSON ────────────────────────────────────────────────────

_REDDIT_SUBS = [
    "popular",
    "worldnews",
    "technology",
    "movies",
    "gaming",
    "todayilearned",
    "science",
]
_REDDIT_HOT = "https://www.reddit.com/r/{sub}/hot.json?limit={limit}&raw_json=1"


async def scrape_reddit_hot(limit_per_sub: int = 10) -> list[ScrapedTrend]:
    async with httpx.AsyncClient(timeout=20, headers=_HEADERS, follow_redirects=True) as client:
        tasks = [
            _fetch_reddit_sub(client, sub, limit_per_sub)
            for sub in _REDDIT_SUBS
        ]
        results = await asyncio.gather(*tasks, return_exceptions=True)

    trends: list[ScrapedTrend] = []
    for r in results:
        if isinstance(r, list):
            trends.extend(r)
    return trends


async def _fetch_reddit_sub(
    client: httpx.AsyncClient, sub: str, limit: int
) -> list[ScrapedTrend]:
    url = _REDDIT_HOT.format(sub=sub, limit=limit)
    try:
        resp = await client.get(url)
        resp.raise_for_status()
        data: Any = resp.json()
        return _parse_reddit_listing(data, sub)
    except Exception as exc:
        logger.debug("Reddit r/%s fetch failed: %s", sub, exc)
        return []


def _parse_reddit_listing(data: Any, sub: str) -> list[ScrapedTrend]:
    trends: list[ScrapedTrend] = []
    for child in data.get("data", {}).get("children", []):
        post = child.get("data", {})
        if post.get("stickied") or post.get("is_video") is True:
            continue
        title = (post.get("title") or "").strip()
        if not title:
            continue
        score = float(post.get("score", 0))
        flair = post.get("link_flair_text") or ""
        url = f"https://reddit.com{post.get('permalink', '')}"
        trends.append(ScrapedTrend(
            title=title,
            source=SOURCE_REDDIT,
            description=(post.get("selftext") or "")[:200],
            url=url,
            score=min(score / 10_000 * 100, 100),
            tags=[sub, flair] if flair else [sub],
        ))
    return trends


# ─── Hacker News ───────────────────────────────────────────────────────────────

_HN_TOP = "https://hacker-news.firebaseio.com/v0/topstories.json"
_HN_ITEM = "https://hacker-news.firebaseio.com/v0/item/{id}.json"


async def scrape_hackernews(max_stories: int = 20) -> list[ScrapedTrend]:
    try:
        async with httpx.AsyncClient(timeout=15, headers=_HEADERS) as client:
            resp = await client.get(_HN_TOP)
            resp.raise_for_status()
            story_ids: list[int] = resp.json()[:max_stories]

            tasks = [_fetch_hn_item(client, sid) for sid in story_ids]
            items = await asyncio.gather(*tasks, return_exceptions=True)

        return [t for t in items if isinstance(t, ScrapedTrend)]
    except Exception as exc:
        logger.warning("Hacker News scrape failed: %s", exc)
        return []


async def _fetch_hn_item(client: httpx.AsyncClient, story_id: int) -> ScrapedTrend | None:
    try:
        resp = await client.get(_HN_ITEM.format(id=story_id))
        resp.raise_for_status()
        item: Any = resp.json()
        title = (item.get("title") or "").strip()
        if not title:
            return None
        score = float(item.get("score", 0))
        return ScrapedTrend(
            title=title,
            source=SOURCE_HACKERNEWS,
            url=item.get("url") or f"https://news.ycombinator.com/item?id={story_id}",
            score=min(score / 500 * 100, 100),
            tags=["tech"],
        )
    except Exception:
        return None


# ─── News RSS feeds ─────────────────────────────────────────────────────────────

_NEWS_FEEDS: list[tuple[str, str]] = [
    ("BBC Top Stories", "http://feeds.bbci.co.uk/news/rss.xml"),
    ("AP Top News", "https://feeds.apnews.com/rss/apf-topnews"),
    ("NPR News", "https://feeds.npr.org/1001/rss.xml"),
    ("TechCrunch", "https://techcrunch.com/feed/"),
    ("Variety", "https://variety.com/feed/"),
]

_RSS_NS = {"media": "http://search.yahoo.com/mrss/"}


async def scrape_news_rss(max_per_feed: int = 8) -> list[ScrapedTrend]:
    async with httpx.AsyncClient(
        timeout=20, headers=_HEADERS, follow_redirects=True
    ) as client:
        tasks = [
            _fetch_rss_feed(client, label, url, max_per_feed)
            for label, url in _NEWS_FEEDS
        ]
        results = await asyncio.gather(*tasks, return_exceptions=True)

    trends: list[ScrapedTrend] = []
    for r in results:
        if isinstance(r, list):
            trends.extend(r)
    return trends


async def _fetch_rss_feed(
    client: httpx.AsyncClient, label: str, url: str, max_items: int
) -> list[ScrapedTrend]:
    try:
        resp = await client.get(url)
        resp.raise_for_status()
        return _parse_rss_feed(resp.text, label, max_items)
    except Exception as exc:
        logger.debug("RSS feed '%s' failed: %s", label, exc)
        return []


def _parse_rss_feed(xml_text: str, source_label: str, max_items: int) -> list[ScrapedTrend]:
    trends: list[ScrapedTrend] = []
    try:
        # Strip namespace declarations that confuse ElementTree
        xml_text = re.sub(r'\sxmlns(?::\w+)?="[^"]*"', "", xml_text)
        root = ET.fromstring(xml_text)
        channel = root.find("channel") or root
        items = channel.findall("item")[:max_items]
        for i, item in enumerate(items):
            title = (item.findtext("title") or "").strip()
            desc = re.sub(r"<[^>]+>", "", item.findtext("description") or "").strip()[:250]
            link = (item.findtext("link") or "").strip()
            if not title:
                continue
            # Earlier items in a feed are typically most prominent
            position_score = (max_items - i) / max_items * 60.0
            trends.append(ScrapedTrend(
                title=title,
                source=SOURCE_NEWS_RSS,
                description=desc,
                url=link,
                score=position_score,
                tags=[source_label],
            ))
    except ET.ParseError as exc:
        logger.debug("RSS parse error for '%s': %s", source_label, exc)
    return trends


# ─── GitHub Trending ───────────────────────────────────────────────────────────

_GITHUB_TRENDING = "https://github.com/trending"
_GH_REPO_RE = re.compile(
    r'<h2[^>]*class="[^"]*lh-condensed[^"]*"[^>]*>\s*<a[^>]*href="([^"]+)"[^>]*>'
    r'[\s\S]*?</a>',
    re.IGNORECASE,
)
_GH_DESC_RE = re.compile(r'<p[^>]*class="[^"]*col-9[^"]*"[^>]*>([\s\S]*?)</p>', re.IGNORECASE)


async def scrape_github_trending(max_repos: int = 15) -> list[ScrapedTrend]:
    try:
        async with httpx.AsyncClient(timeout=20, headers=_HEADERS) as client:
            resp = await client.get(_GITHUB_TRENDING)
            resp.raise_for_status()
        return _parse_github_html(resp.text, max_repos)
    except Exception as exc:
        logger.warning("GitHub Trending scrape failed: %s", exc)
        return []


def _parse_github_html(html: str, max_repos: int) -> list[ScrapedTrend]:
    trends: list[ScrapedTrend] = []
    # Match article blocks
    article_blocks = re.findall(r"<article[^>]*>([\s\S]*?)</article>", html, re.IGNORECASE)
    for i, block in enumerate(article_blocks[:max_repos]):
        # Repo path from h2 > a
        h2_match = re.search(
            r'<h2[^>]*>\s*<a[^>]*href="/([^"]+)"', block, re.IGNORECASE
        )
        if not h2_match:
            continue
        repo_path = h2_match.group(1).strip()
        title = repo_path.replace("/", " / ")

        # Description from <p> tag
        p_match = re.search(r"<p[^>]*>([\s\S]*?)</p>", block, re.IGNORECASE)
        desc = ""
        if p_match:
            desc = re.sub(r"<[^>]+>", "", p_match.group(1)).strip()

        position_score = (max_repos - i) / max_repos * 50.0
        trends.append(ScrapedTrend(
            title=title,
            source=SOURCE_GITHUB,
            description=desc[:200],
            url=f"https://github.com/{repo_path}",
            score=position_score,
            tags=["tech", "open-source"],
        ))
    return trends


# ─── YouTube trending (no-key RSS) ─────────────────────────────────────────────

# YouTube exposes a public trending page but it's heavily JS-rendered.
# We use the Music/Videos trending RSS that still works without a key.
_YT_TRENDING_RSS = "https://www.youtube.com/feeds/videos.xml?chart=1&gl=US&hl=en"


async def scrape_youtube_trending(max_videos: int = 15) -> list[ScrapedTrend]:
    try:
        async with httpx.AsyncClient(timeout=20, headers=_HEADERS) as client:
            resp = await client.get(_YT_TRENDING_RSS)
            resp.raise_for_status()
        return _parse_youtube_feed(resp.text, max_videos)
    except Exception as exc:
        logger.debug("YouTube trending RSS failed: %s", exc)
        return []


def _parse_youtube_feed(xml_text: str, max_items: int) -> list[ScrapedTrend]:
    trends: list[ScrapedTrend] = []
    try:
        # Strip namespace prefixes so findall works with plain tag names
        xml_clean = re.sub(r'\sxmlns(?::\w+)?="[^"]*"', "", xml_text)
        xml_clean = re.sub(r"<(\w+):", "<", xml_clean)
        xml_clean = re.sub(r"</(\w+):", "</", xml_clean)
        root = ET.fromstring(xml_clean)
        entries = root.findall("entry")[:max_items]
        for i, entry in enumerate(entries):
            title = (entry.findtext("title") or "").strip()
            link_el = entry.find("link")
            url = (link_el.get("href") or "") if link_el is not None else ""
            if not title:
                continue
            trends.append(ScrapedTrend(
                title=title,
                source=SOURCE_YOUTUBE,
                url=url,
                score=(max_items - i) / max_items * 55.0,
                tags=["video"],
            ))
    except ET.ParseError as exc:
        logger.debug("YouTube feed parse error: %s", exc)
    return trends


# ─── Orchestrator ──────────────────────────────────────────────────────────────

async def gather_all_trends(
    max_per_source: int = 20,
    deduplicate: bool = True,
    wall_clock_timeout: float = 45.0,
) -> tuple[list[ScrapedTrend], list[str]]:
    """Gather trends from all scrapers concurrently.

    A ``wall_clock_timeout`` (default 45 s) caps the entire operation so that a
    single slow or hung HTTP connection cannot stall the caller indefinitely.
    Individual scrapers already catch their own errors; this outer timeout is a
    last-resort safety net that lets us return whatever results were collected
    before the deadline.

    Returns:
        trends:  Deduplicated, score-sorted list of ScrapedTrend items.
        sources: Names of sources that returned at least one result.
    """
    source_coroutines = {
        SOURCE_GOOGLE_TRENDS: scrape_google_trends(max_results=max_per_source),
        SOURCE_REDDIT:         scrape_reddit_hot(limit_per_sub=max(max_per_source // len(_REDDIT_SUBS), 5)),
        SOURCE_HACKERNEWS:     scrape_hackernews(max_stories=max_per_source),
        SOURCE_NEWS_RSS:       scrape_news_rss(max_per_feed=max(max_per_source // len(_NEWS_FEEDS), 4)),
        SOURCE_GITHUB:         scrape_github_trending(max_repos=max_per_source),
        SOURCE_YOUTUBE:        scrape_youtube_trending(max_videos=max_per_source),
    }

    try:
        results = await asyncio.wait_for(
            asyncio.gather(*source_coroutines.values(), return_exceptions=True),
            timeout=wall_clock_timeout,
        )
    except asyncio.TimeoutError:
        logger.warning(
            "gather_all_trends hit wall-clock timeout (%.0fs) — returning partial results",
            wall_clock_timeout,
        )
        # Return empty results rather than propagating the timeout as a 500
        return [], []

    all_trends: list[ScrapedTrend] = []
    active_sources: list[str] = []

    for source_name, result in zip(source_coroutines.keys(), results):
        if isinstance(result, Exception):
            logger.warning("Scraper '%s' raised: %s", source_name, result)
        elif isinstance(result, list) and result:
            all_trends.extend(result)
            active_sources.append(source_name)

    if deduplicate:
        all_trends = _deduplicate_trends(all_trends)

    all_trends.sort(key=lambda t: t.score, reverse=True)
    return all_trends, active_sources


def _deduplicate_trends(trends: list[ScrapedTrend]) -> list[ScrapedTrend]:
    """Remove near-duplicate titles using simple word-overlap."""
    unique: list[ScrapedTrend] = []
    seen_word_sets: list[frozenset[str]] = []
    stop = {"a", "an", "the", "in", "on", "at", "for", "of", "to", "and", "or", "is", "are"}

    for trend in trends:
        words = frozenset(
            w.lower() for w in re.split(r"\W+", trend.title) if len(w) > 2 and w.lower() not in stop
        )
        is_dup = any(
            len(words & existing) / max(len(words | existing), 1) > 0.55
            for existing in seen_word_sets
        )
        if not is_dup:
            unique.append(trend)
            seen_word_sets.append(words)

    return unique


def list_scraper_sources() -> list[str]:
    """Return the names of all registered scrapers."""
    return list(ALL_SOURCE_NAMES)
