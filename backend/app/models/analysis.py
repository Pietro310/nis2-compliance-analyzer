"""Company documents and analyses (spec §18, §20, §37, §43, §44).

* `CompanyDocument` (table `documents`): a file uploaded for analysis. Stored under a
  UUID name, parsed into the normalised model, split into evidence chunks
  (`DocumentChunk`, with their embedding) — never added to the Knowledge Base index.
* `Analysis`: one analysis job over one or more documents, with the applicability
  profile and the exact model / KB / catalog versions it used.
* `AnalysisDocument`: document <-> analysis link, carrying the per-analysis
  classification (declared type, proposed type, grounded topics, prompt version).
  A document belongs to exactly one analysis, so deleting the analysis deletes it.
* `AnalysisRequirement`: requirements of the catalog applicable to the profile, with
  the discovery score, the reasons and the document passages that matched. `selected`
  is the set the requirement-by-requirement analysis will work on; the user can change it.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Any

from sqlalchemy import JSON, Boolean, Date, Float, ForeignKey, Integer, LargeBinary, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base, UTCDateTime
from app.models.enums import AnalysisStatus, DocumentStatus
from app.models.knowledge import utcnow


def _uuid() -> str:
    return str(uuid.uuid4())


class CompanyDocument(Base):
    __tablename__ = "documents"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    filename: Mapped[str] = mapped_column(String(255))  # sanitised original name, display only
    stored_filename: Mapped[str | None] = mapped_column(String(80), unique=True)  # None once the file is removed
    file_format: Mapped[str] = mapped_column(String(10))
    mime_type: Mapped[str | None] = mapped_column(String(120))
    size_bytes: Mapped[int] = mapped_column(Integer)
    checksum_sha256: Mapped[str] = mapped_column(String(64), index=True)

    status: Mapped[str] = mapped_column(String(20), default=DocumentStatus.UPLOADED.value, index=True)
    status_message: Mapped[str | None] = mapped_column(Text)
    error_code: Mapped[str | None] = mapped_column(String(40))
    parser_name: Mapped[str | None] = mapped_column(String(40))
    parser_version: Mapped[str | None] = mapped_column(String(20))
    detected_title: Mapped[str | None] = mapped_column(String(300))
    page_count: Mapped[int | None] = mapped_column(Integer)
    block_count: Mapped[int | None] = mapped_column(Integer)
    section_count: Mapped[int | None] = mapped_column(Integer)
    table_count: Mapped[int | None] = mapped_column(Integer)
    warnings: Mapped[list[str]] = mapped_column(JSON, default=list)
    processed_filename: Mapped[str | None] = mapped_column(String(80))
    # Document structure analysis: outline + structure quality indicators.
    structure: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    chunk_count: Mapped[int | None] = mapped_column(Integer)
    chunker_version: Mapped[str | None] = mapped_column(String(20))

    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    parsed_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    file_deleted_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, onupdate=utcnow)

    link: Mapped[AnalysisDocument | None] = relationship(back_populates="document", uselist=False)
    chunks: Mapped[list[DocumentChunk]] = relationship(
        back_populates="document", cascade="all, delete-orphan", order_by="DocumentChunk.chunk_index"
    )


class DocumentChunk(Base):
    """Evidence unit of a company document, with its embedding (kept in SQLite, not in Qdrant)."""

    __tablename__ = "document_chunks"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    document_id: Mapped[str] = mapped_column(ForeignKey("documents.id", ondelete="CASCADE"), index=True)
    chunk_index: Mapped[int] = mapped_column(Integer)
    text: Mapped[str] = mapped_column(Text)
    context_header: Mapped[str] = mapped_column(Text)
    citation: Mapped[str] = mapped_column(String(300))
    section_path: Mapped[list[str]] = mapped_column(JSON, default=list)
    location: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)  # pages / rows / cells, block ids
    token_estimate: Mapped[int] = mapped_column(Integer)
    text_sha256: Mapped[str] = mapped_column(String(64))
    embedding_model: Mapped[str] = mapped_column(String(120))
    embedding: Mapped[bytes] = mapped_column(LargeBinary)  # float32 little-endian
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)

    document: Mapped[CompanyDocument] = relationship(back_populates="chunks")


class Analysis(Base):
    __tablename__ = "analyses"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    title: Mapped[str] = mapped_column(String(200))
    company_name: Mapped[str | None] = mapped_column(String(200))
    project_name: Mapped[str | None] = mapped_column(String(200))
    entity_type: Mapped[str] = mapped_column(String(20))  # applicability profile: essenziale | importante
    sectors: Mapped[list[str]] = mapped_column(JSON, default=list)
    declared_document_type: Mapped[str | None] = mapped_column(String(40))
    notes: Mapped[str | None] = mapped_column(Text)
    # DOCUMENT_ANALYSIS (default): what the given document(s) can prove; absence of evidence that belongs
    # to other documents is never "MANCANTE". CORPUS_ANALYSIS: the whole documentation set is uploaded.
    analysis_mode: Mapped[str] = mapped_column(String(20), default="DOCUMENT_ANALYSIS",
                                               server_default="DOCUMENT_ANALYSIS")
    analysis_date: Mapped[date | None] = mapped_column(Date)  # reference date for temporal validity

    status: Mapped[str] = mapped_column(String(20), default=AnalysisStatus.QUEUED.value, index=True)
    stage: Mapped[str | None] = mapped_column(String(40))  # fine-grained step inside the status
    progress_message: Mapped[str | None] = mapped_column(Text)
    error_code: Mapped[str | None] = mapped_column(String(40))
    error_message: Mapped[str | None] = mapped_column(Text)
    cancel_requested: Mapped[bool] = mapped_column(Boolean, default=False)

    # What the analysis ran with (spec §41): models, KB and catalog versions, prompts.
    llm_model: Mapped[str | None] = mapped_column(String(120))
    embedding_model: Mapped[str | None] = mapped_column(String(120))
    kb_fingerprint: Mapped[str | None] = mapped_column(String(64))
    catalog_info: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    prompts: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)
    parameters: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    summary: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    step_durations_ms: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)

    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, index=True)
    started_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    prepared_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    # Set when the user starts the requirement-by-requirement analysis (Phase 8).
    analysis_requested_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    analyzed_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    finished_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, onupdate=utcnow)

    documents: Mapped[list[AnalysisDocument]] = relationship(
        back_populates="analysis", cascade="all, delete-orphan", order_by="AnalysisDocument.position"
    )
    requirements: Mapped[list[AnalysisRequirement]] = relationship(
        back_populates="analysis", cascade="all, delete-orphan", order_by="AnalysisRequirement.rank"
    )
    findings: Mapped[list[Finding]] = relationship(
        back_populates="analysis", cascade="all, delete-orphan", order_by="Finding.position"
    )
    reports: Mapped[list[Report]] = relationship(
        back_populates="analysis", cascade="all, delete-orphan", order_by="Report.version.desc()"
    )


class AnalysisDocument(Base):
    __tablename__ = "analysis_documents"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    analysis_id: Mapped[str] = mapped_column(ForeignKey("analyses.id", ondelete="CASCADE"), index=True)
    document_id: Mapped[str] = mapped_column(ForeignKey("documents.id", ondelete="CASCADE"), unique=True)
    position: Mapped[int] = mapped_column(Integer, default=0)
    declared_type: Mapped[str | None] = mapped_column(String(40))
    declared_catalog_code: Mapped[str | None] = mapped_column(String(20))  # catalog document stated by the user
    # Deterministic checks at the analysis date: dates by role, anomalies, ambiguous tables (temporal.py).
    checks: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    # Classifier output: {document_type, confidence, rationale, topics:[{domain, quote, citation}],
    # rejected_topics, prompt, llm}. None until classified.
    classification: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    classification_status: Mapped[str] = mapped_column(String(20), default="pending")  # pending|done|failed|skipped

    analysis: Mapped[Analysis] = relationship(back_populates="documents")
    document: Mapped[CompanyDocument] = relationship(back_populates="link")

    @property
    def effective_type(self) -> str | None:
        """Declared type, else the catalog type of the declared/proposed catalog document, else the proposed type."""
        cls = self.classification or {}
        return self.declared_type or (cls.get("catalog") or {}).get("doc_type") or cls.get("document_type")

    @property
    def catalog_code(self) -> str | None:
        """Catalog document code: declared by the user, else proposed by the classifier."""
        return self.declared_catalog_code or ((self.classification or {}).get("catalog") or {}).get("code")


class AnalysisRequirement(Base):
    __tablename__ = "analysis_requirements"
    __table_args__ = (UniqueConstraint("analysis_id", "requirement_pk", name="uq_analysis_requirement"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    analysis_id: Mapped[str] = mapped_column(ForeignKey("analyses.id", ondelete="CASCADE"), index=True)
    # Not a foreign key: the history must survive catalog changes (text hash kept for traceability).
    requirement_pk: Mapped[str] = mapped_column(String(36))
    requirement_id: Mapped[str] = mapped_column(String(40))
    variant: Mapped[str] = mapped_column(String(20), default="")
    title: Mapped[str] = mapped_column(String(200))
    requirement_text_sha256: Mapped[str] = mapped_column(String(64))
    rank: Mapped[int] = mapped_column(Integer)
    score: Mapped[float] = mapped_column(Float)  # best cosine similarity with a document chunk
    domain_match: Mapped[bool] = mapped_column(Boolean, default=False)
    candidate: Mapped[bool] = mapped_column(Boolean, default=False)  # proposed by discovery
    selected: Mapped[bool] = mapped_column(Boolean, default=False)  # will be analysed
    selection_origin: Mapped[str] = mapped_column(String(10), default="auto")  # auto | human
    reasons: Mapped[list[str]] = mapped_column(JSON, default=list)
    matches: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)  # best document passages
    # Document map: catalog documents expected for this requirement, and whether an analysed document is one.
    catalog_documents: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)
    catalog_primary: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, onupdate=utcnow)

    analysis: Mapped[Analysis] = relationship(back_populates="requirements")


class Finding(Base):
    """Structured assessment of one requirement (spec §21, §27).

    `llm_status` is what the model answered; `status` is the final assessment, decided by the
    deterministic Requirements Engine (Phase 9) from the verified element coverage.
    A requirement whose analysis failed is stored with outcome "failed", status
    NON_DETERMINABILE and the error: it is never silently skipped.
    """

    __tablename__ = "findings"
    __table_args__ = (UniqueConstraint("analysis_id", "analysis_requirement_id", name="uq_finding_requirement"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    analysis_id: Mapped[str] = mapped_column(ForeignKey("analyses.id", ondelete="CASCADE"), index=True)
    analysis_requirement_id: Mapped[int] = mapped_column(Integer)
    position: Mapped[int] = mapped_column(Integer)
    requirement_pk: Mapped[str] = mapped_column(String(36))
    requirement_id: Mapped[str] = mapped_column(String(40), index=True)
    variant: Mapped[str] = mapped_column(String(20), default="")
    title: Mapped[str] = mapped_column(String(200))
    requirement_text: Mapped[str] = mapped_column(Text)  # the text actually assessed
    requirement_text_sha256: Mapped[str] = mapped_column(String(64))
    elements_source: Mapped[str] = mapped_column(String(20))  # validated | draft | none (derived by the model)

    outcome: Mapped[str] = mapped_column(String(10), default="ok")  # ok | failed
    status: Mapped[str] = mapped_column(String(20), index=True)
    llm_status: Mapped[str | None] = mapped_column(String(20))
    confidence: Mapped[float | None] = mapped_column(Float)  # operational confidence after the engine caps
    llm_confidence: Mapped[float | None] = mapped_column(Float)
    confidence_label: Mapped[str | None] = mapped_column(String(10))  # alta | media | bassa
    # Relation of the document(s) with the requirement: PRIMARIO | SECONDARIO | CORRELATO | FUORI_AMBITO
    relation: Mapped[str | None] = mapped_column(String(20), index=True)
    recommendations: Mapped[list[str]] = mapped_column(JSON, default=list)  # implementation hints, not obligations
    # Checks behind the verdict: temporal, approval/authority, evidence kinds, anomalies, expected documents.
    checks: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    # Requirements Engine decision: version, engine/final status, coverage, rules applied, caps, elements.
    engine: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    summary: Mapped[str | None] = mapped_column(Text)
    reason: Mapped[str | None] = mapped_column(Text)
    # [{name, status FOUND|PARTIAL|MISSING, evidence_refs, note, catalog_element_id, grounded}]
    elements: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)
    corrective_actions: Mapped[list[str]] = mapped_column(JSON, default=list)
    suggested_text: Mapped[str | None] = mapped_column(Text)
    needs_human_review: Mapped[bool] = mapped_column(Boolean, default=True)
    review_reasons: Mapped[list[str]] = mapped_column(JSON, default=list)
    # Output checks: dropped citations, unknown references, possible invented data …
    validation_issues: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)
    retrieval_trace_id: Mapped[int | None] = mapped_column(Integer)
    retrieval: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)  # scores / sources summary
    prompt: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    llm: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    error_code: Mapped[str | None] = mapped_column(String(40))
    error_message: Mapped[str | None] = mapped_column(Text)
    # Human review (spec §30): the person keeps the final decision.
    review_status: Mapped[str] = mapped_column(String(12), default="pending")  # pending | confirmed | overridden
    reviewed_status: Mapped[str | None] = mapped_column(String(20))  # set when overridden
    review_note: Mapped[str | None] = mapped_column(Text)
    reviewed_by: Mapped[str | None] = mapped_column(String(60))
    reviewed_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)

    analysis: Mapped[Analysis] = relationship(back_populates="findings")

    @property
    def effective_status(self) -> str:
        """Human decision when overridden, otherwise the Requirements Engine status."""
        return self.reviewed_status if self.review_status == "overridden" and self.reviewed_status else self.status
    evidences: Mapped[list[Evidence]] = relationship(
        back_populates="finding", cascade="all, delete-orphan", order_by="Evidence.position"
    )


class Evidence(Base):
    """A cited passage (spec §23): company evidence (document chunk) or regulatory evidence (KB chunk).

    `quote` is what the model cited (checked verbatim against `source_text`); `citation` is the
    locator computed by the application from the chunk, never written by the model.
    """

    __tablename__ = "evidences"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    finding_id: Mapped[str] = mapped_column(ForeignKey("findings.id", ondelete="CASCADE"), index=True)
    position: Mapped[int] = mapped_column(Integer)
    kind: Mapped[str] = mapped_column(String(12))  # company | regulatory
    ref: Mapped[str] = mapped_column(String(8))  # E1 / S1 as shown to the model
    document_id: Mapped[str] = mapped_column(String(64))  # company document id | KB document_id
    document_title: Mapped[str] = mapped_column(String(300))
    document_version: Mapped[str | None] = mapped_column(String(40))
    version_id: Mapped[str | None] = mapped_column(String(36))
    chunk_id: Mapped[str] = mapped_column(String(36))
    citation: Mapped[str] = mapped_column(String(300))
    quote: Mapped[str] = mapped_column(Text)
    grounded: Mapped[bool] = mapped_column(Boolean)
    score: Mapped[float | None] = mapped_column(Float)
    evidence_kind: Mapped[str | None] = mapped_column(String(15))  # diretta | indiretta | dichiarazione
    ambiguous: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")  # from an ambiguous table

    finding: Mapped[Finding] = relationship(back_populates="evidences")


class Report(Base):
    """Versioned snapshot of an analysis report (spec §31). Files live in data/reports/."""

    __tablename__ = "reports"
    __table_args__ = (UniqueConstraint("analysis_id", "version", name="uq_report_version"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    analysis_id: Mapped[str] = mapped_column(ForeignKey("analyses.id", ondelete="CASCADE"), index=True)
    version: Mapped[int] = mapped_column(Integer)
    generator_version: Mapped[str] = mapped_column(String(20))
    reason: Mapped[str] = mapped_column(String(40))  # analysis_completed | human_review | manual
    content: Mapped[dict[str, Any]] = mapped_column(JSON)
    html_filename: Mapped[str] = mapped_column(String(120))
    csv_filename: Mapped[str] = mapped_column(String(120))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)

    analysis: Mapped[Analysis] = relationship(back_populates="reports")
