"""RAG debugging API (spec §53). Developer tool: enabled only with DEBUG_RAG=true.

End users never see retrieval internals; analyses call the RetrievalEngine
directly and store their traces (Phase 7+).
"""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.database import get_db
from app.core.dependencies import get_retrieval_engine
from app.core.errors import NotFoundError
from app.models.retrieval import RetrievalTrace
from app.services.rag.retrieval import RetrievalEngine, RetrievalRequest, RetrievalResult


def require_debug(settings: Annotated[Settings, Depends(get_settings)]) -> None:
    if not settings.debug_rag:
        raise NotFoundError("Funzione di debug RAG disattivata (DEBUG_RAG=false).")


router = APIRouter(prefix="/rag", tags=["rag-debug"], dependencies=[Depends(require_debug)])


class TraceSummary(BaseModel):
    id: int
    created_at: Any
    purpose: str
    analysis_id: str | None
    query: str
    result_count: int
    duration_ms: float


class TraceDetail(TraceSummary):
    filters: dict[str, Any]
    embedding_model: str | None
    index_collection: str | None
    result_chunk_ids: list[str]
    trace: dict[str, Any]


@router.post("/search", response_model=RetrievalResult)
def search(
    request: RetrievalRequest, engine: Annotated[RetrievalEngine, Depends(get_retrieval_engine)]
) -> RetrievalResult:
    """Run the full hybrid retrieval and return results with the complete debug trace."""
    return engine.search(request, purpose="debug")


@router.get("/traces", response_model=list[TraceSummary])
def traces(
    session: Annotated[Session, Depends(get_db)], limit: Annotated[int, Query(ge=1, le=200)] = 30
) -> list[TraceSummary]:
    rows = session.scalars(select(RetrievalTrace).order_by(RetrievalTrace.id.desc()).limit(limit))
    return [TraceSummary(id=r.id, created_at=r.created_at, purpose=r.purpose, analysis_id=r.analysis_id,
                         query=r.query, result_count=len(r.result_chunk_ids), duration_ms=r.duration_ms)
            for r in rows]


@router.get("/traces/{trace_id}", response_model=TraceDetail)
def trace(session: Annotated[Session, Depends(get_db)], trace_id: int) -> TraceDetail:
    r = session.get(RetrievalTrace, trace_id)
    if r is None:
        raise NotFoundError("Traccia non trovata.")
    return TraceDetail(id=r.id, created_at=r.created_at, purpose=r.purpose, analysis_id=r.analysis_id,
                       query=r.query, result_count=len(r.result_chunk_ids), duration_ms=r.duration_ms,
                       filters=r.filters, embedding_model=r.embedding_model, index_collection=r.index_collection,
                       result_chunk_ids=r.result_chunk_ids, trace=r.trace)
