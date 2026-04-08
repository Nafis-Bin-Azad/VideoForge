from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession

from video_forge.api.deps import get_session
from video_forge.core.enums import JobStatus
from video_forge.core.schemas.job import JobCreate, JobDetail, JobListQuery, JobUpdate
from video_forge.jobs.manager import JobManager

logger = logging.getLogger(__name__)

router = APIRouter()
_manager = JobManager()


@router.post("/", response_model=JobDetail)
async def create_job(create: JobCreate, session: AsyncSession = Depends(get_session)):
    return await _manager.create_job(session, create)


@router.get("/", response_model=list[JobDetail])
async def list_jobs(
    status: str | None = None,
    project_id: str | None = None,
    job_type: str | None = None,
    limit: int = Query(default=50, ge=0, le=200),
    offset: int = Query(default=0, ge=0),
    session: AsyncSession = Depends(get_session),
):
    parsed_status = None
    if status:
        try:
            parsed_status = JobStatus(status)
        except ValueError:
            raise HTTPException(status_code=422, detail=f"Invalid job status: {status}")
    query = JobListQuery(
        status=parsed_status,
        project_id=project_id,
        job_type=job_type,
        limit=limit,
        offset=offset,
    )
    return await _manager.list_jobs(session, query)


@router.get("/{job_id}", response_model=JobDetail)
async def get_job(job_id: str, session: AsyncSession = Depends(get_session)):
    job = await _manager.get_job(session, job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Job not found")
    return job


@router.patch("/{job_id}", response_model=JobDetail)
async def update_job(job_id: str, update: JobUpdate, session: AsyncSession = Depends(get_session)):
    result = await _manager.update_job(session, job_id, update)
    if result is None:
        raise HTTPException(status_code=404, detail="Job not found")
    return result


@router.post("/{job_id}/cancel")
async def cancel_job(job_id: str, session: AsyncSession = Depends(get_session)):
    result = await _manager.update_job(session, job_id, JobUpdate(status=JobStatus.CANCELLED))
    if result is None:
        raise HTTPException(status_code=404, detail="Job not found")
    return {"cancelled": True, "job_id": job_id}


@router.post("/{job_id}/retry")
async def retry_job(job_id: str, session: AsyncSession = Depends(get_session)):
    result = await _manager.update_job(session, job_id, JobUpdate(status=JobStatus.QUEUED))
    if result is None:
        raise HTTPException(status_code=404, detail="Job not found")
    return {"retrying": True, "job_id": job_id}


@router.delete("/{job_id}")
async def delete_job(job_id: str, session: AsyncSession = Depends(get_session)):
    deleted = await _manager.delete_job(session, job_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Job not found")
    return {"deleted": True, "job_id": job_id}
