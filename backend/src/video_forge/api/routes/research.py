from __future__ import annotations

import logging

from fastapi import APIRouter
from pydantic import BaseModel, Field

from video_forge.research.engine import get_research_engine

logger = logging.getLogger(__name__)
router = APIRouter()


class ResearchTopicRequest(BaseModel):
    query: str = Field(..., min_length=1, description="Topic to research")


@router.post("/topic")
async def research_topic(body: ResearchTopicRequest):
    logger.info("Research requested for topic: %s", body.query)
    engine = get_research_engine()
    return await engine.research_topic(body.query)
