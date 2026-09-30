"""Knowledge Base administration API (spec §6, §36)."""

from __future__ import annotations

import json
from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, Query, Response, UploadFile
from pydantic import ValidationError

from app.core.dependencies import get_kb_service
from app.core.errors import ValidationFailedError
from app.schemas.knowledge import (
    AuditEventOut,
    ChunksPage,
    ExtractedContent,
    IndexStatusOut,
    KnowledgeSourceCreate,
    KnowledgeSourceDetail,
    KnowledgeSourceOut,
    KnowledgeSourceUpdate,
    KnowledgeStats,
    KnowledgeVersionOut,
    KnowledgeVersionUpdate,
    VersionMetadata,
)
from app.services.knowledge.service import KnowledgeBaseService

router = APIRouter(prefix="/kb", tags=["knowledge-base"])
Service = Annotated[KnowledgeBaseService, Depends(get_kb_service)]


def _parse_metadata[T](raw: str, model: type[T]) -> T:
    """Multipart uploads carry metadata as a JSON string field."""
    try:
        return model.model_validate(json.loads(raw))  # type: ignore[attr-defined]
    except json.JSONDecodeError as exc:
        raise ValidationFailedError("Metadati non validi: JSON malformato.") from exc
    except ValidationError as exc:
        raise ValidationFailedError(
            "Metadati non validi.",
            details={"errors": [{"field": ".".join(map(str, e["loc"])), "message": e["msg"]} for e in exc.errors()]},
        ) from exc


@router.get("/documents", response_model=list[KnowledgeSourceOut])
def list_documents(service: Service, active: bool | None = None) -> list[KnowledgeSourceOut]:
    return service.list_sources(active)


@router.post("/documents", response_model=KnowledgeSourceDetail, status_code=201)
def create_document(
    service: Service,
    file: Annotated[UploadFile, File(description="PDF, DOCX, XLSX, TXT o MD")],
    metadata: Annotated[str, Form(description="JSON conforme a KnowledgeSourceCreate")],
) -> KnowledgeSourceDetail:
    meta = _parse_metadata(metadata, KnowledgeSourceCreate)
    return service.create_source(meta, file.file, file.filename, file.content_type)


@router.get("/documents/{document_id}", response_model=KnowledgeSourceDetail)
def get_document(service: Service, document_id: str) -> KnowledgeSourceDetail:
    return service.get_source(document_id)


@router.patch("/documents/{document_id}", response_model=KnowledgeSourceDetail)
def update_document(service: Service, document_id: str, patch: KnowledgeSourceUpdate) -> KnowledgeSourceDetail:
    return service.update_source(document_id, patch)


@router.delete("/documents/{document_id}", status_code=204)
def delete_document(service: Service, document_id: str) -> Response:
    service.delete_source(document_id)
    return Response(status_code=204)


@router.post("/documents/{document_id}/versions", response_model=KnowledgeSourceDetail, status_code=201)
def add_version(
    service: Service,
    document_id: str,
    file: Annotated[UploadFile, File()],
    metadata: Annotated[str, Form(description="JSON conforme a VersionMetadata")],
) -> KnowledgeSourceDetail:
    meta = _parse_metadata(metadata, VersionMetadata)
    return service.add_version(document_id, meta, file.file, file.filename, file.content_type)


@router.get("/documents/{document_id}/events", response_model=list[AuditEventOut])
def document_events(
    service: Service, document_id: str, limit: Annotated[int, Query(ge=1, le=500)] = 100
) -> list[AuditEventOut]:
    return service.source_events(document_id, limit)


@router.get("/versions/{version_id}", response_model=KnowledgeVersionOut)
def get_version(service: Service, version_id: str) -> KnowledgeVersionOut:
    return service.get_version(version_id)


@router.patch("/versions/{version_id}", response_model=KnowledgeVersionOut)
def update_version(service: Service, version_id: str, patch: KnowledgeVersionUpdate) -> KnowledgeVersionOut:
    return service.update_version(version_id, patch)


@router.post("/versions/{version_id}/parse", response_model=KnowledgeVersionOut, status_code=202)
def reparse_version(service: Service, version_id: str) -> KnowledgeVersionOut:
    return service.reparse(version_id)


@router.get("/versions/{version_id}/content", response_model=ExtractedContent)
def version_content(
    service: Service,
    version_id: str,
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
    block_type: str | None = None,
) -> ExtractedContent:
    return service.extracted_content(version_id, offset=offset, limit=limit, block_type=block_type)


@router.get("/stats", response_model=KnowledgeStats)
def stats(service: Service) -> KnowledgeStats:
    return service.stats()


@router.get("/versions/{version_id}/chunks", response_model=ChunksPage)
def version_chunks(
    service: Service,
    version_id: str,
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> ChunksPage:
    return service.chunks(version_id, offset=offset, limit=limit)


@router.post("/documents/{document_id}/index", response_model=KnowledgeSourceDetail, status_code=202)
def index_document(service: Service, document_id: str) -> KnowledgeSourceDetail:
    return service.index_source(document_id)


@router.get("/index", response_model=IndexStatusOut)
def index_status(service: Service) -> IndexStatusOut:
    return service.index_status()


@router.post("/reindex", response_model=IndexStatusOut, status_code=202)
def rebuild_index(service: Service) -> IndexStatusOut:
    """Rebuild Knowledge Base Index: new collection with the configured embedding model, atomic swap."""
    return service.rebuild_index()
