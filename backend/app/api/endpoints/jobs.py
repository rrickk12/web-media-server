"""Job endpoints for monitoring background tasks."""

from __future__ import annotations

import json
from datetime import datetime
from typing import List

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlmodel import SQLModel, select
from sqlmodel.ext.asyncio.session import AsyncSession

from app.db.session import get_session
from app.models import Job, JobStatus

router = APIRouter(prefix="/jobs", tags=["jobs"])


class JobRead(SQLModel):
    id: int
    type: str
    status: JobStatus
    progress: int
    total: int
    error: str | None = None
    created_at: datetime
    started_at: datetime | None = None
    finished_at: datetime | None = None
    result: dict | None = None

    model_config = {"from_attributes": True}


def _materialise_job(job: Job) -> JobRead:
    payload = JobRead.model_validate(job)
    payload.result = json.loads(job.result_json) if job.result_json else None
    return payload


@router.get("/", response_model=List[JobRead])
async def list_jobs(
    session: AsyncSession = Depends(get_session),
    job_type: str | None = Query(default=None, description="Filter by job type"),
    status: JobStatus | None = Query(default=None, description="Filter by job status"),
    limit: int = Query(default=20, ge=1, le=100),
) -> List[JobRead]:
    statement = select(Job).order_by(Job.created_at.desc()).limit(limit)
    if job_type:
        statement = statement.where(Job.type == job_type)
    if status:
        statement = statement.where(Job.status == status)
    result = await session.exec(statement)
    jobs = result.all()
    return [_materialise_job(job) for job in jobs]


@router.get("/{job_id}", response_model=JobRead)
async def get_job(job_id: int, session: AsyncSession = Depends(get_session)) -> JobRead:
    job = await session.get(Job, job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Job not found")
    return _materialise_job(job)
