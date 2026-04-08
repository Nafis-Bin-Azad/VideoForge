from __future__ import annotations

import json
import logging
import uuid
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

logger = logging.getLogger(__name__)
from video_forge.api.deps import get_app_settings, get_session
from video_forge.config import Settings
from video_forge.core.enums import JobStage, ProjectOutputFormat
from video_forge.core.models.project import ProjectModel, SceneModel, ShotModel
from video_forge.core.schemas.job import JobCreate
from video_forge.core.schemas.project import ProjectBrief, ProjectCreate, ProjectSummary
from video_forge.core.schemas.story import ConceptCandidate
from video_forge.jobs.manager import JobManager
from video_forge.planning.project_planner import ProjectPlanner

router = APIRouter()


class ProjectPatch(BaseModel):
    title: str | None = None
    status: str | None = None
    description: str | None = None


def _dump_json(data: Any) -> str:
    return json.dumps(data, default=str)


async def persist_project_brief(session: AsyncSession, brief: ProjectBrief) -> ProjectModel:
    """Insert or replace project row and child scenes/shots from a planning brief."""
    pm = ProjectModel(
        id=brief.project_id,
        title=brief.title,
        concept_id=brief.concept_id or None,
        logline=brief.logline,
        synopsis=brief.synopsis,
        output_format=brief.output_format.value,
        performance_profile=brief.performance_profile.value,
        continuity_mode=brief.continuity_mode.value,
        style_brief_json=_dump_json(brief.style_brief.model_dump(mode="json")),
        characters_json=_dump_json([c.model_dump(mode="json") for c in brief.characters]),
        environments_json=_dump_json([e.model_dump(mode="json") for e in brief.environments]),
        audio_plan_json=_dump_json(brief.audio_plan.model_dump(mode="json")),
        metadata_json=_dump_json(brief.metadata),
        series_potential=brief.series_potential,
        episode_notes=brief.episode_notes,
        status="planned",
    )
    session.add(pm)
    await session.flush()

    for si, scene in enumerate(brief.scenes):
        sm = SceneModel(
            project_id=pm.id,
            sequence_index=si,
            title=scene.title,
            description=scene.description,
            location=scene.location,
            time_of_day=scene.time_of_day,
            mood=scene.mood,
            characters_present_json=_dump_json(scene.characters_present),
            dialogue_summary=scene.dialogue_summary,
            action_summary=scene.action_summary,
            transition_in=scene.transition_in,
            transition_out=scene.transition_out,
        )
        session.add(sm)
        await session.flush()

        for shot in scene.shots:
            shot_row = ShotModel(
                scene_id=sm.id,
                project_id=pm.id,
                sequence_index=shot.sequence_index,
                prompt=shot.prompt,
                negative_prompt=shot.negative_prompt,
                continuity_notes=shot.continuity_notes,
                character_state_json=_dump_json(shot.character_state),
                environment_state_json=_dump_json(shot.environment_state),
                camera_language=shot.camera_language,
                motion_guidance=shot.motion_guidance,
                duration_seconds=shot.duration_seconds,
                fps=shot.fps,
                aspect_ratio=shot.aspect_ratio,
                style_ref_ids_json=_dump_json(shot.style_ref_ids),
                character_ref_ids_json=_dump_json(shot.character_ref_ids),
                lora_ids_json=_dump_json(shot.lora_ids),
                lora_strengths_json=_dump_json(shot.lora_strengths),
                backend_preset=shot.backend_preset,
                retry_policy_json=_dump_json(shot.retry_policy),
                audio_line=shot.audio_line,
                subtitle_line=shot.subtitle_line,
                image_path=shot.expected_image_path or None,
                video_path=shot.expected_video_path or None,
                status="pending",
            )
            session.add(shot_row)

    return pm


async def summary_for_project(session: AsyncSession, pm: ProjectModel) -> ProjectSummary:
    n_scenes = await session.scalar(
        select(func.count()).select_from(SceneModel).where(SceneModel.project_id == pm.id)
    )
    n_shots = await session.scalar(
        select(func.count()).select_from(ShotModel).where(ShotModel.project_id == pm.id)
    )
    total_dur = await session.scalar(
        select(func.coalesce(func.sum(ShotModel.duration_seconds), 0.0)).where(
            ShotModel.project_id == pm.id
        )
    )
    try:
        out_fmt = ProjectOutputFormat(pm.output_format)
    except ValueError:
        out_fmt = ProjectOutputFormat.SHORT_20S

    return ProjectSummary(
        project_id=pm.id,
        title=pm.title,
        status=pm.status,
        output_format=out_fmt,
        total_scenes=int(n_scenes or 0),
        total_shots=int(n_shots or 0),
        total_duration=float(total_dur or 0.0),
        created_at=pm.created_at,
        updated_at=pm.updated_at,
    )


def _safe_json(raw: str | None, fallback: Any = None) -> Any:
    if not raw:
        return fallback if fallback is not None else {}
    try:
        return json.loads(raw)
    except (json.JSONDecodeError, TypeError) as exc:
        logger.warning("Malformed JSON in DB column: %s", exc)
        return fallback if fallback is not None else {}


def _project_to_dict(pm: ProjectModel) -> dict[str, Any]:
    return {
        "id": pm.id,
        "title": pm.title,
        "concept_id": pm.concept_id,
        "status": pm.status,
        "logline": pm.logline,
        "synopsis": pm.synopsis,
        "output_format": pm.output_format,
        "performance_profile": pm.performance_profile,
        "continuity_mode": pm.continuity_mode,
        "style_brief": _safe_json(pm.style_brief_json),
        "characters": _safe_json(pm.characters_json, []),
        "environments": _safe_json(pm.environments_json, []),
        "audio_plan": _safe_json(pm.audio_plan_json),
        "metadata": _safe_json(pm.metadata_json),
        "series_potential": pm.series_potential,
        "episode_notes": pm.episode_notes,
        "created_at": pm.created_at,
        "updated_at": pm.updated_at,
    }


def _scene_to_dict(sm: SceneModel) -> dict[str, Any]:
    return {
        "id": sm.id,
        "project_id": sm.project_id,
        "sequence_index": sm.sequence_index,
        "title": sm.title,
        "description": sm.description,
        "location": sm.location,
        "time_of_day": sm.time_of_day,
        "mood": sm.mood,
        "characters_present": _safe_json(sm.characters_present_json, []),
        "dialogue_summary": sm.dialogue_summary,
        "action_summary": sm.action_summary,
        "transition_in": sm.transition_in,
        "transition_out": sm.transition_out,
        "created_at": sm.created_at,
        "updated_at": sm.updated_at,
    }


def _shot_to_dict(sh: ShotModel) -> dict[str, Any]:
    return {
        "id": sh.id,
        "scene_id": sh.scene_id,
        "project_id": sh.project_id,
        "sequence_index": sh.sequence_index,
        "prompt": sh.prompt,
        "negative_prompt": sh.negative_prompt,
        "continuity_notes": sh.continuity_notes,
        "character_state": _safe_json(sh.character_state_json),
        "environment_state": _safe_json(sh.environment_state_json),
        "camera_language": sh.camera_language,
        "motion_guidance": sh.motion_guidance,
        "duration_seconds": sh.duration_seconds,
        "fps": sh.fps,
        "aspect_ratio": sh.aspect_ratio,
        "style_ref_ids": _safe_json(sh.style_ref_ids_json, []),
        "character_ref_ids": _safe_json(sh.character_ref_ids_json, []),
        "lora_ids": _safe_json(sh.lora_ids_json, []),
        "lora_strengths": _safe_json(sh.lora_strengths_json),
        "backend_preset": sh.backend_preset,
        "retry_policy": _safe_json(sh.retry_policy_json),
        "audio_line": sh.audio_line,
        "subtitle_line": sh.subtitle_line,
        "image_path": sh.image_path,
        "video_path": sh.video_path,
        "audio_path": sh.audio_path,
        "status": sh.status,
        "render_seed": sh.render_seed,
        "created_at": sh.created_at,
        "updated_at": sh.updated_at,
    }


@router.post("/", response_model=ProjectSummary)
async def create_project(
    create: ProjectCreate,
    session: AsyncSession = Depends(get_session),
):
    if create.auto_plan:
        concept = ConceptCandidate(
            concept_id=create.concept_id or "",
            title=create.title,
            logline=(create.user_idea or "")[:2000],
            story_outline=create.user_idea or "",
            main_characters=[],
        )
        planner = ProjectPlanner()
        brief = await planner.create_project(concept, create)
        await persist_project_brief(session, brief)
        result = await session.get(ProjectModel, brief.project_id)
        if result is None:
            raise HTTPException(status_code=500, detail="Project persist failed")
        return await summary_for_project(session, result)

    pid = str(uuid.uuid4())
    pm = ProjectModel(
        id=pid,
        title=create.title,
        concept_id=create.concept_id,
        status="draft",
        output_format=create.output_format.value,
        performance_profile=create.performance_profile.value,
        continuity_mode=create.continuity_mode.value,
        style_brief_json=_dump_json({}),
        characters_json=_dump_json([]),
        environments_json=_dump_json([]),
        audio_plan_json=_dump_json({}),
        metadata_json=_dump_json(
            {
                "style_ref_ids": create.style_ref_ids,
                "character_ref_ids": create.character_ref_ids,
                "lora_ids": create.lora_ids,
            }
        ),
    )
    session.add(pm)
    await session.flush()
    return await summary_for_project(session, pm)


@router.get("/", response_model=list[ProjectSummary])
async def list_projects(
    status: str | None = Query(None, description="Filter by project status"),
    session: AsyncSession = Depends(get_session),
):
    stmt = select(ProjectModel).order_by(ProjectModel.created_at.desc())
    if status:
        stmt = stmt.where(ProjectModel.status == status)
    result = await session.execute(stmt)
    rows = result.scalars().all()
    summaries: list[ProjectSummary] = []
    for pm in rows:
        summaries.append(await summary_for_project(session, pm))
    return summaries


@router.get("/{project_id}")
async def get_project(project_id: str, session: AsyncSession = Depends(get_session)):
    pm = await session.get(ProjectModel, project_id)
    if pm is None:
        raise HTTPException(status_code=404, detail="Project not found")

    scenes_result = await session.execute(
        select(SceneModel)
        .where(SceneModel.project_id == project_id)
        .order_by(SceneModel.sequence_index)
    )
    scenes = list(scenes_result.scalars().all())

    shots_result = await session.execute(
        select(ShotModel)
        .where(ShotModel.project_id == project_id)
        .order_by(ShotModel.sequence_index)
    )
    shots = list(shots_result.scalars().all())

    return {
        "project": _project_to_dict(pm),
        "scenes": [_scene_to_dict(s) for s in scenes],
        "shots": [_shot_to_dict(s) for s in shots],
    }


@router.delete("/{project_id}")
async def delete_project(project_id: str, session: AsyncSession = Depends(get_session)):
    pm = await session.get(ProjectModel, project_id)
    if pm is None:
        raise HTTPException(status_code=404, detail="Project not found")
    await session.execute(
        update(ProjectModel).where(ProjectModel.id == project_id).values(status="cancelled")
    )
    return {"deleted": True, "project_id": project_id, "status": "cancelled"}


@router.patch("/{project_id}")
async def patch_project(
    project_id: str,
    body: ProjectPatch,
    session: AsyncSession = Depends(get_session),
):
    pm = await session.get(ProjectModel, project_id)
    if pm is None:
        raise HTTPException(status_code=404, detail="Project not found")

    values: dict[str, Any] = {}
    if body.title is not None:
        values["title"] = body.title
    if body.status is not None:
        values["status"] = body.status
    if body.description is not None:
        values["synopsis"] = body.description
    if not values:
        return _project_to_dict(pm)

    await session.execute(update(ProjectModel).where(ProjectModel.id == project_id).values(**values))
    await session.flush()
    pm2 = await session.get(ProjectModel, project_id)
    if pm2 is None:
        raise HTTPException(status_code=404, detail="Project not found")
    return _project_to_dict(pm2)


@router.post("/{project_id}/render")
async def render_project_job(
    project_id: str,
    profile: str | None = Query(None, description="Performance profile"),
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_app_settings),
):
    pm = await session.get(ProjectModel, project_id)
    if pm is None:
        raise HTTPException(status_code=404, detail="Project not found")

    effective_profile = profile or settings.performance_profile.value
    mgr = JobManager()
    job = await mgr.create_job(
        session,
        JobCreate(
            job_type="render_project",
            project_id=project_id,
            stage=JobStage.STILL_GENERATION,
            parameters={"profile": effective_profile, "project_id": project_id},
            tags=[f"profile:{effective_profile}"],
        ),
    )
    if job is None:
        raise HTTPException(status_code=500, detail="Failed to create render job")
    return job.model_dump(mode="json")

