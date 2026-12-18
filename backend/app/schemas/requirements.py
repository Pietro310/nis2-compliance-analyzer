from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

ElementsStatus = Literal["none", "draft", "validated", "needs_revalidation"]
Severity = Literal["low", "medium", "high", "critical"]


class ElementOut(BaseModel):
    id: str
    name: str
    description: str
    evidence_quote: str | None = None
    origin: Literal["ai", "human"]
    created_at: str | None = None
    grounded: bool  # quote found verbatim in the requirement text


class ElementIn(BaseModel):
    id: str | None = None
    name: str = Field(min_length=2, max_length=120)
    description: str = Field(default="", max_length=600)
    evidence_quote: str | None = Field(default=None, max_length=800)


class RequirementSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    requirement_id: str
    variant: str
    kind: str
    measure_code: str
    point: int | None
    function_code: str | None
    category_code: str | None
    category_name: str | None
    title: str
    entity_types: list[str]
    policy_domains: list[str]
    source_document_id: str | None
    source_citation: str | None
    elements_status: str
    mandatory_count: int
    evidence_count: int
    severity: str | None
    active: bool


class RequirementDetail(RequirementSummary):
    function_name: str | None
    description: str
    measure_description: str | None
    sectors: list[str]
    source_version_id: str | None
    source_version: str | None
    source_section: str | None
    source_page: int | None
    source_chunk_id: str | None
    structured_sources: list[dict[str, Any]]
    mandatory_elements: list[ElementOut]
    expected_evidence: list[ElementOut]
    elements_proposal: dict[str, Any] | None
    validated_by: str | None
    validated_at: datetime | None
    validation_note: str | None
    status_note: str | None
    catalog_documents: list[dict[str, Any]] = []  # documents of the NIS2 document catalog serving it
    created_at: datetime
    updated_at: datetime


class RequirementUpdate(BaseModel):
    severity: Severity | None = None
    clear_severity: bool = False
    active: bool | None = None
    mandatory_elements: list[ElementIn] | None = Field(default=None, max_length=30)
    expected_evidence: list[ElementIn] | None = Field(default=None, max_length=30)


class ValidateRequest(BaseModel):
    note: str | None = Field(default=None, max_length=2000)


class ProposeRequest(BaseModel):
    """Bulk AI proposal. By default only requirements without elements, never validated ones."""

    requirement_ids: list[str] = Field(default_factory=list)  # catalog row ids; empty = by filter
    entity_type: Literal["essenziale", "importante"] | None = None
    only_missing: bool = True
    force: bool = False  # also overwrite validated sets (explicit confirmation in the UI)
    limit: int | None = Field(default=None, ge=1, le=500)


class CatalogImportOut(BaseModel):
    created: int
    updated: int
    unchanged: int
    deactivated: int
    needs_revalidation: int
    warnings: list[str]
    sources: list[dict[str, str]]
    document_catalog: dict[str, Any] = {}  # import of the internal document map (catalog_documents)


class CatalogStats(BaseModel):
    total: int
    active: int
    by_kind: dict[str, int]
    by_elements_status: dict[str, int]
    by_function: dict[str, int]
    applicable_essenziale: int
    applicable_importante: int
    last_import_at: str | None
    sources_changed_since_import: list[str]  # KB sources updated after the last catalog import


class JobOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    kind: str
    status: str
    total: int
    done: int
    failed: int
    message: str | None
    params: dict[str, Any]
    result: dict[str, Any]
    cancel_requested: bool
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
