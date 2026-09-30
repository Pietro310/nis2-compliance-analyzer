"""Knowledge Base metadata: logical sources and their file versions.

A `KnowledgeDocument` is a logical source with a stable `document_id`
(e.g. ACN-DET-ALL1-MISURE-IMPORTANTI). Each uploaded file is a
`KnowledgeVersion`. At most one version per document is *current*: the one
used for retrieval. A new version becomes current only after it has been
processed successfully, so a failed upload never removes a working source.
"""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime

from sqlalchemy import (
    JSON,
    Boolean,
    Date,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base, UTCDateTime
from app.models.enums import KnowledgeStatus


def _uuid() -> str:
    return str(uuid.uuid4())


def utcnow() -> datetime:
    return datetime.now(UTC)


class KnowledgeDocument(Base):
    __tablename__ = "knowledge_documents"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    document_id: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    title: Mapped[str] = mapped_column(String(300))
    issuer: Mapped[str | None] = mapped_column(String(120))
    source_type: Mapped[str] = mapped_column(String(40))
    document_type: Mapped[str] = mapped_column(String(60))
    authority_level: Mapped[str] = mapped_column(String(30), index=True)
    entity_types: Mapped[list[str]] = mapped_column(JSON, default=list)
    sectors: Mapped[list[str]] = mapped_column(JSON, default=list)
    tags: Mapped[list[str]] = mapped_column(JSON, default=list)
    description: Mapped[str | None] = mapped_column(Text)
    active: Mapped[bool] = mapped_column(Boolean, default=True, index=True)
    # Internal sources (mappings, templates) must be confirmed by a human
    # before they can be relied upon (spec §17: automatic vs validated data).
    human_validated: Mapped[bool] = mapped_column(Boolean, default=False)
    # Sheet names / top-level section titles to leave out of the index.
    index_exclusions: Mapped[list[str]] = mapped_column(JSON, default=list)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, onupdate=utcnow)

    versions: Mapped[list[KnowledgeVersion]] = relationship(
        back_populates="document",
        cascade="all, delete-orphan",
        order_by="KnowledgeVersion.created_at.desc()",
    )

    @property
    def current_version(self) -> KnowledgeVersion | None:
        return next((v for v in self.versions if v.is_current), None)

    @property
    def latest_version(self) -> KnowledgeVersion | None:
        return max(self.versions, key=lambda v: v.created_at, default=None)


class KnowledgeVersion(Base):
    __tablename__ = "knowledge_versions"
    __table_args__ = (
        UniqueConstraint("document_pk", "version", name="uq_kv_document_version"),
        # One current version per document (partial unique index, SQLite + PostgreSQL).
        Index(
            "uq_kv_one_current",
            "document_pk",
            unique=True,
            sqlite_where=text("is_current = 1"),
            postgresql_where=text("is_current"),
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    document_pk: Mapped[str] = mapped_column(ForeignKey("knowledge_documents.id", ondelete="CASCADE"), index=True)
    version: Mapped[str] = mapped_column(String(40))
    is_current: Mapped[bool] = mapped_column(Boolean, default=False)

    # File (never trusted: stored under an internal name)
    filename: Mapped[str] = mapped_column(String(255))  # sanitised original name, display only
    stored_filename: Mapped[str] = mapped_column(String(80), unique=True)
    file_format: Mapped[str] = mapped_column(String(10))
    mime_type: Mapped[str | None] = mapped_column(String(120))
    size_bytes: Mapped[int] = mapped_column(Integer)
    checksum_sha256: Mapped[str] = mapped_column(String(64), unique=True, index=True)

    # Validity. publication_date may be partial ("2026-04") because official
    # documents often state only the month; effective/expiration are exact dates.
    publication_date: Mapped[str | None] = mapped_column(String(10))
    effective_date: Mapped[date | None] = mapped_column(Date)
    expiration_date: Mapped[date | None] = mapped_column(Date)
    notes: Mapped[str | None] = mapped_column(Text)

    # Pipeline
    status: Mapped[str] = mapped_column(String(20), default=KnowledgeStatus.UPLOADED.value, index=True)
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
    chunk_count: Mapped[int | None] = mapped_column(Integer)
    chunker_version: Mapped[str | None] = mapped_column(String(20))
    # Index the vectors of this version live in (None = not in the vector index).
    vector_index_id: Mapped[int | None] = mapped_column(Integer)

    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)  # ingested_at
    parsed_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    indexed_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, onupdate=utcnow)

    document: Mapped[KnowledgeDocument] = relationship(back_populates="versions")

    def in_force(self, today: date | None = None) -> bool:
        today = today or date.today()
        if self.effective_date and self.effective_date > today:
            return False
        return not (self.expiration_date and self.expiration_date <= today)
