"""Requirements Catalog (spec §17), versioned prompts (§40) and background jobs (§37).

A catalog requirement is ONE POINT of an ACN measure (e.g. GV.RR-02.4), or one
significant-incident type (IS-n): the granularity at which an obligation can be
verified in a company document. Measure-level context (description, category,
function) is stored on each point.

Data provenance is explicit (spec §17):
* text, applicability, citations  -> imported from the official sources (automatic, deterministic);
* mandatory_elements / expected_evidence -> each item carries `origin` ("ai" | "human");
  the set is `draft` until a human validates it (`validated`); if the source text
  changes after validation it becomes `needs_revalidation`;
* severity is never inferred: only a human can set it.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import JSON, Boolean, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base, UTCDateTime
from app.models.knowledge import utcnow


def _uuid() -> str:
    return str(uuid.uuid4())


class Requirement(Base):
    __tablename__ = "requirements"
    __table_args__ = (UniqueConstraint("requirement_id", "variant", name="uq_requirement_variant"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    requirement_id: Mapped[str] = mapped_column(String(40), index=True)  # GV.RR-02.4 | IS-2
    # "" when the same text applies to every listed entity type; otherwise the entity type
    # (e.g. IS-2 has different wording for essential and important entities).
    variant: Mapped[str] = mapped_column(String(20), default="")
    kind: Mapped[str] = mapped_column(String(30), index=True)  # security_measure | significant_incident
    measure_code: Mapped[str] = mapped_column(String(20), index=True)
    point: Mapped[int | None] = mapped_column(Integer)
    function_code: Mapped[str | None] = mapped_column(String(10), index=True)
    function_name: Mapped[str | None] = mapped_column(String(120))
    category_code: Mapped[str | None] = mapped_column(String(20), index=True)  # requirement family
    category_name: Mapped[str | None] = mapped_column(String(200))
    title: Mapped[str] = mapped_column(String(200))
    description: Mapped[str] = mapped_column(Text)  # the point's text (the obligation)
    measure_description: Mapped[str | None] = mapped_column(Text)  # outcome statement of the measure
    entity_types: Mapped[list[str]] = mapped_column(JSON, default=list)  # applicability
    sectors: Mapped[list[str]] = mapped_column(JSON, default=list)
    policy_domains: Mapped[list[str]] = mapped_column(JSON, default=list)

    # Provenance: authoritative citation (PDF annex) + structured origin (XLSX row).
    source_document_id: Mapped[str | None] = mapped_column(String(64), index=True)
    source_version_id: Mapped[str | None] = mapped_column(String(36))
    source_version: Mapped[str | None] = mapped_column(String(40))
    source_section: Mapped[str | None] = mapped_column(String(300))
    source_page: Mapped[int | None] = mapped_column(Integer)
    source_citation: Mapped[str | None] = mapped_column(String(300))
    source_chunk_id: Mapped[str | None] = mapped_column(String(36))  # indexed chunk: clickable citation
    structured_sources: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)
    source_text_sha256: Mapped[str] = mapped_column(String(64))

    # Elements (spec §17, §29): list of {id, name, description, evidence_quote, origin, created_at}
    mandatory_elements: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)
    expected_evidence: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)
    elements_status: Mapped[str] = mapped_column(String(30), default="none", index=True)
    elements_proposal: Mapped[dict[str, Any] | None] = mapped_column(JSON)  # model, prompt, rejected items…
    validated_by: Mapped[str | None] = mapped_column(String(60))
    validated_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    validation_note: Mapped[str | None] = mapped_column(Text)

    severity: Mapped[str | None] = mapped_column(String(20))  # human-set only
    active: Mapped[bool] = mapped_column(Boolean, default=True, index=True)
    status_note: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, onupdate=utcnow)


class PromptVersion(Base):
    """Every prompt text ever used, identified by (prompt_id, version, sha256)."""

    __tablename__ = "prompt_versions"
    __table_args__ = (UniqueConstraint("prompt_id", "version", "sha256", name="uq_prompt_version"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    prompt_id: Mapped[str] = mapped_column(String(80), index=True)
    version: Mapped[str] = mapped_column(String(20))
    sha256: Mapped[str] = mapped_column(String(64))
    content: Mapped[str] = mapped_column(Text)
    first_used_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class BackgroundJob(Base):
    __tablename__ = "background_jobs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    kind: Mapped[str] = mapped_column(String(60), index=True)
    status: Mapped[str] = mapped_column(String(20), index=True)  # QUEUED RUNNING COMPLETED FAILED CANCELLED
    total: Mapped[int] = mapped_column(Integer, default=0)
    done: Mapped[int] = mapped_column(Integer, default=0)
    failed: Mapped[int] = mapped_column(Integer, default=0)
    message: Mapped[str | None] = mapped_column(Text)
    params: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    result: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    cancel_requested: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    started_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    finished_at: Mapped[datetime | None] = mapped_column(UTCDateTime)


class CatalogDocument(Base):
    """Company document expected by the NIS2 document catalog (internal document map, NOT a normative source).

    Imported from the Knowledge Base source of type `document_catalog` (e.g. "Catalogo documenti NIS2"):
    each row is a document an organisation is expected to have (POL-01, GOV-05, …) with the requirement
    points it serves. Used to classify company documents and to decide which requirements a document is
    responsible for; never cited as regulatory evidence.
    """

    __tablename__ = "catalog_documents"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    code: Mapped[str] = mapped_column(String(20), unique=True, index=True)  # POL-01, GOV-05
    category: Mapped[str | None] = mapped_column(String(120))
    title: Mapped[str] = mapped_column(String(300))
    doc_type: Mapped[str | None] = mapped_column(String(60))  # Elenco, Politica, Procedura, …
    nature: Mapped[str | None] = mapped_column(String(30))  # Richiesto | Evidenza | Consigliato
    applicability: Mapped[str | None] = mapped_column(String(200))
    # Requirement ids in catalog format "GV.RR-02.1" (converted from "GV.RR-02/1").
    requirements_essenziale: Mapped[list[str]] = mapped_column(JSON, default=list)
    requirements_importante: Mapped[list[str]] = mapped_column(JSON, default=list)
    board_approval: Mapped[bool | None] = mapped_column(Boolean)
    review: Mapped[str | None] = mapped_column(Text)
    minimum_content: Mapped[str | None] = mapped_column(Text)
    notes: Mapped[str | None] = mapped_column(Text)
    source_document_id: Mapped[str] = mapped_column(String(64))
    source_version: Mapped[str | None] = mapped_column(String(40))
    imported_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)

    def requirements_for(self, entity_type: str) -> list[str]:
        return self.requirements_essenziale if entity_type == "essenziale" else self.requirements_importante
