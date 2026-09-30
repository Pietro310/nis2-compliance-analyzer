"""Background jobs: status polling and cancellation (spec §37)."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.core.database import get_db, get_session_factory
from app.core.errors import NotFoundError
from app.models.requirements import BackgroundJob
from app.schemas.requirements import JobOut
from app.services.job_store import JobStore

router = APIRouter(prefix="/jobs", tags=["jobs"])


@router.get("", response_model=list[JobOut])
def list_jobs(session: Annotated[Session, Depends(get_db)], kind: str | None = None,
              limit: Annotated[int, Query(ge=1, le=100)] = 20) -> list[JobOut]:
    stmt = select(BackgroundJob).order_by(BackgroundJob.created_at.desc()).limit(limit)
    if kind:
        stmt = stmt.where(BackgroundJob.kind == kind)
    return [JobOut.model_validate(j) for j in session.scalars(stmt)]


@router.get("/{job_id}", response_model=JobOut)
def get_job(session: Annotated[Session, Depends(get_db)], job_id: str) -> JobOut:
    job = session.get(BackgroundJob, job_id)
    if job is None:
        raise NotFoundError("Job non trovato.")
    return JobOut.model_validate(job)


@router.post("/{job_id}/cancel", response_model=JobOut)
def cancel_job(
    session: Annotated[Session, Depends(get_db)],
    factory: Annotated[sessionmaker[Session], Depends(get_session_factory)],
    job_id: str,
) -> JobOut:
    """Cooperative: the job stops before its next item."""
    return JobOut.model_validate(JobStore(factory).request_cancel(session, job_id))
