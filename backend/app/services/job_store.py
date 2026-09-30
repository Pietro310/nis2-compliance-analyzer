"""Persistent background jobs with progress and cooperative cancellation (spec §37).

Long LLM tasks (and, later, analyses) run on the in-process LLM runner; their state
lives in `background_jobs` so the UI can poll it and the history survives restarts.
Jobs interrupted by a restart are marked FAILED at startup (never resumed silently).
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import InvalidStateError, NotFoundError
from app.models.knowledge import utcnow
from app.models.requirements import BackgroundJob

ACTIVE = ("QUEUED", "RUNNING")


class JobStore:
    def __init__(self, session_factory: Callable[[], Session]) -> None:
        self._sessions = session_factory

    def create(self, kind: str, total: int, params: dict[str, Any]) -> str:
        with self._sessions() as s:
            if s.scalar(select(BackgroundJob.id).where(BackgroundJob.kind == kind,
                                                       BackgroundJob.status.in_(ACTIVE))):
                raise InvalidStateError("Un'operazione dello stesso tipo è già in corso.")
            job = BackgroundJob(kind=kind, status="QUEUED", total=total, params=params)
            s.add(job)
            s.commit()
            return job.id

    def start(self, job_id: str) -> None:
        self._update(job_id, status="RUNNING", started_at=utcnow())

    def progress(self, job_id: str, *, done: int, failed: int, message: str | None = None) -> None:
        self._update(job_id, done=done, failed=failed, message=message)

    def finish(
        self, job_id: str, status: str, message: str | None = None, result: dict[str, Any] | None = None
    ) -> None:
        self._update(job_id, status=status, message=message, finished_at=utcnow(), result=result or {})

    def cancel_requested(self, job_id: str) -> bool:
        with self._sessions() as s:
            return bool(s.scalar(select(BackgroundJob.cancel_requested).where(BackgroundJob.id == job_id)))

    def request_cancel(self, session: Session, job_id: str) -> BackgroundJob:
        job = session.get(BackgroundJob, job_id)
        if job is None:
            raise NotFoundError("Job non trovato.")
        if job.status not in ACTIVE:
            raise InvalidStateError(f"Il job è già terminato ({job.status}).")
        job.cancel_requested = True
        session.commit()
        return job

    def fail_interrupted(self) -> int:
        with self._sessions() as s:
            jobs = list(s.scalars(select(BackgroundJob).where(BackgroundJob.status.in_(ACTIVE))))
            for j in jobs:
                j.status = "FAILED"
                j.message = "Interrotto dal riavvio dell'applicazione: rilanciare l'operazione."
                j.finished_at = utcnow()
            s.commit()
            return len(jobs)

    def _update(self, job_id: str, **fields: Any) -> None:
        with self._sessions() as s:
            job = s.get(BackgroundJob, job_id)
            if job is None:
                return
            for k, v in fields.items():
                setattr(job, k, v)
            s.commit()
