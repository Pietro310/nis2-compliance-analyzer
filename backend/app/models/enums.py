"""Controlled vocabularies shared by ORM models, API schemas and the frontend.

Stored as plain strings in the database (no native DB enums) so that adding a
value never requires a schema migration and the schema stays portable to PostgreSQL.
"""

from __future__ import annotations

from enum import StrEnum


class KnowledgeStatus(StrEnum):
    """Pipeline state of a Knowledge Base source version (spec §10)."""

    UPLOADED = "UPLOADED"
    PARSING = "PARSING"
    PARSED = "PARSED"
    INDEXING = "INDEXING"
    INDEXED = "INDEXED"
    FAILED = "FAILED"
    OCR_REQUIRED = "OCR_REQUIRED"
    # Not stored: reported by the API when the source is deactivated (active=false).
    DISABLED = "DISABLED"


class SourceType(StrEnum):
    """What kind of source a Knowledge Base document is."""

    LEGISLATION = "legislation"  # laws, decrees, EU directives
    AUTHORITY_ACT = "authority_act"  # determinations / acts of the competent authority
    TECHNICAL_SPECIFICATION = "technical_specification"  # measures, specifications, annexes
    GUIDELINE = "guideline"
    FAQ = "faq"
    STANDARD = "standard"
    TEMPLATE = "template"
    INTERNAL_MAPPING = "internal_mapping"
    OTHER = "other"


class AuthorityLevel(StrEnum):
    """How much a source can be relied upon as a regulatory reference.

    Used by retrieval to rank sources (spec §7: prefer the most authoritative).
    """

    AUTHORITATIVE = "authoritative"  # legally binding text
    OFFICIAL = "official"  # official publication, not the binding text itself
    INTERNAL = "internal"  # internal mapping/template: valid only once human-validated
    REFERENCE = "reference"  # background material

    @property
    def rank(self) -> int:
        return {"authoritative": 4, "official": 3, "internal": 2, "reference": 1}[self.value]


class EntityType(StrEnum):
    """NIS2 entity categories a source applies to."""

    ESSENZIALE = "essenziale"
    IMPORTANTE = "importante"


class AuditEventType(StrEnum):
    KB_SOURCE_UPLOADED = "KB_SOURCE_UPLOADED"
    KB_VERSION_UPLOADED = "KB_VERSION_UPLOADED"
    KB_DUPLICATE_REJECTED = "KB_DUPLICATE_REJECTED"
    KB_UPLOAD_REJECTED = "KB_UPLOAD_REJECTED"
    KB_PARSE_STARTED = "KB_PARSE_STARTED"
    KB_PARSE_COMPLETED = "KB_PARSE_COMPLETED"
    KB_PARSE_FAILED = "KB_PARSE_FAILED"
    KB_VERSION_PROMOTED = "KB_VERSION_PROMOTED"
    KB_SOURCE_UPDATED = "KB_SOURCE_UPDATED"
    KB_VERSION_UPDATED = "KB_VERSION_UPDATED"
    KB_SOURCE_DISABLED = "KB_SOURCE_DISABLED"
    KB_SOURCE_ENABLED = "KB_SOURCE_ENABLED"
    KB_SOURCE_DELETED = "KB_SOURCE_DELETED"
    KB_INDEX_STARTED = "KB_INDEX_STARTED"
    KB_INDEX_COMPLETED = "KB_INDEX_COMPLETED"
    KB_INDEX_FAILED = "KB_INDEX_FAILED"
    KB_REBUILD_STARTED = "KB_REBUILD_STARTED"
    KB_REBUILD_COMPLETED = "KB_REBUILD_COMPLETED"
    KB_REBUILD_FAILED = "KB_REBUILD_FAILED"
    REQ_CATALOG_IMPORTED = "REQ_CATALOG_IMPORTED"
    REQ_ELEMENTS_PROPOSED = "REQ_ELEMENTS_PROPOSED"
    REQ_ELEMENTS_PROPOSAL_FAILED = "REQ_ELEMENTS_PROPOSAL_FAILED"
    REQ_UPDATED = "REQ_UPDATED"
    REQ_VALIDATED = "REQ_VALIDATED"


class VectorIndexStatus(StrEnum):
    BUILDING = "BUILDING"
    ACTIVE = "ACTIVE"
    RETIRED = "RETIRED"
    FAILED = "FAILED"
