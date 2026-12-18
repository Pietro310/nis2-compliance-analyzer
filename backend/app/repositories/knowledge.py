"""Data access for Knowledge Base sources (queries only, no business rules)."""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.models.knowledge import KnowledgeDocument, KnowledgeVersion


class KnowledgeRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def list_documents(self, active: bool | None = None) -> list[KnowledgeDocument]:
        stmt = select(KnowledgeDocument).options(selectinload(KnowledgeDocument.versions))
        if active is not None:
            stmt = stmt.where(KnowledgeDocument.active.is_(active))
        return list(self.session.scalars(stmt.order_by(KnowledgeDocument.document_id)))

    def get_document(self, document_id: str) -> KnowledgeDocument | None:
        return self.session.scalars(
            select(KnowledgeDocument)
            .options(selectinload(KnowledgeDocument.versions))
            .where(KnowledgeDocument.document_id == document_id)
        ).first()

    def document_id_exists(self, document_id: str) -> bool:
        return self.session.scalar(
            select(KnowledgeDocument.id).where(KnowledgeDocument.document_id == document_id)
        ) is not None

    def get_version(self, version_id: str) -> KnowledgeVersion | None:
        return self.session.get(KnowledgeVersion, version_id)

    def find_version_by_checksum(self, checksum: str) -> KnowledgeVersion | None:
        return self.session.scalars(
            select(KnowledgeVersion).where(KnowledgeVersion.checksum_sha256 == checksum)
        ).first()

    def versions_in_states(self, states: list[str]) -> list[KnowledgeVersion]:
        return list(self.session.scalars(select(KnowledgeVersion).where(KnowledgeVersion.status.in_(states))))
