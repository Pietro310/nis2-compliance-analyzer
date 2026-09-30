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
    DOC_UPLOADED = "DOC_UPLOADED"
    DOC_UPLOAD_REJECTED = "DOC_UPLOAD_REJECTED"
    DOC_PARSED = "DOC_PARSED"
    DOC_PARSE_FAILED = "DOC_PARSE_FAILED"
    DOC_CLASSIFIED = "DOC_CLASSIFIED"
    DOC_CLASSIFICATION_FAILED = "DOC_CLASSIFICATION_FAILED"
    DOC_FILE_DELETED = "DOC_FILE_DELETED"
    ANALYSIS_CREATED = "ANALYSIS_CREATED"
    ANALYSIS_STARTED = "ANALYSIS_STARTED"
    ANALYSIS_CANDIDATES_DISCOVERED = "ANALYSIS_CANDIDATES_DISCOVERED"
    ANALYSIS_PREPARED = "ANALYSIS_PREPARED"
    ANALYSIS_FAILED = "ANALYSIS_FAILED"
    ANALYSIS_CANCELLED = "ANALYSIS_CANCELLED"
    ANALYSIS_SELECTION_UPDATED = "ANALYSIS_SELECTION_UPDATED"
    ANALYSIS_DELETED = "ANALYSIS_DELETED"
    ANALYSIS_REQUIREMENTS_STARTED = "ANALYSIS_REQUIREMENTS_STARTED"
    REQUIREMENT_ANALYZED = "REQUIREMENT_ANALYZED"
    REQUIREMENT_ANALYSIS_FAILED = "REQUIREMENT_ANALYSIS_FAILED"
    ANALYSIS_ANALYZED = "ANALYSIS_ANALYZED"
    FINDING_REVIEWED = "FINDING_REVIEWED"
    REPORT_GENERATED = "REPORT_GENERATED"
    REPORT_FAILED = "REPORT_FAILED"


class VectorIndexStatus(StrEnum):
    BUILDING = "BUILDING"
    ACTIVE = "ACTIVE"
    RETIRED = "RETIRED"
    FAILED = "FAILED"


class AnalysisStatus(StrEnum):
    """Lifecycle of an analysis job (spec §37).

    Phase 7 runs QUEUED -> PARSING -> DISCOVERING -> PREPARED: the documents are parsed,
    structured, classified and the pertinent requirements are proposed. PREPARED waits for
    the user to confirm the requirement selection; requirement-by-requirement analysis
    (RETRIEVING <-> ANALYZING, one requirement at a time) then leads to ANALYZED (Phase 8);
    the Requirements Engine and the report (BUILDING_REPORT -> COMPLETED) follow (Phases 9-10).
    """

    QUEUED = "QUEUED"
    PARSING = "PARSING"
    DISCOVERING = "DISCOVERING"  # structure, classification, topics, candidate requirements
    PREPARED = "PREPARED"
    RETRIEVING = "RETRIEVING"
    ANALYZING = "ANALYZING"
    ANALYZED = "ANALYZED"  # findings stored, report not (yet) generated
    BUILDING_REPORT = "BUILDING_REPORT"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"

    @property
    def is_active(self) -> bool:
        return self in (AnalysisStatus.QUEUED, AnalysisStatus.PARSING, AnalysisStatus.DISCOVERING,
                        AnalysisStatus.RETRIEVING, AnalysisStatus.ANALYZING, AnalysisStatus.BUILDING_REPORT)


class DocumentStatus(StrEnum):
    """Processing state of an uploaded company document."""

    UPLOADED = "UPLOADED"
    PARSING = "PARSING"
    PARSED = "PARSED"
    OCR_REQUIRED = "OCR_REQUIRED"
    FAILED = "FAILED"


class CompanyDocumentType(StrEnum):
    """Kinds of company documents (declared by the user or proposed by the classifier)."""

    POLICY = "politica"
    PROCEDURE = "procedura"
    PLAN = "piano"
    REGISTER = "registro"
    WORK_INSTRUCTION = "istruzione_operativa"
    REPORT = "report_verbale"
    CONTRACT = "contratto_accordo"
    OTHER = "altro"


class AssessmentStatus(StrEnum):
    """Assessment of one requirement (spec §22). Never free text."""

    CONFORME = "CONFORME"
    PARZIALE = "PARZIALE"
    MANCANTE = "MANCANTE"
    NON_APPLICABILE = "NON_APPLICABILE"
    NON_DETERMINABILE = "NON_DETERMINABILE"


class ElementStatus(StrEnum):
    """Presence of a mandatory element in the company evidence (input of the Requirements Engine, spec §29)."""

    FOUND = "FOUND"
    PARTIAL = "PARTIAL"
    MISSING = "MISSING"
