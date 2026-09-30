"""ORM models. Every model module is imported here so Alembic autogenerate sees it.

Tables are introduced by the phase that needs them (each with its own migration):
Phase 3: knowledge_documents, knowledge_versions, audit_events.
Phase 4: vector_indexes, kb_chunks, embedding_cache.
"""

from app.models.audit import AuditEvent
from app.models.index import EmbeddingCacheEntry, KnowledgeChunk, VectorIndex
from app.models.knowledge import KnowledgeDocument, KnowledgeVersion

__all__ = ["AuditEvent", "EmbeddingCacheEntry", "KnowledgeChunk", "KnowledgeDocument", "KnowledgeVersion",
           "VectorIndex"]
