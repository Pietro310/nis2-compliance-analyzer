"""Requirements Catalog API (spec §17)."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends

from app.core.dependencies import get_requirements_service
from app.schemas.requirements import (
    CatalogImportOut,
    CatalogStats,
    JobOut,
    ProposeRequest,
    RequirementDetail,
    RequirementSummary,
    RequirementUpdate,
    ValidateRequest,
)
from app.services.requirements.service import RequirementsService

router = APIRouter(prefix="/requirements", tags=["requirements"])
Service = Annotated[RequirementsService, Depends(get_requirements_service)]


@router.get("", response_model=list[RequirementSummary])
def list_requirements(
    service: Service, entity_type: str | None = None, function_code: str | None = None, kind: str | None = None,
    elements_status: str | None = None, active: bool | None = True, q: str | None = None,
) -> list[RequirementSummary]:
    return service.list(entity_type=entity_type, function_code=function_code, kind=kind,
                        elements_status=elements_status, active=active, q=q)


@router.get("/stats", response_model=CatalogStats)
def stats(service: Service) -> CatalogStats:
    return service.stats()


@router.post("/import", response_model=CatalogImportOut)
def import_catalog(service: Service) -> CatalogImportOut:
    """(Re)build the catalog from the official structured sources of the Knowledge Base."""
    return service.import_catalog()


@router.post("/propose", response_model=JobOut, status_code=202)
def propose(service: Service, request: ProposeRequest) -> JobOut:
    """Queue AI proposals of mandatory elements / expected evidence (to be validated by a human)."""
    job_id = service.propose(request)
    from app.models.requirements import BackgroundJob

    return JobOut.model_validate(service.session.get(BackgroundJob, job_id))


@router.get("/{row_id}", response_model=RequirementDetail)
def get_requirement(service: Service, row_id: str) -> RequirementDetail:
    return service.get(row_id)


@router.patch("/{row_id}", response_model=RequirementDetail)
def update_requirement(service: Service, row_id: str, patch: RequirementUpdate) -> RequirementDetail:
    return service.update(row_id, patch)


@router.post("/{row_id}/validate", response_model=RequirementDetail)
def validate(service: Service, row_id: str, body: ValidateRequest) -> RequirementDetail:
    return service.validate(row_id, body.note)
