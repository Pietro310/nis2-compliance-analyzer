from __future__ import annotations

from datetime import date, datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.models.enums import AuthorityLevel, EntityType, KnowledgeStatus, SourceType

DOCUMENT_ID_PATTERN = r"^[A-Z0-9][A-Z0-9._-]{2,63}$"
# "2026", "2026-04" or "2026-04-15": official documents often state only the month.
PARTIAL_DATE_PATTERN = r"^\d{4}(-(0[1-9]|1[0-2])(-(0[1-9]|[12]\d|3[01]))?)?$"


def _clean_list(values: list[str]) -> list[str]:
    out: list[str] = []
    for v in values:
        v = " ".join(str(v).split())
        if v and v not in out:
            out.append(v)
    return out


class _DatesMixin(BaseModel):
    @model_validator(mode="after")
    def _check_dates(self):  # type: ignore[no-untyped-def]
        eff, exp = getattr(self, "effective_date", None), getattr(self, "expiration_date", None)
        if eff and exp and exp <= eff:
            raise ValueError("expiration_date deve essere successiva a effective_date")
        return self


class VersionMetadata(_DatesMixin):
    version: str = Field(min_length=1, max_length=40)
    publication_date: str | None = Field(default=None, pattern=PARTIAL_DATE_PATTERN)
    effective_date: date | None = None
    expiration_date: date | None = None
    notes: str | None = Field(default=None, max_length=2000)

    @field_validator("version")
    @classmethod
    def _strip(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("versione obbligatoria")
        return v


class SourceMetadata(BaseModel):
    title: str = Field(min_length=3, max_length=300)
    issuer: str | None = Field(default=None, max_length=120)
    source_type: SourceType
    document_type: str = Field(min_length=2, max_length=60, pattern=r"^[a-z0-9_]+$")
    authority_level: AuthorityLevel
    # Empty = applies to every entity type / sector.
    entity_types: list[EntityType] = Field(default_factory=list)
    sectors: list[str] = Field(default_factory=list)
    tags: list[str] = Field(default_factory=list)
    description: str | None = Field(default=None, max_length=4000)
    human_validated: bool = False
    index_exclusions: list[str] = Field(default_factory=list)

    @field_validator("sectors", "tags", "index_exclusions")
    @classmethod
    def _dedupe(cls, v: list[str]) -> list[str]:
        return _clean_list(v)


class KnowledgeSourceCreate(SourceMetadata, VersionMetadata):
    """Metadata sent together with the first file of a new source."""

    document_id: str | None = Field(default=None, pattern=DOCUMENT_ID_PATTERN)


class KnowledgeSourceUpdate(BaseModel):
    """Partial update of source-level metadata. Only provided fields change."""

    title: str | None = Field(default=None, min_length=3, max_length=300)
    issuer: str | None = Field(default=None, max_length=120)
    source_type: SourceType | None = None
    document_type: str | None = Field(default=None, min_length=2, max_length=60, pattern=r"^[a-z0-9_]+$")
    authority_level: AuthorityLevel | None = None
    entity_types: list[EntityType] | None = None
    sectors: list[str] | None = None
    tags: list[str] | None = None
    description: str | None = Field(default=None, max_length=4000)
    human_validated: bool | None = None
    index_exclusions: list[str] | None = None
    active: bool | None = None

    @field_validator("sectors", "tags", "index_exclusions")
    @classmethod
    def _dedupe(cls, v: list[str] | None) -> list[str] | None:
        return None if v is None else _clean_list(v)


class KnowledgeVersionUpdate(_DatesMixin):
    version: str | None = Field(default=None, min_length=1, max_length=40)
    publication_date: str | None = Field(default=None, pattern=PARTIAL_DATE_PATTERN)
    effective_date: date | None = None
    expiration_date: date | None = None
    notes: str | None = Field(default=None, max_length=2000)


class KnowledgeVersionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    version: str
    is_current: bool
    filename: str
    file_format: str
    mime_type: str | None
    size_bytes: int
    checksum_sha256: str
    publication_date: str | None
    effective_date: date | None
    expiration_date: date | None
    notes: str | None
    status: KnowledgeStatus
    status_message: str | None
    error_code: str | None
    parser_name: str | None
    parser_version: str | None
    detected_title: str | None
    page_count: int | None
    block_count: int | None
    section_count: int | None
    table_count: int | None
    warnings: list[str]
    chunk_count: int | None
    created_at: datetime
    parsed_at: datetime | None
    indexed_at: datetime | None
    in_force: bool


class KnowledgeSourceOut(BaseModel):
    document_id: str
    title: str
    issuer: str | None
    source_type: SourceType
    document_type: str
    authority_level: AuthorityLevel
    entity_types: list[EntityType]
    sectors: list[str]
    tags: list[str]
    description: str | None
    active: bool
    human_validated: bool
    index_exclusions: list[str]
    created_at: datetime
    updated_at: datetime
    # Effective state: DISABLED when the source is deactivated, otherwise the
    # state of its most recent version.
    status: KnowledgeStatus
    current_version: KnowledgeVersionOut | None
    latest_version: KnowledgeVersionOut | None
    version_count: int
    # Human-readable reasons why this source is not used (or used with caution).
    notices: list[str]


class KnowledgeSourceDetail(KnowledgeSourceOut):
    versions: list[KnowledgeVersionOut]


class AuditEventOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    created_at: datetime
    event_type: str
    entity_type: str
    entity_id: str
    actor: str
    request_id: str | None
    details: dict[str, Any]


class KnowledgeStats(BaseModel):
    sources_total: int
    sources_active: int
    sources_by_status: dict[str, int]
    sources_usable: int  # active, processed current version in force, internal ones validated
    sources_needing_attention: int  # FAILED / OCR_REQUIRED
    total_blocks: int
    total_chunks: int
    # Deterministic identifier of the KB content in use (active sources, current
    # versions): recorded by analyses to know exactly which KB they used.
    kb_fingerprint: str | None
    last_update: datetime | None


class ExtractedSection(BaseModel):
    id: str
    title: str
    number: str | None
    level: int
    path: list[str]
    location: str


class ExtractedBlock(BaseModel):
    id: str
    type: str
    text: str
    level: int | None
    number: str | None
    identifiers: list[str]
    location: str
    location_detail: dict[str, Any]
    section_path: list[str]


class ExtractedContent(BaseModel):
    version_id: str
    extraction_status: str
    warnings: list[str]
    metadata: dict[str, Any]
    sections: list[ExtractedSection]
    blocks: list[ExtractedBlock]
    total_blocks: int
    offset: int
    limit: int


class VectorIndexOut(BaseModel):
    collection_name: str
    index_version: int
    embedding_model: str
    embedding_dimension: int
    distance: str
    chunker_version: str
    status: str
    status_message: str | None
    chunk_count: int
    created_at: datetime
    activated_at: datetime | None


class IndexStatusOut(BaseModel):
    alias: str
    configured_embedding_model: str
    active: VectorIndexOut | None
    building: VectorIndexOut | None
    last_failed: VectorIndexOut | None
    stale: bool  # blocking: different embedding model
    stale_reason: str | None
    outdated_reason: str | None  # non-blocking: rebuild recommended (e.g. newer chunker)
    points_count: int
    collection_exists: bool
    qdrant_error: str | None


class ChunkOut(BaseModel):
    chunk_id: str
    chunk_index: int
    text: str
    context_header: str
    token_estimate: int
    text_sha256: str
    citation: str
    section_path: list[str]
    requirement_id: str | None
    requirement_family: str | None
    identifiers: list[str]
    chunker_version: str
    overlap_note: str | None


class ChunksPage(BaseModel):
    version_id: str
    total: int
    offset: int
    limit: int
    chunks: list[ChunkOut]
