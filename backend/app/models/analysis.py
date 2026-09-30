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
from datetime import datetime
from typing import Any

from sqlalchemy import JSON, Boolean, Float, ForeignKey, Integer, LargeBinary, String, Text, UniqueConstraint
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
    finished_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, onupdate=utcnow)

    documents: Mapped[list[AnalysisDocument]] = relationship(
        back_populates="analysis", cascade="all, delete-orphan", order_by="AnalysisDocument.position"
    )
    requirements: Mapped[list[AnalysisRequirement]] = relationship(
        back_populates="analysis", cascade="all, delete-orphan", order_by="AnalysisRequirement.rank"
    )


class AnalysisDocument(Base):
    __tablename__ = "analysis_documents"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    analysis_id: Mapped[str] = mapped_column(ForeignKey("analyses.id", ondelete="CASCADE"), index=True)
    document_id: Mapped[str] = mapped_column(ForeignKey("documents.id", ondelete="CASCADE"), unique=True)
    position: Mapped[int] = mapped_column(Integer, default=0)
    declared_type: Mapped[str | None] = mapped_column(String(40))
    # Classifier output: {document_type, confidence, rationale, topics:[{domain, quote, citation}],
    # rejected_topics, prompt, llm}. None until classified.
    classification: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    classification_status: Mapped[str] = mapped_column(String(20), default="pending")  # pending|done|failed|skipped

    analysis: Mapped[Analysis] = relationship(back_populates="documents")
    document: Mapped[CompanyDocument] = relationship(back_populates="link")

    @property
    def effective_type(self) -> str | None:
        """The type declared by the user prevails over the proposed one."""
        return self.declared_type or (self.classification or {}).get("document_type")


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
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, onupdate=utcnow)

    analysis: Mapped[Analysis] = relationship(back_populates="requirements")
