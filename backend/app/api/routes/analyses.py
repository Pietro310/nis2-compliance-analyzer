"""Company documents and analyses API (spec §18, §36, §37)."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, File, Query, Response, UploadFile

from app.core.dependencies import get_analysis_service
from app.schemas.analysis import (
    AnalysisCreate,
    AnalysisDetail,
    AnalysisReadiness,
    AnalysisRequirementOut,
    AnalysisSummary,
    DocumentOut,
    FindingOut,
    SelectionUpdate,
)
from app.schemas.knowledge import AuditEventOut
from app.services.analysis.service import AnalysisService

Service = Annotated[AnalysisService, Depends(get_analysis_service)]

documents_router = APIRouter(prefix="/documents", tags=["documents"])
router = APIRouter(prefix="/analyses", tags=["analyses"])


@documents_router.post("/upload", response_model=DocumentOut, status_code=201)
def upload_document(
    service: Service, file: Annotated[UploadFile, File(description="PDF, DOCX, XLSX, TXT o MD")]
) -> DocumentOut:
    """Validate and store one company document (to be attached to an analysis)."""
    return service.upload(file.file, file.filename, file.content_type)


@documents_router.get("/{document_id}", response_model=DocumentOut)
def get_document(service: Service, document_id: str) -> DocumentOut:
    return service.get_document(document_id)


@documents_router.delete("/{document_id}", status_code=204)
def delete_document(service: Service, document_id: str) -> Response:
    """Remove an upload that has not been attached to an analysis."""
    service.delete_document(document_id)
    return Response(status_code=204)


@router.get("/readiness", response_model=AnalysisReadiness)
def readiness(service: Service) -> AnalysisReadiness:
    return service.readiness()


@router.post("", response_model=AnalysisDetail, status_code=202)
def create_analysis(service: Service, body: AnalysisCreate) -> AnalysisDetail:
    """Create the analysis and queue it; poll GET /analyses/{id} for progress."""
    return service.create(body)


@router.get("", response_model=list[AnalysisSummary])
def list_analyses(service: Service, status: str | None = None,
                  limit: Annotated[int, Query(ge=1, le=500)] = 100) -> list[AnalysisSummary]:
    return service.list(status, limit)


@router.get("/{analysis_id}", response_model=AnalysisDetail)
def get_analysis(service: Service, analysis_id: str) -> AnalysisDetail:
    return service.get(analysis_id)


@router.get("/{analysis_id}/requirements", response_model=list[AnalysisRequirementOut])
def analysis_requirements(service: Service, analysis_id: str,
                          only_candidates: bool = False) -> list[AnalysisRequirementOut]:
    return service.requirements(analysis_id, only_candidates=only_candidates)


@router.patch("/{analysis_id}/requirements", response_model=list[AnalysisRequirementOut])
def update_selection(service: Service, analysis_id: str, body: SelectionUpdate) -> list[AnalysisRequirementOut]:
    """Confirm / change which requirements will be analysed (human control over discovery)."""
    return service.update_selection(analysis_id, body)


@router.post("/{analysis_id}/run", response_model=AnalysisDetail, status_code=202)
def run_requirements(service: Service, analysis_id: str) -> AnalysisDetail:
    """Start the requirement-by-requirement analysis of the selected requirements (queued job)."""
    return service.run_requirements(analysis_id)


@router.get("/{analysis_id}/findings", response_model=list[FindingOut])
def findings(service: Service, analysis_id: str) -> list[FindingOut]:
    """Structured assessment of each analysed requirement, with company and regulatory evidence."""
    return service.findings(analysis_id)


@router.get("/{analysis_id}/events", response_model=list[AuditEventOut])
def analysis_events(service: Service, analysis_id: str) -> list[AuditEventOut]:
    return [AuditEventOut.model_validate(e) for e in service.events(analysis_id)]


@router.post("/{analysis_id}/cancel", response_model=AnalysisDetail)
def cancel_analysis(service: Service, analysis_id: str) -> AnalysisDetail:
    return service.cancel(analysis_id)


@router.post("/{analysis_id}/retry", response_model=AnalysisDetail, status_code=202)
def retry_analysis(service: Service, analysis_id: str) -> AnalysisDetail:
    return service.retry(analysis_id)


@router.delete("/{analysis_id}", status_code=204)
def delete_analysis(service: Service, analysis_id: str) -> Response:
    """Delete the analysis and all its files and data (the audit trail is kept)."""
    service.delete(analysis_id)
    return Response(status_code=204)
