from __future__ import annotations

import logging

from fastapi import APIRouter, HTTPException

from video_forge.config import get_settings
from video_forge.core.schemas.generation import (
    ImageRequest,
    ImageResult,
    VideoRequest,
    VideoResult,
)
from video_forge.generation.image.wangp_image import WanGPImageGenerator
from video_forge.generation.video.ltx_video import LTXVideoGenerator
from video_forge.services.wangp_service import get_wangp_service

logger = logging.getLogger(__name__)
router = APIRouter()


@router.post("/image", response_model=ImageResult)
async def generate_image(request: ImageRequest):
    generator = WanGPImageGenerator()
    result = await generator.generate(request)
    if result.error:
        raise HTTPException(status_code=502, detail=result.error)
    return result


@router.post("/video", response_model=VideoResult)
async def generate_video(request: VideoRequest):
    settings = get_settings()
    requested_backend = request.backend or str(request.metadata.get("backend", "")).strip()
    backend = (requested_backend or settings.video.scene_backend or "ltx23").lower()

    # VideoForge currently executes Wan2GP-driven LTX video generation through the
    # LTX generator wrapper. Keep the requested backend explicit in metadata instead
    # of silently force-rewriting it, so the rest of the pipeline can reason about
    # Wan2GP-first execution honestly.
    request.backend = backend
    request.metadata["backend"] = backend
    generator = LTXVideoGenerator()

    result = await generator.generate(request)
    result.backend_info = {
        **result.backend_info,
        "backend": backend,
    }
    if result.error:
        raise HTTPException(status_code=502, detail=result.error)
    return result


@router.get("/wangp/health")
async def wangp_health():
    status = get_wangp_service().get_status()
    return {"healthy": bool(status["available"]), **status}


@router.get("/wangp/status")
async def wangp_status():
    return get_wangp_service().get_status()


@router.post("/wangp/release")
async def release_wangp_memory():
    try:
        return get_wangp_service().release_loaded_model()
    except Exception as exc:
        logger.error("Failed to release Wan2GP model: %s", exc)
        raise HTTPException(status_code=502, detail=f"Wan2GP unavailable: {exc}")
