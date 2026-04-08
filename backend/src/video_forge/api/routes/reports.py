from __future__ import annotations

import logging

from fastapi import APIRouter

from video_forge.core.schemas.report import ReportRequest
from video_forge.reports.generator import ReportGenerator

logger = logging.getLogger(__name__)
router = APIRouter()
_generator = ReportGenerator()


@router.post("/generate")
async def generate_report(request: ReportRequest):
    return await _generator.generate(request)


@router.get("/morning")
async def morning_report(date: str | None = None):
    from video_forge.core.enums import ReportType
    request = ReportRequest(report_type=ReportType.MORNING, date=date)
    return await _generator.generate(request)
