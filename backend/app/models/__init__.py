"""ORM models. Every model module is imported here so Alembic autogenerate sees it.

Tables are introduced by the phase that needs them (each with its own migration):
Phase 3: knowledge_documents, knowledge_versions, audit_events.
"""

from app.models.audit import AuditEvent
from app.models.knowledge import KnowledgeDocument, KnowledgeVersion

__all__ = ["AuditEvent", "KnowledgeDocument", "KnowledgeVersion"]
