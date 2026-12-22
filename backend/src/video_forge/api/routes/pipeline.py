from __future__ import annotations

import asyncio
import json
import logging
import platform
import subprocess
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from video_forge.api.deps import get_session
from video_forge.config import get_settings
from video_forge.core.enums import JobStage, JobStatus
from video_forge.core.schemas.job import JobCreate, JobDetail, JobUpdate
from video_forge.jobs.artifact_index import lookup_artifact_path
from video_forge.jobs.event_bus import get_event_bus
from video_forge.jobs.manager import JobManager
from video_forge.scene_specs import scene_length_label

logger = logging.getLogger(__name__)
router = APIRouter()

_running_jobs: dict[str, asyncio.Task] = {}


def _find_manifest_for_job(output_root: Path, job_id: str) -> Path | None:
    """Locate ``manifest.json`` for a job (flat pipeline folders under ``output_root``)."""
    legacy = output_root / "projects" / job_id / "manifest.json"
    if legacy.is_file():
        try:
            data = json.loads(legacy.read_text(encoding="utf-8"))
            if data.get("job_id") == job_id:
                return legacy
        except Exception:
            pass

    candidates: list[tuple[float, Path]] = []
    skip_names = {"projects", "reports", "subtitles", "final"}
    if output_root.is_dir():
        for sub in output_root.iterdir():
            if not sub.is_dir():
                continue
            if sub.name.lower() in skip_names:
                continue
            mf = sub / "manifest.json"
            if not mf.is_file():
                continue
            try:
                data = json.loads(mf.read_text(encoding="utf-8"))
                if data.get("job_id") == job_id:
                    candidates.append((mf.stat().st_mtime, mf))
            except Exception:
                continue
    if not candidates:
        return None
    candidates.sort(key=lambda x: x[0], reverse=True)
    return candidates[0][1]


def _normalize_manifest_path(path_value: str, manifest_dir: Path) -> Path:
    p = Path(path_value)
    if p.is_absolute():
        return p
    return (manifest_dir / p).resolve()


def _resolve_final_video_path(manifest: dict[str, Any], manifest_dir: Path) -> Path | None:
    """Prefer muxed ``final_output``, then any ``videos`` entry, then ``final-output/*.mp4|*.mkv``."""
    fo = manifest.get("final_output")
    if isinstance(fo, str) and fo.strip():
        p = _normalize_manifest_path(fo, manifest_dir)
        if p.is_file():
            return p
        by_name = manifest_dir / Path(fo).name
        if by_name.is_file():
            return by_name

    videos = manifest.get("videos")
    if isinstance(videos, dict):
        for v in videos.values():
            if not isinstance(v, str) or not v.strip():
                continue
            p = _normalize_manifest_path(v, manifest_dir)
            if p.is_file():
                return p
            by_name = manifest_dir / Path(v).name
            if by_name.is_file():
                return by_name

    final_sub = manifest_dir / "final-output"
    if final_sub.is_dir():
        for pattern in ("*.mp4", "*.mkv", "*.webm"):
            matches = sorted(final_sub.glob(pattern))
            if matches:
                return matches[0]
    return None


def _video_media_type(path: Path) -> str:
    suffix = path.suffix.lower()
    mime_map = {
        ".mp4": "video/mp4",
        ".webm": "video/webm",
        ".mkv": "video/x-matroska",
        ".mov": "video/quicktime",
    }
    return mime_map.get(suffix, "application/octet-stream")


def _localhost_only(request: Request) -> None:
    host = (request.client.host if request.client else "") or ""
    if host in ("127.0.0.1", "::1", "localhost"):
        return
    if host.startswith("::ffff:") and host.removeprefix("::ffff:") == "127.0.0.1":
        return
    raise HTTPException(status_code=403, detail="This action is only allowed from localhost.")


def _existing_runtime_path(path_value: Any) -> Path | None:
    raw = str(path_value or "").strip()
    if not raw:
        return None
    candidate = Path(raw)
    if candidate.is_file():
        return candidate
    return None


def _iter_stage_runtime_artifacts(outputs: dict[str, Any]) -> list[tuple[str, Path]]:
    candidates: list[tuple[str, Path]] = []

    artifacts = outputs.get("artifacts")
    if isinstance(artifacts, list):
        for artifact in artifacts:
            if not isinstance(artifact, dict):
                continue
            path = _existing_runtime_path(artifact.get("path"))
            if path is None:
                continue
            names = {
                str(artifact.get("name", "") or "").strip(),
                path.name,
            }
            for name in names:
                if name:
                    candidates.append((name, path))

    for field_name in (
        "image_outputs",
        "location_pack",
        "composite_outputs",
        "video_outputs",
        "last_frame_paths",
        "audio_outputs",
    ):
        field_value = outputs.get(field_name)
        if not isinstance(field_value, dict):
            continue
        for path_value in field_value.values():
            path = _existing_runtime_path(path_value)
            if path is not None:
                candidates.append((path.name, path))

    char_map = outputs.get("character_reference_map")
    if isinstance(char_map, dict):
        for values in char_map.values():
            if not isinstance(values, list):
                continue
            for path_value in values:
                path = _existing_runtime_path(path_value)
                if path is not None:
                    candidates.append((path.name, path))

    for field_name in (
        "validation_source_image",
        "subtitle_path",
        "path",
        "final_output",
        "manifest_path",
        "run_report_path",
    ):
        path = _existing_runtime_path(outputs.get(field_name))
        if path is not None:
            candidates.append((path.name, path))

    return candidates


def _lookup_runtime_artifact_path(job: JobDetail, filename: str) -> Path | None:
    wanted_name = Path(filename).name
    for stage in reversed(list(getattr(job, "stages", []) or [])):
        outputs = getattr(stage, "outputs", None) or {}
        if not isinstance(outputs, dict):
            continue
        for candidate_name, candidate_path in _iter_stage_runtime_artifacts(outputs):
            if candidate_name == wanted_name and candidate_path.is_file():
                return candidate_path
    return None


class PipelineRequest(BaseModel):
    idea: str | None = None
    trend_mode: bool = False
    num_concepts: int = Field(default=3, ge=1, le=10)


class PipelineResponse(BaseModel):
    job_id: str
    status: str
    message: str


async def _run_pipeline(job_id: str) -> None:
    """Background coroutine that executes the full pipeline for a given job."""
    from video_forge.jobs.executor import JobExecutor
    from video_forge.jobs.handlers import register_all_handlers

    executor = JobExecutor()
    register_all_handlers(executor)

    try:
        result = await executor.execute_job(job_id)
        if result:
            logger.info("Pipeline job %s completed with status %s", job_id, result.status.value)
        else:
            logger.error("Pipeline job %s returned None", job_id)
    except Exception as exc:
        logger.error("Pipeline job %s crashed: %s", job_id, exc, exc_info=True)
    finally:
        _running_jobs.pop(job_id, None)


@router.post("/run", response_model=PipelineResponse)
async def run_pipeline(
    request: PipelineRequest,
    session: AsyncSession = Depends(get_session),
):
    """Create and immediately execute a full story-to-video pipeline job."""
    if not request.idea and not request.trend_mode:
        raise HTTPException(
            status_code=422,
            detail="Provide either 'idea' (your story concept) or set 'trend_mode' to true",
        )

    params: dict[str, Any] = {
        "num_concepts": request.num_concepts,
        "include_trends": request.trend_mode,
    }
    if request.idea:
        params["user_idea"] = request.idea

    first_stage = JobStage.TREND_COLLECTION if request.trend_mode else JobStage.IDEA_GENERATION

    mgr = JobManager()
    job = await mgr.create_job(
        session,
        JobCreate(
            job_type="full_pipeline",
            stage=first_stage,
            parameters=params,
            tags=["api-pipeline", "trend" if request.trend_mode else "user-idea"],
        ),
    )
    if job is None:
        raise HTTPException(status_code=500, detail="Failed to create pipeline job")

    task = asyncio.create_task(_run_pipeline(job.job_id))
    _running_jobs[job.job_id] = task

    mode = "trend-driven" if request.trend_mode else "user-idea"
    return PipelineResponse(
        job_id=job.job_id,
        status="running",
        message=f"Full pipeline started in {mode} mode. Poll GET /api/jobs/{job.job_id} for status.",
    )


@router.get("/status/{job_id}", response_model=JobDetail | None)
async def pipeline_status(
    job_id: str,
    session: AsyncSession = Depends(get_session),
):
    """Get pipeline job status with all stage results."""
    mgr = JobManager()
    job = await mgr.get_job(session, job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Pipeline job not found")
    return job


class SceneRequest(BaseModel):
    concept: str
    resolution: str = "720p"
    aspect_ratio: str = "16:9"
    video_length: str = "20_sec"
    backend: str = "ltx23"
    scene_mode: str = "ai_assisted"
    style: str = "realistic"
    character_mentions: list[str] = Field(default_factory=list)
    director_notes: str = ""
    premise: str = ""
    rough_dialogue: str = ""
    mood: str = ""
    location_hint: str = ""
    character_ids: list[str] = Field(default_factory=list)
    character_names: list[str] = Field(default_factory=list)
    validation_mode: str = "balanced"
    scene_builder: dict[str, Any] = Field(default_factory=dict)


@router.post("/scene", response_model=PipelineResponse)
async def run_scene_pipeline(
    request: SceneRequest,
    session: AsyncSession = Depends(get_session),
):
    """Create and execute a single-scene video generation pipeline."""
    if not request.concept.strip():
        raise HTTPException(
            status_code=422,
            detail="Provide a scene concept (e.g. 'Two students argue in a school hallway')",
        )

    from video_forge.services.wangp_service import get_wangp_service

    wangp = get_wangp_service()
    status = wangp.get_status()
    if not status.get("available"):
        raise HTTPException(
            status_code=409,
            detail="Wan2GP is not configured yet. Set the Wan2GP folder in Setup before generating a scene.",
        )

    try:
        wangp.ensure_model_ready(get_settings().wangp.image_model_type, usage_label="image")
        wangp.ensure_model_ready(get_settings().wangp.video_model_type, usage_label="video")
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc

    params: dict[str, Any] = {
        "concept": request.concept,
        "resolution": request.resolution,
        "aspect_ratio": request.aspect_ratio,
        "video_length": request.video_length,
        "backend": request.backend,
        "scene_mode": request.scene_mode,
        "character_mentions": request.character_mentions,
        "director_notes": request.director_notes,
        "premise": request.premise,
        "rough_dialogue": request.rough_dialogue,
        "mood": request.mood,
        "location_hint": request.location_hint,
        "character_ids": request.character_ids,
        "character_names": request.character_names,
        "validation_mode": request.validation_mode,
        "scene_builder": request.scene_builder,
    }

    mgr = JobManager()
    job = await mgr.create_job(
        session,
        JobCreate(
            job_type="single_scene",
            stage=JobStage.SCENE_PLANNING,
            parameters=params,
            tags=[
                "scene",
                f"backend:{request.backend}",
                f"resolution:{request.resolution}",
                f"aspect:{request.aspect_ratio}",
                f"length:{request.video_length}",
            ],
        ),
    )
    if job is None:
        raise HTTPException(status_code=500, detail="Failed to create scene job")

    task = asyncio.create_task(_run_pipeline(job.job_id))
    _running_jobs[job.job_id] = task

    return PipelineResponse(
        job_id=job.job_id,
        status="running",
        message=f"Scene pipeline started ({request.backend}, {request.resolution}, {scene_length_label(request.video_length)}). "
                f"Poll GET /api/pipeline/status/{job.job_id} for status.",
    )


@router.get("/artifact/{job_id}/{filename:path}")
async def get_pipeline_artifact(
    job_id: str,
    filename: str,
    session: AsyncSession = Depends(get_session),
):
    """Serve a pipeline artifact using the persisted deterministic index."""
    settings = get_settings()
    candidate = lookup_artifact_path(settings.storage.output_dir, job_id, filename)
    if candidate is None:
        mgr = JobManager()
        job = await mgr.get_job(session, job_id)
        if job is not None:
            candidate = _lookup_runtime_artifact_path(job, filename)
    if candidate is None:
        raise HTTPException(status_code=404, detail=f"Artifact '{filename}' not found for job '{job_id}'")
    return _file_response(candidate)


def _file_response(path: Path) -> FileResponse:
    suffix = path.suffix.lower()
    mime_map = {
        ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
        ".webp": "image/webp", ".gif": "image/gif",
        ".mp4": "video/mp4", ".webm": "video/webm", ".mkv": "video/x-matroska",
        ".mp3": "audio/mpeg", ".aac": "audio/aac", ".wav": "audio/wav",
        ".srt": "text/plain", ".json": "application/json",
    }
    return FileResponse(
        path=str(path),
        media_type=mime_map.get(suffix, "application/octet-stream"),
        filename=path.name,
    )


@router.get("/output/{job_id}")
async def get_pipeline_output(job_id: str):
    """Stream the final (or best available) video for a completed scene job.

    Uses ``manifest.json`` under the pipeline run folder (not ``projects/{job_id}``).
    """
    settings = get_settings()
    output_root = Path(settings.storage.output_dir)
    manifest_path = _find_manifest_for_job(output_root, job_id)
    if manifest_path is None:
        raise HTTPException(
            status_code=404,
            detail=f"No output manifest found for job '{job_id}'. "
                   "The job may still be running or may not have produced outputs yet.",
        )

    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Failed to read manifest: {exc}") from exc

    manifest_dir = manifest_path.parent
    output_path = _resolve_final_video_path(manifest, manifest_dir)
    if output_path is None or not output_path.is_file():
        raise HTTPException(
            status_code=404,
            detail="No video file found for this job (no muxed final and no clip files on disk).",
        )

    return FileResponse(
        path=str(output_path),
        media_type=_video_media_type(output_path),
        filename=output_path.name,
        headers={"Accept-Ranges": "bytes"},
    )


@router.get("/output-info/{job_id}")
async def get_pipeline_output_info(job_id: str):
    """Paths for the pipeline run folder and final video (for UI + Explorer)."""
    settings = get_settings()
    output_root = Path(settings.storage.output_dir)
    manifest_path = _find_manifest_for_job(output_root, job_id)
    if manifest_path is None:
        raise HTTPException(
            status_code=404,
            detail=f"No output manifest found for job '{job_id}'.",
        )
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Failed to read manifest: {exc}") from exc

    manifest_dir = manifest_path.parent
    video_path = _resolve_final_video_path(manifest, manifest_dir)
    final_folder = manifest_dir / "final-output"
    if not final_folder.is_dir():
        final_folder = manifest_dir
    stream_suffix = f"/api/pipeline/output/{job_id}"
    return {
        "job_id": job_id,
        "manifest_path": str(manifest_path),
        "pipeline_root": str(manifest_dir),
        "final_folder": str(final_folder if final_folder.is_dir() else manifest_dir),
        "final_video_path": str(video_path) if video_path and video_path.is_file() else None,
        "has_final_video": bool(video_path and video_path.is_file()),
        "stream_url": stream_suffix if (video_path and video_path.is_file()) else None,
    }


@router.post("/reveal-output/{job_id}")
async def reveal_pipeline_output_folder(job_id: str, request: Request):
    """Open the pipeline output folder in the system file manager (localhost only)."""
    _localhost_only(request)
    settings = get_settings()
    output_root = Path(settings.storage.output_dir)
    manifest_path = _find_manifest_for_job(output_root, job_id)
    if manifest_path is None:
        raise HTTPException(status_code=404, detail=f"No output manifest found for job '{job_id}'.")
    manifest_dir = manifest_path.parent
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Failed to read manifest: {exc}") from exc

    video_path = _resolve_final_video_path(manifest, manifest_dir)
    reveal: Path
    if video_path and video_path.is_file():
        reveal = video_path
    else:
        ff = manifest_dir / "final-output"
        reveal = ff if ff.is_dir() else manifest_dir

    if not reveal.exists():
        raise HTTPException(status_code=404, detail="Output path does not exist on disk.")

    system = platform.system()
    try:
        if system == "Windows":
            if reveal.is_file():
                subprocess.Popen(["explorer", "/select,", str(reveal)], close_fds=True)
            else:
                subprocess.Popen(["explorer", str(reveal)], close_fds=True)
        elif system == "Darwin":
            if reveal.is_file():
                subprocess.Popen(["open", "-R", str(reveal)], close_fds=True)
            else:
                subprocess.Popen(["open", str(reveal)], close_fds=True)
        else:
            subprocess.Popen(["xdg-open", str(reveal if reveal.is_dir() else reveal.parent)], close_fds=True)
    except Exception as exc:
        logger.warning("reveal-output failed: %s", exc)
        raise HTTPException(status_code=500, detail=str(exc)) from exc

    return {"ok": True, "opened": str(reveal)}


@router.get("/running")
async def list_running():
    """List currently running pipeline jobs."""
    return {
        "running_jobs": list(_running_jobs.keys()),
        "count": len(_running_jobs),
    }


@router.post("/cancel/{job_id}")
async def cancel_pipeline_job(
    job_id: str,
    session: AsyncSession = Depends(get_session),
):
    """Cancel a running pipeline job — kills the asyncio task and marks DB status as CANCELLED."""
    task = _running_jobs.get(job_id)
    if task and not task.done():
        task.cancel()
        _running_jobs.pop(job_id, None)
        logger.info("Cancelled asyncio task for job %s", job_id)

    mgr = JobManager()
    result = await mgr.update_job(session, job_id, JobUpdate(status=JobStatus.CANCELLED))
    if result is None:
        raise HTTPException(status_code=404, detail="Job not found")
    return {"cancelled": True, "job_id": job_id}


@router.get("/projects")
async def list_projects(session: AsyncSession = Depends(get_session)):
    """Return a summary list of all pipeline output projects by scanning the output folder."""
    settings = get_settings()
    output_root = Path(settings.storage.output_dir)
    projects: list[dict[str, Any]] = []

    if not output_root.is_dir():
        return {"projects": projects}

    skip_names = {"projects", "reports", "subtitles", "final", "videos", "images", "audio"}
    mgr = JobManager()

    for sub in sorted(output_root.iterdir(), key=lambda p: p.stat().st_mtime, reverse=True):
        if not sub.is_dir() or sub.name.lower() in skip_names:
            continue
        mf = sub / "manifest.json"
        if not mf.is_file():
            continue
        try:
            manifest = json.loads(mf.read_text(encoding="utf-8"))
        except Exception:
            continue

        job_id = manifest.get("job_id", "")
        scene_slug = manifest.get("scene_slug") or manifest.get("slug") or sub.name
        created_at = manifest.get("created_at") or manifest.get("started_at") or ""
        clips_count = len(manifest.get("clips", [])) or len(manifest.get("videos", {}))

        video_path = _resolve_final_video_path(manifest, sub)
        has_final_video = bool(video_path and video_path.is_file())

        # Resolve thumbnail: first still from stills/ directory
        thumbnail_url: str | None = None
        stills_dir = sub / "stills"
        if stills_dir.is_dir():
            for img in sorted(stills_dir.glob("*.png")):
                thumbnail_url = f"/api/pipeline/artifact/{job_id}/{img.name}" if job_id else None
                break
        if thumbnail_url is None:
            # Try composites
            comp_dir = sub / "composites"
            if comp_dir.is_dir():
                for img in sorted(comp_dir.glob("*.png")):
                    thumbnail_url = f"/api/pipeline/artifact/{job_id}/{img.name}" if job_id else None
                    break

        # Determine status from DB or manifest
        status = manifest.get("status", "completed")
        if job_id:
            try:
                db_job = await mgr.get_job(session, job_id)
                if db_job:
                    status = db_job.status.value
            except Exception:
                pass

        total_seconds = 0
        if isinstance(manifest.get("clips"), list):
            total_seconds = sum(c.get("duration_seconds", 20) for c in manifest["clips"])
        elif clips_count:
            total_seconds = clips_count * 20

        projects.append({
            "job_id": job_id,
            "scene_slug": scene_slug,
            "created_at": created_at,
            "folder_name": sub.name,
            "status": status,
            "clips_count": clips_count,
            "total_seconds": total_seconds,
            "has_final_video": has_final_video,
            "final_video_url": f"/api/pipeline/output/{job_id}" if (has_final_video and job_id) else None,
            "thumbnail_url": thumbnail_url,
            "output_dir": str(sub),
        })

    return {"projects": projects}


@router.get("/projects/{job_id}")
async def get_project_detail(job_id: str):
    """Return the full project detail for one pipeline run — scene bible, clip plan, stills, clips, final video."""
    settings = get_settings()
    output_root = Path(settings.storage.output_dir)
    manifest_path = _find_manifest_for_job(output_root, job_id)
    if manifest_path is None:
        raise HTTPException(status_code=404, detail=f"No output manifest found for job '{job_id}'.")

    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Failed to read manifest: {exc}") from exc

    manifest_dir = manifest_path.parent

    def _read_json_flow(filename: str) -> Any:
        p = manifest_dir / "json-flow" / filename
        if p.is_file():
            try:
                return json.loads(p.read_text(encoding="utf-8"))
            except Exception:
                return None
        return None

    scene_bible = _read_json_flow("scene_bible.json")
    clip_plan = _read_json_flow("clip_plan.json")
    scene_input = _read_json_flow("scene_input.json")
    shot_plans = _read_json_flow("shot_plans.json")

    # Collect stills
    stills: list[str] = []
    stills_dir = manifest_dir / "stills"
    if stills_dir.is_dir():
        for img in sorted(stills_dir.iterdir()):
            if img.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp"):
                stills.append(f"/api/pipeline/artifact/{job_id}/{img.name}")

    composites_dir = manifest_dir / "composites"
    if composites_dir.is_dir():
        for img in sorted(composites_dir.iterdir()):
            if img.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp"):
                stills.append(f"/api/pipeline/artifact/{job_id}/{img.name}")

    # Collect per-clip videos
    clips: list[dict[str, Any]] = []
    short_scenes_dir = manifest_dir / "short-scenes"
    shots_dir = manifest_dir / "shots"
    for vid_dir in (short_scenes_dir, shots_dir):
        if not vid_dir.is_dir():
            continue
        for vid in sorted(vid_dir.iterdir()):
            if vid.suffix.lower() in (".mp4", ".mkv", ".webm"):
                clip_entry: dict[str, Any] = {
                    "clip_id": vid.stem,
                    "url": f"/api/pipeline/artifact/{job_id}/{vid.name}",
                    "filename": vid.name,
                }
                # Enrich from clip_plan if available
                if isinstance(clip_plan, list):
                    for cp in clip_plan:
                        if isinstance(cp, dict) and cp.get("clip_id") in vid.stem:
                            clip_entry["prompt"] = cp.get("prompt", "")
                            clip_entry["duration"] = cp.get("duration_seconds", 20)
                            break
                elif isinstance(clip_plan, dict):
                    for cp in clip_plan.get("clips", []):
                        if isinstance(cp, dict) and cp.get("clip_id") in vid.stem:
                            clip_entry["prompt"] = cp.get("prompt", "")
                            clip_entry["duration"] = cp.get("duration_seconds", 20)
                            break
                clips.append(clip_entry)

    # Final video
    video_path = _resolve_final_video_path(manifest, manifest_dir)
    has_final_video = bool(video_path and video_path.is_file())

    # Audio
    audio_outputs: list[str] = []
    audio_dir = manifest_dir / "audio"
    if audio_dir.is_dir():
        for af in sorted(audio_dir.iterdir()):
            if af.suffix.lower() in (".mp3", ".wav", ".aac", ".ogg"):
                audio_outputs.append(f"/api/pipeline/artifact/{job_id}/{af.name}")

    scene_slug = manifest.get("scene_slug") or manifest.get("slug") or manifest_dir.name

    return {
        "job_id": job_id,
        "scene_slug": scene_slug,
        "folder_name": manifest_dir.name,
        "output_dir": str(manifest_dir),
        "scene_bible": scene_bible,
        "clip_plan": clip_plan,
        "scene_input": scene_input,
        "shot_plans": shot_plans,
        "stills": stills,
        "clips": clips,
        "audio_outputs": audio_outputs,
        "final_video_url": f"/api/pipeline/output/{job_id}" if has_final_video else None,
        "has_audio": bool(audio_outputs),
        "has_final_video": has_final_video,
        "manifest": manifest,
    }


@router.get("/hardware")
async def get_hardware_info():
    """Detect GPU, VRAM, and system RAM for Wan2GP generation and return hardware details
    along with the recommended LTX profile for the detected hardware."""
    from video_forge.services.hardware_detector import (
        detect_gpu,
        effective_available_vram_gb,
        get_all_profiles_with_safety,
        recommend_profile,
    )

    settings = get_settings()
    hw = await detect_gpu()
    vram_budget = effective_available_vram_gb(hw)
    if vram_budget <= 0:
        ltx = settings.video.ltx
        if ltx.gpu_stats_unavailable_vram_override_gb > 0:
            vram_budget = ltx.gpu_stats_unavailable_vram_override_gb
        elif ltx.gpu_stats_unavailable_policy == "safe_test_fallback":
            vram_budget = 12.0
        else:
            vram_budget = 0.0
    recommended = recommend_profile(vram_budget, hw.system_ram_gb)
    profiles = get_all_profiles_with_safety(vram_budget)

    active_profile = settings.video.ltx.get_active_profile()

    return {
        "gpu_name": hw.gpu_name,
        "vram_total_gb": hw.vram_total_gb,
        "vram_free_gb": hw.vram_free_gb,
        "system_ram_gb": hw.system_ram_gb,
        "cuda_version": hw.cuda_version,
        "driver_version": hw.driver_version,
        "recommended_profile": recommended,
        "active_profile": active_profile.name,
        "active_profile_label": active_profile.label,
        "profiles": profiles,
    }


@router.get("/profiles")
async def get_profiles():
    """Return all available LTX safe profiles with their specifications."""
    from video_forge.services.hardware_detector import (
        detect_gpu,
        effective_available_vram_gb,
        get_all_profiles_with_safety,
    )

    settings = get_settings()
    hw = await detect_gpu()
    vram_budget = effective_available_vram_gb(hw)
    if vram_budget <= 0:
        ltx = settings.video.ltx
        if ltx.gpu_stats_unavailable_vram_override_gb > 0:
            vram_budget = ltx.gpu_stats_unavailable_vram_override_gb
        elif ltx.gpu_stats_unavailable_policy == "safe_test_fallback":
            vram_budget = 12.0
        else:
            vram_budget = 0.0
    profiles = get_all_profiles_with_safety(vram_budget)
    active = settings.video.ltx.active_profile

    return {
        "active_profile": active,
        "detected_vram_gb": vram_budget,
        "profiles": profiles,
    }


class ArtifactReviewRequest(BaseModel):
    artifact_path: str
    action: str = Field(pattern=r"^(approve|reject)$")


@router.post("/projects/{job_id}/review")
async def review_artifact(job_id: str, body: ArtifactReviewRequest):
    """Mark a single artifact as approved or rejected in the run manifest."""
    settings = get_settings()
    output_root = Path(settings.storage.output_dir)
    manifest_path = _find_manifest_for_job(output_root, job_id)
    if manifest_path is None:
        raise HTTPException(status_code=404, detail=f"No output manifest for job '{job_id}'.")

    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Manifest read error: {exc}") from exc

    reviews: list[dict[str, Any]] = manifest.get("artifact_reviews", [])
    reviews = [r for r in reviews if r.get("path") != body.artifact_path]
    reviews.append({
        "path": body.artifact_path,
        "action": body.action,
        "reviewed_at": __import__("datetime").datetime.utcnow().isoformat(),
    })
    manifest["artifact_reviews"] = reviews

    try:
        manifest_path.write_text(json.dumps(manifest, indent=2, default=str), encoding="utf-8")
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Manifest write error: {exc}") from exc

    return {"ok": True, "artifact_path": body.artifact_path, "action": body.action}


class RegenerateStageRequest(BaseModel):
    stage: str = Field(pattern=r"^(still_generation|video_generation|muxing)$")


@router.post("/projects/{job_id}/regenerate-stage")
async def regenerate_stage(
    job_id: str,
    body: RegenerateStageRequest,
    session: AsyncSession = Depends(get_session),
):
    """Create a new job that resumes from a specific stage, inheriting the original job's parameters."""
    mgr = JobManager()
    source_job = await mgr.get_job(session, job_id)
    if source_job is None:
        raise HTTPException(status_code=404, detail=f"Source job '{job_id}' not found.")

    params = dict(source_job.parameters or {})
    params["resume_from_job"] = job_id
    params["resume_from_stage"] = body.stage

    new_job = await mgr.create_job(
        session,
        JobCreate(
            job_type=source_job.job_type,
            stage=JobStage(body.stage),
            parameters=params,
            tags=["regenerate", f"from:{job_id}", f"stage:{body.stage}"],
        ),
    )
    if new_job is None:
        raise HTTPException(status_code=500, detail="Failed to create regeneration job")

    task = asyncio.create_task(_run_pipeline(new_job.job_id))
    _running_jobs[new_job.job_id] = task

    return {
        "ok": True,
        "new_job_id": new_job.job_id,
        "stage": body.stage,
        "source_job_id": job_id,
    }


@router.websocket("/ws/{job_id}")
async def pipeline_ws(websocket: WebSocket, job_id: str):
    """WebSocket endpoint for real-time pipeline event streaming."""
    # Browsers let any website open a socket to this computer, and the check for web requests does not see sockets.
    origin = websocket.headers.get("origin")
    if origin and urlsplit(origin).hostname not in {"localhost", "127.0.0.1", "::1"}:
        await websocket.close(code=1008)
        return
    await websocket.accept()
    bus = get_event_bus()
    queue = await bus.subscribe(job_id)
    try:
        while True:
            try:
                event = await asyncio.wait_for(queue.get(), timeout=30.0)
                await websocket.send_text(event.to_json())
            except asyncio.TimeoutError:
                await websocket.send_text(json.dumps({"type": "ping", "job_id": job_id}))
    except WebSocketDisconnect:
        pass
    except Exception as exc:
        logger.debug("WebSocket closed for job %s: %s", job_id, exc)
    finally:
        await bus.unsubscribe(job_id, queue)
