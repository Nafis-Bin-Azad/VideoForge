"""
Trend routes — powered entirely by direct web scrapers + local LLM.

Endpoints:
  GET  /api/trends/sources             — list scraper source names
  POST /api/trends/scan                — scan all sources, return ResearchResult
  POST /api/trends/story-concept       — scan + LLM → video concept (create-scene helper)
  POST /api/trends/research-topic      — deep-research a specific topic (DDG + Wikipedia)
  POST /api/trends/generate-story      — LLM story generation from enriched context
  POST /api/trends/trend-to-video      — research + story + start pipeline scene job
  GET  /api/trends/auto-mode           — current auto-mode state
  POST /api/trends/auto-mode           — enable / disable auto-mode
  GET  /api/trends/auto-mode/logs      — streaming activity log for auto-mode
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import urllib.parse
from datetime import datetime
from typing import Any

from fastapi import APIRouter
from pydantic import BaseModel, field_validator

from video_forge.core.enums import ModelRole
from video_forge.core.schemas.research import RawTrendRecord, ResearchResult, TrendCluster
from video_forge.providers.llm.registry import get_llm_registry
from video_forge.research.scrapers import (
    ScrapedTrend,
    gather_all_trends,
    list_scraper_sources,
)

logger = logging.getLogger(__name__)
router = APIRouter()

# ─── LLM system prompts ────────────────────────────────────────────────────────

TREND_CONCEPT_SYSTEM_PROMPT = (
    "You are a video story concept writer. Transform trending topics into cinematic video scene concepts. "
    "Output valid JSON only — no markdown, no extra text.\n\n"
    "Pick the most visually interesting topic from the list and write a video story concept inspired by it. "
    "Do NOT use real names or brands.\n\n"
    "Return exactly this JSON structure:\n"
    "{\"concept\": \"One flowing paragraph (4-6 sentences, present tense) describing the scene, "
    "characters, action, and environment. Include dialogue and sound effects.\", "
    "\"premise\": \"One sentence story premise\", "
    "\"mood\": \"single mood word\", "
    "\"location_hint\": \"scene location\", "
    "\"director_notes\": \"brief notes\"}"
)

STORY_GENERATION_SYSTEM_PROMPT = (
    "You are an expert cinematic video story writer for LTX-2.3 video generation. You receive a real-world "
    "trending topic with research context and generate a compelling video story concept. "
    "Output valid JSON only — no markdown.\n\n"
    "## TASK\n"
    "Transform the trending topic into an original video story. Do NOT use real names or brands.\n\n"
    "## CRITICAL PROMPT REQUIREMENTS FOR LTX-2.3\n"
    "The `concept` field is the actual video generation prompt. It MUST follow LTX-2.3 rules:\n"
    "- ONE flowing paragraph, present tense, 6-10 sentences.\n"
    "- SPOKEN DIALOGUE (MANDATORY): Characters MUST speak. Write all spoken dialogue inside "
    "double quotation marks woven into the action description. Include at least 2-3 distinct "
    "lines of speech. Example: '...she turns and says \"We need to move now\" while...'\n"
    "- AUDIO / SOUND EFFECTS (MANDATORY): Explicitly describe ambient sounds, environmental "
    "audio, and sound effects throughout. Examples: 'footsteps echo on wet stone', 'thunder "
    "rumbles in the distance', 'keys jingle', 'a clock ticks loudly', 'rain hammers the roof'. "
    "Include at least 3-4 distinct sound descriptions.\n"
    "- Use precise cinema shot terms (medium shot, close-up, tracking shot, etc.).\n"
    "- Include camera movement descriptions.\n"
    "- Use second-by-second timeline markers for 20s duration.\n\n"
    "## OUTPUT FORMAT (JSON only — no markdown fences)\n"
    "{\n"
    "  \"title\": \"Original video title inspired by the trend\",\n"
    "  \"premise\": \"2-3 sentence story premise\",\n"
    "  \"mood\": \"1-3 mood words\",\n"
    "  \"location_hint\": \"3-6 word setting description\",\n"
    "  \"concept\": \"Full scene concept paragraph. Cinematic photorealistic scene, natural lighting, "
    "film-quality production. Describe the opening scene in present tense, "
    "6-8 sentences. MUST include character dialogue in quotation marks and explicit sound effects "
    "and ambient audio descriptions. Include shot type, character, action, camera, atmosphere.\",\n"
    "  \"director_notes\": \"Camera and lighting direction, 1-2 sentences\",\n"
    "  \"themes\": [\"theme1\", \"theme2\"],\n"
    "  \"character_description\": \"Brief description of main character appearance\"\n"
    "}"
)

# ─── Pydantic schemas ──────────────────────────────────────────────────────────


class StoryConceptRequest(BaseModel):
    max_trends: int = 30
    regions: list[str] = ["global"]


class StoryConceptResponse(BaseModel):
    concept: str = ""
    premise: str = ""
    mood: str = ""
    location_hint: str = ""
    director_notes: str = ""
    inspired_by: list[str] = []
    sources_used: list[str] = []
    error: str = ""


class TrendResearchRequest(BaseModel):
    topic: str
    max_results: int = 10


class TrendResearchResponse(BaseModel):
    topic: str
    context: str = ""
    summary: str = ""
    sources: list[str] = []
    error: str = ""


class StoryGenerationRequest(BaseModel):
    topic: str
    context: str = ""
    summary: str = ""
    mood: str = ""


class GeneratedStory(BaseModel):
    title: str = ""
    premise: str = ""
    concept: str = ""
    director_notes: str = ""
    mood: str = ""
    location_hint: str = ""
    themes: list[str] = []
    character_description: str = ""
    error: str = ""

    @field_validator(
        "title", "premise", "concept", "director_notes",
        "mood", "location_hint", "character_description", "error",
        mode="before",
    )
    @classmethod
    def coerce_to_str(cls, v: object) -> str:
        if isinstance(v, list):
            return ", ".join(str(x) for x in v)
        if v is None:
            return ""
        return str(v)

    @field_validator("themes", mode="before")
    @classmethod
    def coerce_to_list(cls, v: object) -> list[str]:
        if isinstance(v, str):
            return [s.strip() for s in v.split(",") if s.strip()]
        if isinstance(v, list):
            return [str(x) for x in v]
        return []


class TrendToVideoRequest(BaseModel):
    topic: str
    context: str = ""
    concept: str = ""        # pre-generated concept (skip LLM if provided)
    director_notes: str = ""
    premise: str = ""
    mood: str = ""
    location_hint: str = ""
    video_length: str = "20_sec"
    resolution: str = "720p"
    aspect_ratio: str = "16:9"


class TrendToVideoResponse(BaseModel):
    job_id: str = ""
    concept: str = ""
    story_title: str = ""
    message: str = ""
    error: str = ""


class AutoModeConfig(BaseModel):
    enabled: bool
    interval_minutes: int = 30
    max_videos_per_run: int = 1


class AutoModeState(BaseModel):
    enabled: bool = False
    interval_minutes: int = 30
    max_videos_per_run: int = 1
    status: str = "idle"          # idle | scanning | generating | running
    last_run_at: str | None = None
    next_run_at: str | None = None
    runs_completed: int = 0
    current_job_ids: list[str] = []
    logs: list[str] = []


# ─── Auto-mode global state ────────────────────────────────────────────────────

_auto_state = AutoModeState()
_auto_task: asyncio.Task | None = None
_MAX_LOG_LINES = 200


def _auto_log(msg: str) -> None:
    ts = datetime.now().strftime("%H:%M:%S")
    line = f"[{ts}] {msg}"
    logger.info("AutoMode: %s", msg)
    _auto_state.logs.append(line)
    if len(_auto_state.logs) > _MAX_LOG_LINES:
        _auto_state.logs = _auto_state.logs[-_MAX_LOG_LINES:]


# ─── Internal helpers ──────────────────────────────────────────────────────────

_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "en-US,en;q=0.9",
}


async def _ddg_search(query: str, max_results: int = 8) -> list[tuple[str, str]]:
    """DuckDuckGo HTML search — returns list of (title, snippet)."""
    import httpx
    encoded = urllib.parse.quote_plus(query)
    url = f"https://html.duckduckgo.com/html/?q={encoded}"
    try:
        async with httpx.AsyncClient(timeout=15, headers=_HEADERS, follow_redirects=True) as c:
            resp = await c.get(url)
            resp.raise_for_status()
        html = resp.text
        # Extract result titles and snippets
        title_re = re.compile(r'class="result__title"[^>]*>.*?<a[^>]*>(.*?)</a>', re.S | re.I)
        snippet_re = re.compile(r'class="result__snippet"[^>]*>(.*?)</div>', re.S | re.I)
        titles = [re.sub(r"<[^>]+>", "", t).strip() for t in title_re.findall(html)]
        snips = [re.sub(r"<[^>]+>", "", s).strip() for s in snippet_re.findall(html)]
        pairs = list(zip(titles, snips))[:max_results]
        return pairs
    except Exception as exc:
        logger.debug("DDG search failed for '%s': %s", query, exc)
        return []


async def _wikipedia_summary(topic: str) -> tuple[str, str]:
    """Returns (summary_text, page_url) from Wikipedia REST API."""
    import httpx
    encoded = urllib.parse.quote(topic.replace(" ", "_"))
    url = f"https://en.wikipedia.org/api/rest_v1/page/summary/{encoded}"
    try:
        async with httpx.AsyncClient(timeout=10, headers=_HEADERS) as c:
            resp = await c.get(url)
            if resp.status_code == 200:
                data = resp.json()
                return data.get("extract", ""), data.get("content_urls", {}).get("desktop", {}).get("page", "")
    except Exception:
        pass
    return "", ""


def _parse_llm_json(raw: str) -> dict:
    text = (raw or "").strip()
    if not text:
        raise ValueError("LLM returned an empty response")
    text = re.sub(r"^```(?:json)?\s*", "", text, flags=re.MULTILINE)
    text = re.sub(r"\s*```$", "", text, flags=re.MULTILINE)
    text = text.strip()
    brace = text.find("{")
    if brace != -1:
        text = text[brace:]
    end_brace = text.rfind("}")
    if end_brace != -1:
        text = text[: end_brace + 1]
    if not text:
        raise ValueError("No JSON object found in LLM response")
    return json.loads(text)


async def _call_llm_planner(user_msg: str, system_prompt: str) -> str:
    from video_forge.providers.llm.base import LLMMessage
    registry = get_llm_registry()
    messages = [LLMMessage(role="user", content=user_msg)]
    response, _ = await registry.generate_for_role(
        ModelRole.PLANNER,
        messages,
        system_prompt=system_prompt,
        json_mode=True,
    )
    return getattr(response, "content", "") or ""


def _build_story_user_message(
    topic: str, context: str, summary: str, mood: str
) -> str:
    lines = [
        f"TRENDING TOPIC: {topic}\n",
    ]
    if summary:
        lines.append(f"BACKGROUND:\n{summary[:800]}\n")
    if context:
        lines.append(f"RESEARCH CONTEXT:\n{context[:1200]}\n")
    if mood:
        lines.append(f"DESIRED MOOD: {mood}\n")
    lines.append(
        "Generate a video story concept for this trend. Return JSON only."
    )
    return "\n".join(lines)


def _build_trend_user_message(trends: list[ScrapedTrend]) -> str:
    lines = [f"TODAY'S TRENDING TOPICS ({len(trends)} items):\n"]
    for i, trend in enumerate(trends[:20], 1):
        tag_str = ", ".join(trend.tags[:3]) if trend.tags else "general"
        lines.append(
            f"{i}. [{trend.source}] {trend.title}\n"
            f"   Tags: {tag_str}\n"
            + (f"   Context: {trend.description[:150]}\n" if trend.description else "")
        )
    lines.append(
        "\nUsing the most compelling topic, write a video scene concept. Return JSON only."
    )
    return "\n".join(lines)


def _trends_to_raw_records(trends: list[ScrapedTrend]) -> list[RawTrendRecord]:
    return [
        RawTrendRecord(
            source=t.source,
            topic=t.title,
            title=t.title,
            description=t.description,
            url=t.url,
            region="global",
            raw_score=t.score,
            metadata={"tags": t.tags},
        )
        for t in trends
    ]


def _trends_to_clusters(trends: list[ScrapedTrend]) -> list[TrendCluster]:
    import uuid
    clusters: list[TrendCluster] = []
    for item in trends:
        clusters.append(TrendCluster(
            cluster_id=str(uuid.uuid4()),
            canonical_topic=item.title,
            source_coverage=[item.source],
            momentum=item.score,
            composite_score=round(item.score / 10, 2),
            video_adaptability_score=round(item.score / 10, 2),
            emotional_tone="",
            recommended_genres=[],
        ))
    clusters.sort(key=lambda c: c.composite_score, reverse=True)
    return clusters


# ─── Auto-mode background task ─────────────────────────────────────────────────

async def _auto_mode_loop() -> None:
    global _auto_state
    from video_forge.config import get_settings as _get_settings
    from video_forge.core.enums import JobStage
    from video_forge.core.schemas.job import JobCreate
    from video_forge.database import get_db_session
    from video_forge.jobs.manager import JobManager

    _auto_log("Auto-mode started")
    while _auto_state.enabled:
        _auto_state.status = "scanning"
        _auto_log("Scanning for trending topics…")
        try:
            trends, sources = await gather_all_trends(max_per_source=20)
            if not trends:
                _auto_log("No trends found — will retry next interval")
            else:
                top = trends[: _auto_state.max_videos_per_run]
                _auto_log(
                    f"Found {len(trends)} trends from {', '.join(sources)}. "
                    f"Processing top {len(top)}."
                )
                for trend in top:
                    _auto_state.status = "generating"
                    _auto_log(f"Generating story for: {trend.title}")
                    try:
                        # Quick story generation
                        wiki_summary, _ = await _wikipedia_summary(trend.title)
                        user_msg = _build_story_user_message(
                            trend.title,
                            trend.description,
                            wiki_summary,
                            "",
                        )
                        raw = await _call_llm_planner(user_msg, STORY_GENERATION_SYSTEM_PROMPT)
                        parsed = _parse_llm_json(raw)
                        concept = parsed.get("concept", "")
                        title = parsed.get("title", trend.title)
                        director_notes = parsed.get("director_notes", "")
                        premise = parsed.get("premise", "")
                        mood = parsed.get("mood", "")
                        location_hint = parsed.get("location_hint", "")

                        if concept:
                            _auto_state.status = "running"
                            _auto_log(f"Starting video pipeline for: {title}")
                            try:
                                settings = _get_settings()
                                params: dict[str, Any] = {
                                    "concept": concept,
                                    "director_notes": director_notes,
                                    "premise": premise,
                                    "mood": mood,
                                    "location_hint": location_hint,
                                    "resolution": "720p",
                                    "aspect_ratio": "16:9",
                                    "video_length": "20_sec",
                                    "backend": "ltx23",
                                    "scene_mode": "ai_assisted",
                                    "character_mentions": [],
                                }
                                mgr = JobManager()
                                auto_job_id: str | None = None
                                async with get_db_session() as session:
                                    job = await mgr.create_job(
                                        session,
                                        JobCreate(
                                            job_type="single_scene",
                                            stage=JobStage.SCENE_PLANNING,
                                            parameters=params,
                                            tags=["auto_mode", f"trend:{trend.title[:40]}"],
                                        ),
                                    )
                                    if job:
                                        auto_job_id = job.job_id
                                if auto_job_id:
                                    from video_forge.api.routes import pipeline as _pipe
                                    task = asyncio.create_task(_pipe._run_pipeline(auto_job_id))
                                    _pipe._running_jobs[auto_job_id] = task
                                    _auto_state.current_job_ids.append(auto_job_id)
                                    _auto_log(f"Pipeline started — job {auto_job_id[:8]}")
                            except Exception as pipe_exc:
                                _auto_log(f"Pipeline start failed: {pipe_exc}")
                        else:
                            _auto_log("Story generation returned empty concept — skipping video")
                    except Exception as gen_exc:
                        _auto_log(f"Story generation failed for '{trend.title}': {gen_exc}")

            _auto_state.runs_completed += 1
            _auto_state.last_run_at = datetime.now().isoformat()
        except Exception as scan_exc:
            _auto_log(f"Scan error: {scan_exc}")

        # Wait for next run
        interval_secs = _auto_state.interval_minutes * 60
        _auto_state.status = "idle"
        from datetime import timedelta
        _auto_state.next_run_at = (
            datetime.now() + timedelta(seconds=interval_secs)
        ).isoformat()
        _auto_log(f"Next run in {_auto_state.interval_minutes} minute(s).")
        await asyncio.sleep(interval_secs)

    _auto_state.status = "idle"
    _auto_log("Auto-mode stopped")


# ─── Routes ────────────────────────────────────────────────────────────────────


@router.get("/sources")
async def list_sources():
    return {"sources": list_scraper_sources()}


@router.post("/scan", response_model=ResearchResult)
async def scan_trends():
    trends, active_sources = await gather_all_trends(max_per_source=25)
    raw_records = _trends_to_raw_records(trends)
    clusters = _trends_to_clusters(trends)
    logger.info("Trend scan: %d items from %s", len(trends), ", ".join(active_sources))
    return ResearchResult(
        raw_trends=raw_records,
        clusters=clusters,
        top_clusters=clusters[:10],
        total_sources_queried=len(active_sources),
        total_raw_trends=len(raw_records),
        total_clusters=len(clusters),
    )


@router.post("/story-concept", response_model=StoryConceptResponse)
async def generate_story_concept(
    request: StoryConceptRequest | None = None,
) -> StoryConceptResponse:
    req = request or StoryConceptRequest()
    trends, active_sources = await gather_all_trends(max_per_source=req.max_trends)
    if not trends:
        return StoryConceptResponse(
            error="No trending topics could be fetched. Check internet connection."
        )
    inspired_by = [t.title for t in trends[:10]]
    try:
        raw = await _call_llm_planner(
            _build_trend_user_message(trends),
            TREND_CONCEPT_SYSTEM_PROMPT,
        )
        if not raw or not raw.strip():
            return StoryConceptResponse(
                inspired_by=inspired_by,
                sources_used=active_sources,
                error="LLM returned an empty response. Is Ollama running and the model loaded?",
            )
        parsed = _parse_llm_json(raw)
        return StoryConceptResponse(
            concept=parsed.get("concept", ""),
            premise=parsed.get("premise", ""),
            mood=parsed.get("mood", ""),
            location_hint=parsed.get("location_hint", ""),
            director_notes=parsed.get("director_notes", ""),
            inspired_by=inspired_by,
            sources_used=active_sources,
        )
    except Exception as exc:
        logger.error("story-concept LLM failed: %s", exc)
        return StoryConceptResponse(
            inspired_by=inspired_by,
            sources_used=active_sources,
            error=f"Story generation failed: {exc}",
        )


@router.post("/research-topic", response_model=TrendResearchResponse)
async def research_topic(request: TrendResearchRequest) -> TrendResearchResponse:
    """Deep-research a specific trend topic using DuckDuckGo + Wikipedia."""
    topic = request.topic.strip()
    if not topic:
        return TrendResearchResponse(topic=topic, error="Topic is required")

    # Run DDG search and Wikipedia lookup concurrently
    ddg_pairs, (wiki_text, wiki_url) = await asyncio.gather(
        _ddg_search(f"{topic} latest news today 2026", request.max_results),
        _wikipedia_summary(topic),
        return_exceptions=False,
    )

    sources: list[str] = []
    context_parts: list[str] = []

    if wiki_text:
        context_parts.append(f"Wikipedia: {wiki_text[:600]}")
        if wiki_url:
            sources.append(wiki_url)

    for title, snippet in (ddg_pairs or []):
        if title or snippet:
            context_parts.append(f"• {title}: {snippet}")

    context = "\n".join(context_parts)
    summary = wiki_text[:300] if wiki_text else (context_parts[0][:300] if context_parts else "")

    return TrendResearchResponse(
        topic=topic,
        context=context[:3000],
        summary=summary,
        sources=sources,
    )


@router.post("/generate-story", response_model=GeneratedStory)
async def generate_story(request: StoryGenerationRequest) -> GeneratedStory:
    """Use the local LLM to generate a full video story from a trend topic + context."""
    if not request.topic.strip():
        return GeneratedStory(error="Topic is required")

    user_msg = _build_story_user_message(
        request.topic,
        request.context,
        request.summary,
        request.mood,
    )
    try:
        raw = await _call_llm_planner(user_msg, STORY_GENERATION_SYSTEM_PROMPT)
        parsed = _parse_llm_json(raw)
        return GeneratedStory(
            title=parsed.get("title", ""),
            premise=parsed.get("premise", ""),
            concept=parsed.get("concept", ""),
            director_notes=parsed.get("director_notes", ""),
            mood=parsed.get("mood", ""),
            location_hint=parsed.get("location_hint", ""),
            themes=parsed.get("themes", []),
            character_description=parsed.get("character_description", ""),
        )
    except json.JSONDecodeError:
        # LLM returned non-JSON — wrap raw text as concept
        return GeneratedStory(
            concept=raw[:2000],
            error="LLM returned non-JSON; raw text used as concept",
        )
    except Exception as exc:
        logger.error("generate-story LLM failed: %s", exc)
        return GeneratedStory(error=str(exc))


@router.post("/trend-to-video", response_model=TrendToVideoResponse)
async def trend_to_video(request: TrendToVideoRequest) -> TrendToVideoResponse:
    """Research a trend, generate a story, and start the video pipeline."""
    from video_forge.core.enums import JobStage
    from video_forge.core.schemas.job import JobCreate
    from video_forge.database import get_db_session
    from video_forge.jobs.manager import JobManager

    concept = request.concept
    story_title = request.topic
    director_notes = request.director_notes
    premise = request.premise
    mood = request.mood
    location_hint = request.location_hint

    # If no pre-built concept, generate one via LLM
    if not concept:
        context = request.context
        if not context:
            research = await research_topic(TrendResearchRequest(topic=request.topic))
            context = research.context

        story = await generate_story(StoryGenerationRequest(
            topic=request.topic,
            context=context,
            mood=request.mood,
        ))
        if story.error and not story.concept:
            return TrendToVideoResponse(error=f"Story generation failed: {story.error}")
        concept = story.concept
        story_title = story.title or request.topic
        director_notes = story.director_notes
        premise = story.premise
        mood = story.mood
        location_hint = story.location_hint

    if not concept:
        return TrendToVideoResponse(error="Could not generate a scene concept for this trend")

    params: dict[str, Any] = {
        "concept": concept,
        "director_notes": director_notes,
        "premise": premise,
        "mood": mood,
        "location_hint": location_hint,
        "resolution": request.resolution,
        "aspect_ratio": request.aspect_ratio,
        "video_length": request.video_length,
        "backend": "ltx23",
        "scene_mode": "ai_assisted",
        "character_mentions": [],
    }

    try:
        mgr = JobManager()
        job_id: str | None = None
        # Use get_db_session() as a proper async context manager so the
        # transaction is fully committed before the background task runs.
        async with get_db_session() as session:
            job = await mgr.create_job(
                session,
                JobCreate(
                    job_type="single_scene",
                    stage=JobStage.SCENE_PLANNING,
                    parameters=params,
                    tags=["trend_video", f"trend:{request.topic[:40]}"],
                ),
            )
            if job is None:
                return TrendToVideoResponse(error="Failed to create pipeline job")
            job_id = job.job_id
        # Session is fully committed here — now safe to start the background task.
        from video_forge.api.routes import pipeline as _pipe
        task = asyncio.create_task(_pipe._run_pipeline(job_id))
        _pipe._running_jobs[job_id] = task
        return TrendToVideoResponse(
            job_id=job_id,
            concept=concept,
            story_title=story_title,
            message=f"Video pipeline started — job {job_id[:8]}",
        )
    except Exception as exc:
        logger.error("trend-to-video pipeline start failed: %s", exc)
        return TrendToVideoResponse(error=str(exc))


@router.get("/auto-mode")
async def get_auto_mode() -> AutoModeState:
    return _auto_state


@router.post("/auto-mode")
async def set_auto_mode(config: AutoModeConfig) -> AutoModeState:
    global _auto_task, _auto_state

    _auto_state.interval_minutes = max(1, config.interval_minutes)
    _auto_state.max_videos_per_run = max(1, config.max_videos_per_run)

    if config.enabled and not _auto_state.enabled:
        _auto_state.enabled = True
        _auto_state.status = "idle"
        if _auto_task is None or _auto_task.done():
            _auto_task = asyncio.create_task(_auto_mode_loop())
        _auto_log(
            f"Auto-mode enabled (interval={_auto_state.interval_minutes}m, "
            f"max_per_run={_auto_state.max_videos_per_run})"
        )
    elif not config.enabled and _auto_state.enabled:
        _auto_state.enabled = False
        if _auto_task and not _auto_task.done():
            _auto_task.cancel()
            _auto_task = None
        _auto_state.status = "idle"
        _auto_log("Auto-mode disabled by user")

    return _auto_state


@router.get("/auto-mode/logs")
async def get_auto_mode_logs() -> dict:
    return {"logs": _auto_state.logs[-100:]}
