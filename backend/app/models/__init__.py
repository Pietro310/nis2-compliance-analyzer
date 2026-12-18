"""ORM models. Every model module is imported here so Alembic autogenerate sees it.

Tables are introduced by the phase that needs them (each with its own migration):
Phase 3: knowledge_documents, knowledge_versions, audit_events.
Phase 4: vector_indexes, kb_chunks, embedding_cache.
Phase 5: retrieval_traces (+ SQLite FTS5 table kb_chunks_fts, created by migration only).
Phase 6: requirements, prompt_versions, background_jobs.
Phase 7: documents, document_chunks, analyses, analysis_documents, analysis_requirements.
Phase 8: findings, evidences.
Phase 10: reports (+ human review columns on findings).
Document map: catalog_documents (internal NIS2 document catalog).
"""

from app.models.analysis import (
    Analysis,
    AnalysisDocument,
    AnalysisRequirement,
    CompanyDocument,
    DocumentChunk,
    Evidence,
    Finding,
    Report,
)
from app.models.audit import AuditEvent
from app.models.index import EmbeddingCacheEntry, KnowledgeChunk, VectorIndex
from app.models.knowledge import KnowledgeDocument, KnowledgeVersion
from app.models.requirements import BackgroundJob, CatalogDocument, PromptVersion, Requirement
from app.models.retrieval import RetrievalTrace

__all__ = [
    "Analysis", "AnalysisDocument", "AnalysisRequirement", "AuditEvent", "CompanyDocument", "DocumentChunk",
    "Evidence", "Finding", "Report",
    "BackgroundJob", "CatalogDocument", "EmbeddingCacheEntry", "KnowledgeChunk", "KnowledgeDocument",
    "KnowledgeVersion", "PromptVersion", "Requirement", "RetrievalTrace", "VectorIndex",
]
