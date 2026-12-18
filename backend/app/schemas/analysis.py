from __future__ import annotations

from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.models.enums import AssessmentStatus, CompanyDocumentType, EntityType

MAX_DOCUMENTS_PER_ANALYSIS = 10


class DocumentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    filename: str
    file_format: str
    mime_type: str | None
    size_bytes: int
    checksum_sha256: str
    status: str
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
    structure: dict[str, Any] | None
    created_at: datetime
    parsed_at: datetime | None
    file_available: bool
    analysis_id: str | None


class AnalysisDocumentIn(BaseModel):
    document_id: str
    declared_type: CompanyDocumentType | None = None  # "tipologia documento, se conosciuta"
    catalog_code: str | None = Field(default=None, max_length=20)  # document of the NIS2 document catalog


class AnalysisCreate(BaseModel):
    title: str | None = Field(default=None, max_length=200)
    company_name: str | None = Field(default=None, max_length=200)
    project_name: str | None = Field(default=None, max_length=200)
    entity_type: EntityType  # applicability profile
    # DOCUMENT_ANALYSIS: one or a few documents; CORPUS_ANALYSIS: the whole documentation set.
    analysis_mode: Literal["DOCUMENT_ANALYSIS", "CORPUS_ANALYSIS"] = "DOCUMENT_ANALYSIS"
    sectors: list[str] = Field(default_factory=list, max_length=20)
    notes: str | None = Field(default=None, max_length=2000)
    documents: list[AnalysisDocumentIn] = Field(min_length=1, max_length=MAX_DOCUMENTS_PER_ANALYSIS)

    @field_validator("title", "company_name", "project_name", "notes")
    @classmethod
    def _strip(cls, v: str | None) -> str | None:
        return (v or "").strip() or None

    @field_validator("documents")
    @classmethod
    def _unique(cls, v: list[AnalysisDocumentIn]) -> list[AnalysisDocumentIn]:
        if len({d.document_id for d in v}) != len(v):
            raise ValueError("Lo stesso documento è indicato più volte.")
        return v


class AnalysisDocumentOut(BaseModel):
    document: DocumentOut
    position: int
    declared_type: str | None
    effective_type: str | None
    declared_catalog_code: str | None
    catalog_code: str | None
    classification_status: str
    classification: dict[str, Any] | None
    checks: dict[str, Any] | None  # temporal / structural checks at the analysis date


class AnalysisRequirementOut(BaseModel):
    id: int
    requirement_pk: str
    requirement_id: str
    variant: str
    title: str
    rank: int
    score: float
    domain_match: bool
    candidate: bool
    selected: bool
    selection_origin: str
    reasons: list[str]
    matches: list[dict[str, Any]]
    policy_domains: list[str]
    catalog_documents: list[dict[str, Any]]
    catalog_primary: bool
    # The catalog text changed (or the requirement was removed/deactivated) since discovery.
    catalog_changed: bool


class AnalysisSummary(BaseModel):
    id: str
    title: str
    company_name: str | None
    project_name: str | None
    entity_type: str
    status: str
    stage: str | None
    progress_message: str | None
    error_message: str | None
    document_count: int
    summary: dict[str, Any]
    created_at: datetime
    prepared_at: datetime | None
    finished_at: datetime | None


class AnalysisDetail(AnalysisSummary):
    sectors: list[str]
    notes: str | None
    analysis_mode: str
    analysis_date: date | None
    error_code: str | None
    cancel_requested: bool
    llm_model: str | None
    embedding_model: str | None
    kb_fingerprint: str | None
    catalog_info: dict[str, Any]
    prompts: list[dict[str, Any]]
    parameters: dict[str, Any]
    step_durations_ms: dict[str, Any]
    started_at: datetime | None
    analysis_requested_at: datetime | None
    analyzed_at: datetime | None
    can_run_requirements: bool
    documents: list[AnalysisDocumentOut]


class SelectionChange(BaseModel):
    id: int
    selected: bool


class SelectionUpdate(BaseModel):
    changes: list[SelectionChange] = Field(min_length=1, max_length=500)


class AnalysisReadiness(BaseModel):
    """What "Nuova analisi" needs (spec §59): a usable Knowledge Base and a catalog."""

    ready: bool
    kb_usable_sources: int
    kb_fingerprint: str | None
    catalog_active: int
    catalog_by_entity_type: dict[str, int]
    llm_model: str
    embedding_model: str
    max_upload_size_mb: int
    max_documents: int
    issues: list[str]


class EvidenceOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    kind: str  # company | regulatory
    ref: str
    document_id: str
    document_title: str
    document_version: str | None
    version_id: str | None
    chunk_id: str
    citation: str
    quote: str
    grounded: bool
    score: float | None
    evidence_kind: str | None = None
    ambiguous: bool = False


class FindingOut(BaseModel):
    id: str
    position: int
    requirement_pk: str
    requirement_id: str
    variant: str
    title: str
    requirement_text: str
    elements_source: str
    outcome: str
    status: str
    llm_status: str | None
    confidence: float | None  # operational confidence after the Requirements Engine caps
    llm_confidence: float | None
    confidence_label: str | None
    relation: str | None  # PRIMARIO | SECONDARIO | CORRELATO | FUORI_AMBITO
    recommendations: list[str]
    checks: dict[str, Any]
    engine: dict[str, Any] | None  # Requirements Engine decision (rules, coverage, caps)
    summary: str | None
    reason: str | None
    elements: list[dict[str, Any]]
    covered_elements: list[str]
    missing_elements: list[str]
    corrective_actions: list[str]
    suggested_text: str | None
    needs_human_review: bool
    review_reasons: list[str]
    validation_issues: list[dict[str, Any]]
    retrieval_trace_id: int | None
    retrieval: dict[str, Any]
    prompt: dict[str, Any]
    llm: dict[str, Any]
    error_code: str | None
    error_message: str | None
    company_evidence: list[EvidenceOut]
    regulatory_evidence: list[EvidenceOut]
    review_status: str  # pending | confirmed | overridden
    reviewed_status: str | None
    effective_status: str  # human decision when overridden, otherwise the engine status
    review_note: str | None
    reviewed_by: str | None
    reviewed_at: datetime | None
    created_at: datetime


class FindingReview(BaseModel):
    """Human decision on a finding (spec §30): confirm the assessment, override it, or reset."""

    decision: Literal["confirm", "override", "reset"]
    status: AssessmentStatus | None = None  # required for "override"
    note: str | None = Field(default=None, max_length=2000)

    @model_validator(mode="after")
    def _check(self) -> FindingReview:
        if self.decision == "override":
            if self.status is None:
                raise ValueError("Per modificare l'esito indicare il nuovo stato.")
            if len((self.note or "").strip()) < 5:
                raise ValueError("Per modificare l'esito è obbligatoria una motivazione.")
        return self


class ReportOut(BaseModel):
    id: str
    version: int
    reason: str
    generator_version: str
    created_at: datetime
    html_url: str
    csv_url: str
    content: dict[str, Any] | None = None


class CatalogDocumentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    code: str
    title: str
    category: str | None
    doc_type: str | None
    nature: str | None
    board_approval: bool | None
    review: str | None
    requirements_essenziale: list[str]
    requirements_importante: list[str]
