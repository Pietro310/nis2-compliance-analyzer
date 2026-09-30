from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends

from app.core.config import Settings, get_settings
from app.core.dependencies import get_system_status_service
from app.schemas.system import HealthResponse, SystemStatus
from app.services.system.status import SystemStatusService

router = APIRouter(tags=["system"])


@router.get("/health", response_model=HealthResponse)
def health(settings: Annotated[Settings, Depends(get_settings)]) -> HealthResponse:
    """Liveness probe: the backend process is up. Does not check dependencies."""
    return HealthResponse(service=settings.app_name, version=settings.app_version)


@router.get("/system/status", response_model=SystemStatus)
def system_status(
    service: Annotated[SystemStatusService, Depends(get_system_status_service)],
) -> SystemStatus:
    """Readiness: database, Qdrant, Ollama, required models, Knowledge Base."""
    return service.check()


@router.get("/system/features")
def features(settings: Annotated[Settings, Depends(get_settings)]) -> dict[str, bool]:
    """Feature flags the frontend needs (no secrets)."""
    return {"debug_rag": settings.debug_rag}
