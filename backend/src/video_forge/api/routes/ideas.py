from __future__ import annotations

import logging

from fastapi import APIRouter

from video_forge.core.schemas.story import StoryCommitteeRequest, StoryCommitteeResult
from video_forge.story.committee import StoryCommittee

logger = logging.getLogger(__name__)
router = APIRouter()


@router.post("/generate", response_model=StoryCommitteeResult)
async def generate_ideas(request: StoryCommitteeRequest):
    committee = StoryCommittee()
    return await committee.run(request)
