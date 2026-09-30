"""Knowledge Base administration: business rules for sources and versions.

Rules (spec §6, §7, §19, §46, §47):
* a file is accepted only after content-based validation (format, MIME,
  size, structure; encrypted / macro / legacy files rejected);
* the same file (SHA-256) can exist only once in the whole Knowledge Base;
  a re-upload is rejected with a pointer to the existing source/version;
* a new file of an existing source is a new *version*; it becomes current
  only after successful processing, the previous version stays available
  in the history (never silently mixed: one current version per source);
* deactivating a source keeps it (and its history) but excludes it from use;
* deletion removes files and records; the audit trail keeps what happened.
"""

from __future__ import annotations

import hashlib
import logging
import re
import uuid
from datetime import date
from typing import BinaryIO

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.errors import (
    AppError,
    ConflictError,
    DuplicateDocumentError,
    InvalidStateError,
    NotFoundError,
    UnsupportedFileError,
)
from app.models.enums import AuditEventType, AuthorityLevel, KnowledgeStatus
from app.models.index import KnowledgeChunk, VectorIndex
from app.models.knowledge import KnowledgeDocument, KnowledgeVersion, utcnow
from app.repositories.knowledge import KnowledgeRepository
from app.schemas.knowledge import (
    AuditEventOut,
    ChunkOut,
    ChunksPage,
    ExtractedBlock,
    ExtractedContent,
    ExtractedSection,
    IndexStatusOut,
    KnowledgeSourceCreate,
    KnowledgeSourceDetail,
    KnowledgeSourceOut,
    KnowledgeSourceUpdate,
    KnowledgeStats,
    KnowledgeVersionOut,
    KnowledgeVersionUpdate,
    VersionMetadata,
)
from app.services.audit import list_events, record_event
from app.services.jobs import JobRunner
from app.services.knowledge.pipeline import KnowledgeParsePipeline
from app.services.knowledge.storage import FileStorage, ReceivedFile
from app.services.parsers.detection import DetectedFile, detect_file, mime_allowed
from app.services.rag.indexer import KnowledgeIndexer
from app.services.rag.keyword_index import KeywordIndex

logger = logging.getLogger(__name__)

PROCESSED_STATES = {KnowledgeStatus.PARSED.value, KnowledgeStatus.INDEXED.value}
REPARSABLE_STATES = {
    KnowledgeStatus.UPLOADED.value, KnowledgeStatus.PARSED.value, KnowledgeStatus.INDEXED.value,
    KnowledgeStatus.FAILED.value, KnowledgeStatus.OCR_REQUIRED.value,
}
BUSY_STATES = {KnowledgeStatus.UPLOADED.value, KnowledgeStatus.PARSING.value, KnowledgeStatus.INDEXING.value}
# Document fields mirrored in the vector payload.
PAYLOAD_FIELDS = {"title", "issuer", "source_type", "document_type", "authority_level", "entity_types", "sectors",
                  "tags", "human_validated"}
PENDING_STATES = [KnowledgeStatus.UPLOADED.value, KnowledgeStatus.PARSING.value]


def _fingerprint(parts: list[str]) -> str | None:
    return hashlib.sha256("\n".join(sorted(parts)).encode()).hexdigest()[:16] if parts else None


def kb_readiness(session: Session) -> tuple[int, str | None]:
    """Number of usable reference sources and the Knowledge Base fingerprint (as in /kb/stats)."""
    usable = [d for d in KnowledgeRepository(session).list_documents() if KnowledgeBaseService._is_usable(d)]
    parts = [f"{d.document_id}|{v.version}|{v.checksum_sha256}" for d in usable if (v := d.current_version)]
    return len(usable), _fingerprint(parts)


def derive_document_id(filename: str) -> str:
    stem = filename.rsplit(".", 1)[0]
    slug = re.sub(r"[^A-Z0-9]+", "-", stem.upper()).strip("-")
    return (slug or "DOC")[:56]


class KnowledgeBaseService:
    def __init__(
        self,
        session: Session,
        settings: Settings,
        storage: FileStorage,
        runner: JobRunner,
        pipeline: KnowledgeParsePipeline,
        indexer: KnowledgeIndexer,
        index_runner: JobRunner,
    ) -> None:
        self.session = session
        self.repo = KnowledgeRepository(session)
        self.settings = settings
        self.storage = storage
        self.runner = runner
        self.pipeline = pipeline
        self.indexer = indexer
        self.index_runner = index_runner

    # ================================================================ queries
    def list_sources(self, active: bool | None = None) -> list[KnowledgeSourceOut]:
        return [self._source_out(d) for d in self.repo.list_documents(active)]

    def get_source(self, document_id: str) -> KnowledgeSourceDetail:
        doc = self._require_document(document_id)
        base = self._source_out(doc)
        return KnowledgeSourceDetail(**base.model_dump(), versions=[self._version_out(v) for v in doc.versions])

    def get_version(self, version_id: str) -> KnowledgeVersionOut:
        return self._version_out(self._require_version(version_id))

    def source_events(self, document_id: str, limit: int = 100) -> list[AuditEventOut]:
        doc = self._require_document(document_id)
        ids = [doc.document_id, *[v.id for v in doc.versions]]
        return [AuditEventOut.model_validate(e) for e in list_events(self.session, entity_ids=ids, limit=limit)]

    def stats(self) -> KnowledgeStats:
        docs = self.repo.list_documents()
        by_status: dict[str, int] = {}
        usable = attention = blocks = chunks = 0
        fingerprint_parts: list[str] = []
        last_update = None
        for d in docs:
            status = self._effective_status(d)
            by_status[status.value] = by_status.get(status.value, 0) + 1
            if status in (KnowledgeStatus.FAILED, KnowledgeStatus.OCR_REQUIRED):
                attention += 1
            cur = d.current_version
            if self._is_usable(d):
                assert cur is not None
                usable += 1
                blocks += cur.block_count or 0
                chunks += cur.chunk_count or 0
                fingerprint_parts.append(f"{d.document_id}|{cur.version}|{cur.checksum_sha256}")
            for ts in (d.updated_at, *(v.updated_at for v in d.versions)):
                if ts and (last_update is None or ts > last_update):
                    last_update = ts
        fingerprint = _fingerprint(fingerprint_parts)
        return KnowledgeStats(
            sources_total=len(docs),
            sources_active=sum(1 for d in docs if d.active),
            sources_by_status=by_status,
            sources_usable=usable,
            sources_needing_attention=attention,
            total_blocks=blocks,
            total_chunks=chunks,
            kb_fingerprint=fingerprint,
            last_update=last_update,
        )

    def extracted_content(
        self, version_id: str, *, offset: int = 0, limit: int = 100, block_type: str | None = None
    ) -> ExtractedContent:
        version = self._require_version(version_id)
        if not version.processed_filename:
            raise InvalidStateError("Il contenuto estratto non è ancora disponibile per questa versione.")
        content = self.storage.read_processed(version.processed_filename)
        blocks = [b for b in content.blocks if block_type is None or b.type.value == block_type]
        page = blocks[offset : offset + limit]
        return ExtractedContent(
            version_id=version.id,
            extraction_status=content.status.value,
            warnings=content.warnings,
            metadata=content.metadata.model_dump(mode="json", exclude={"extra"}) | {"extra": content.metadata.extra},
            sections=[
                ExtractedSection(id=s.id, title=s.title, number=s.number, level=s.level, path=s.path,
                                 location=s.location.label())
                for s in content.sections
            ],
            blocks=[
                ExtractedBlock(
                    id=b.id, type=b.type.value, text=b.text, level=b.level, number=b.number,
                    identifiers=b.identifiers, location=b.location.label(),
                    location_detail=b.location.model_dump(mode="json", exclude_none=True, exclude={"section_path"}),
                    section_path=b.location.section_path,
                )
                for b in page
            ],
            total_blocks=len(blocks),
            offset=offset,
            limit=limit,
        )

    # ============================================================== commands
    def create_source(
        self, meta: KnowledgeSourceCreate, stream: BinaryIO, filename: str | None, mime_type: str | None
    ) -> KnowledgeSourceDetail:
        if meta.document_id and self.repo.document_id_exists(meta.document_id):
            raise ConflictError(
                f"Esiste già una fonte con ID '{meta.document_id}'. Per un file aggiornato caricare una nuova "
                "versione della fonte esistente.",
                details={"document_id": meta.document_id},
            )
        received, detected = self._receive_and_validate(stream, filename, mime_type)
        try:
            document_id = meta.document_id or self._unique_document_id(derive_document_id(received.filename))
            doc = KnowledgeDocument(
                document_id=document_id,
                title=meta.title.strip(),
                issuer=(meta.issuer or "").strip() or None,
                source_type=meta.source_type.value,
                document_type=meta.document_type,
                authority_level=meta.authority_level.value,
                entity_types=[e.value for e in meta.entity_types],
                sectors=meta.sectors,
                tags=meta.tags,
                description=meta.description,
                human_validated=meta.human_validated,
                index_exclusions=meta.index_exclusions,
                active=True,
            )
            self.session.add(doc)
            self.session.flush()
            version = self._new_version(doc, meta, received, detected)
            record_event(self.session, AuditEventType.KB_SOURCE_UPLOADED, entity_type="knowledge_document",
                         entity_id=doc.document_id, details=self._upload_details(doc, version))
            self.session.commit()
        except BaseException:
            self.session.rollback()
            self.storage.discard(received)
            raise
        self._schedule_parse(version.id)
        return self.get_source(doc.document_id)

    def add_version(
        self, document_id: str, meta: VersionMetadata, stream: BinaryIO, filename: str | None, mime_type: str | None
    ) -> KnowledgeSourceDetail:
        doc = self._require_document(document_id)
        if any(v.version == meta.version for v in doc.versions):
            raise ConflictError(f"La versione '{meta.version}' esiste già per la fonte {document_id}.",
                                details={"document_id": document_id, "version": meta.version})
        received, detected = self._receive_and_validate(stream, filename, mime_type)
        try:
            version = self._new_version(doc, meta, received, detected)
            record_event(self.session, AuditEventType.KB_VERSION_UPLOADED, entity_type="knowledge_document",
                         entity_id=doc.document_id, details=self._upload_details(doc, version))
            self.session.commit()
        except BaseException:
            self.session.rollback()
            self.storage.discard(received)
            raise
        self._schedule_parse(version.id)
        return self.get_source(doc.document_id)

    def update_source(self, document_id: str, patch: KnowledgeSourceUpdate) -> KnowledgeSourceDetail:
        doc = self._require_document(document_id)
        changes = patch.model_dump(exclude_unset=True)
        active = changes.pop("active", None)
        diff: dict[str, dict[str, object]] = {}
        for field, value in changes.items():
            if value is None and field in ("title", "source_type", "document_type", "authority_level",
                                           "entity_types", "sectors", "tags", "index_exclusions",
                                           "human_validated"):
                continue  # these cannot be cleared to null
            if isinstance(value, list):
                value = [getattr(v, "value", v) for v in value]
            value = getattr(value, "value", value)
            old = getattr(doc, field)
            if old != value:
                diff[field] = {"from": old, "to": value}
                setattr(doc, field, value)
        if diff:
            doc.updated_at = utcnow()
            record_event(self.session, AuditEventType.KB_SOURCE_UPDATED, entity_type="knowledge_document",
                         entity_id=doc.document_id, details={"changes": diff})
        active_changed = active is not None and active != doc.active
        if active_changed:
            doc.active = active
            doc.updated_at = utcnow()
            record_event(
                self.session,
                AuditEventType.KB_SOURCE_ENABLED if active else AuditEventType.KB_SOURCE_DISABLED,
                entity_type="knowledge_document", entity_id=doc.document_id, details={},
            )
        if active_changed or PAYLOAD_FIELDS & diff.keys():
            try:  # vectors must never disagree with the metadata: sync first, commit after
                self.indexer.sync_document_payload(self.session, doc)
            except BaseException:
                self.session.rollback()
                raise
        self.session.commit()
        return self.get_source(document_id)

    def update_version(self, version_id: str, patch: KnowledgeVersionUpdate) -> KnowledgeVersionOut:
        version = self._require_version(version_id)
        changes = patch.model_dump(exclude_unset=True)
        if "version" in changes:
            if not changes["version"]:
                changes.pop("version")
            elif any(v.version == changes["version"] and v.id != version.id for v in version.document.versions):
                raise ConflictError(f"La versione '{changes['version']}' esiste già per questa fonte.")
        merged_eff = changes.get("effective_date", version.effective_date)
        merged_exp = changes.get("expiration_date", version.expiration_date)
        if merged_eff and merged_exp and merged_exp <= merged_eff:
            raise ConflictError("La data di scadenza deve essere successiva alla data di efficacia.")
        diff = {}
        for field, value in changes.items():
            old = getattr(version, field)
            if old != value:
                diff[field] = {"from": str(old) if old is not None else None,
                               "to": str(value) if value is not None else None}
                setattr(version, field, value)
        if diff:
            record_event(self.session, AuditEventType.KB_VERSION_UPDATED, entity_type="knowledge_version",
                         entity_id=version.id,
                         details={"document_id": version.document.document_id, "changes": diff})
            try:
                self.indexer.sync_version_payload(self.session, version)
            except BaseException:
                self.session.rollback()
                raise
        self.session.commit()
        return self._version_out(version)

    def reparse(self, version_id: str) -> KnowledgeVersionOut:
        version = self._require_version(version_id)
        if version.status not in REPARSABLE_STATES:
            raise InvalidStateError(f"Impossibile rielaborare una versione in stato {version.status}.")
        version.status = KnowledgeStatus.UPLOADED.value
        version.status_message = "In coda per la rielaborazione."
        version.error_code = None
        self.session.commit()
        self._schedule_parse(version.id)
        return self._version_out(version)

    def delete_source(self, document_id: str) -> None:
        doc = self._require_document(document_id)
        files = [(v.stored_filename, v.processed_filename) for v in doc.versions]
        details = {
            "title": doc.title,
            "versions": [{"version": v.version, "checksum_sha256": v.checksum_sha256, "filename": v.filename}
                         for v in doc.versions],
        }
        # Vectors first: if Qdrant is unreachable nothing is deleted (no orphan vectors).
        self.indexer.remove_document(document_id)
        if KeywordIndex.available(self.session):
            KeywordIndex.delete_versions(self.session, [v.id for v in doc.versions])
        self.session.delete(doc)
        record_event(self.session, AuditEventType.KB_SOURCE_DELETED, entity_type="knowledge_document",
                     entity_id=document_id, details=details)
        self.session.commit()
        for stored, processed in files:
            self.storage.delete_kb_file(stored)
            self.storage.delete_processed(processed)

    def index_source(self, document_id: str) -> KnowledgeSourceDetail:
        """(Re)index the latest processed version of a source."""
        doc = self._require_document(document_id)
        if any(v.status in BUSY_STATES for v in doc.versions):
            raise InvalidStateError("La fonte ha già un'elaborazione in corso.")
        candidate = next((v for v in doc.versions if v.processed_filename
                          and v.status in (KnowledgeStatus.PARSED.value, KnowledgeStatus.INDEXED.value,
                                           KnowledgeStatus.FAILED.value)), None)
        if candidate is None:
            raise InvalidStateError("Nessuna versione elaborata da indicizzare.")
        state = self.indexer.state(self.session)
        if state.stale:
            raise InvalidStateError(state.stale_reason or "Indice da ricostruire.")
        candidate.status = KnowledgeStatus.INDEXING.value
        candidate.status_message = "In coda per l'indicizzazione."
        self.session.commit()
        self.index_runner.submit(f"kb-index:{candidate.id}", self.indexer.index_version, candidate.id)
        self.session.expire_all()
        return self.get_source(document_id)

    def rebuild_index(self) -> IndexStatusOut:
        state = self.indexer.state(self.session)
        if state.building is not None:
            raise InvalidStateError("Una ricostruzione dell'indice è già in corso.")
        if self.repo.versions_in_states(sorted(BUSY_STATES)):
            raise InvalidStateError("Attendere il termine delle elaborazioni in corso prima di ricostruire l'indice.")
        index_id = self.indexer.begin_rebuild(self.session)  # visible as BUILDING before we return
        self.index_runner.submit("kb-rebuild", self._rebuild_job, index_id)
        self.session.expire_all()
        return self.index_status()

    def _rebuild_job(self, index_id: int) -> None:
        try:
            self.indexer.rebuild(index_id)
        except AppError as exc:  # recorded in the index registry and audit trail
            logger.warning("Rebuild failed: %s", exc.message)

    def index_status(self) -> IndexStatusOut:
        state = self.indexer.state(self.session)
        info = None
        try:
            info = self.indexer.collection_info()
        except AppError as exc:
            qdrant_error = exc.message
        else:
            qdrant_error = None
        last_failed = self.session.scalars(
            select(VectorIndex).where(VectorIndex.alias == state.alias, VectorIndex.status == "FAILED")
            .order_by(VectorIndex.id.desc())
        ).first()
        return IndexStatusOut(
            alias=state.alias,
            configured_embedding_model=state.configured_model,
            active=self._index_out(state.active),
            building=self._index_out(state.building),
            last_failed=self._index_out(last_failed),
            stale=state.stale,
            stale_reason=state.stale_reason,
            outdated_reason=state.outdated_reason,
            points_count=info.points_count if info and info.exists else 0,
            collection_exists=bool(info and info.exists),
            qdrant_error=qdrant_error,
        )

    def chunks(self, version_id: str, *, offset: int = 0, limit: int = 50) -> ChunksPage:
        self._require_version(version_id)
        total = self.session.scalar(
            select(func.count()).select_from(KnowledgeChunk).where(KnowledgeChunk.version_id == version_id)) or 0
        rows = self.session.scalars(
            select(KnowledgeChunk).where(KnowledgeChunk.version_id == version_id)
            .order_by(KnowledgeChunk.chunk_index).offset(offset).limit(limit))
        return ChunksPage(
            version_id=version_id, total=total, offset=offset, limit=limit,
            chunks=[ChunkOut(
                chunk_id=c.id, chunk_index=c.chunk_index, text=c.text, context_header=c.context_header,
                token_estimate=c.token_estimate, text_sha256=c.text_sha256, citation=c.payload.get("citation", ""),
                section_path=c.payload.get("section_path", []), requirement_id=c.payload.get("requirement_id"),
                requirement_family=c.payload.get("requirement_family"),
                identifiers=c.payload.get("identifiers", []), chunker_version=c.chunker_version,
                overlap_note=None,
            ) for c in rows],
        )

    @staticmethod
    def _index_out(index: VectorIndex | None) -> dict[str, object] | None:
        if index is None:
            return None
        return {
            "collection_name": index.collection_name, "index_version": index.index_version,
            "embedding_model": index.embedding_model, "embedding_dimension": index.embedding_dimension,
            "distance": index.distance, "chunker_version": index.chunker_version, "status": index.status,
            "status_message": index.status_message, "chunk_count": index.chunk_count,
            "created_at": index.created_at, "activated_at": index.activated_at,
        }

    def resume_pending(self) -> int:
        """Re-queue work interrupted by a restart (the in-process queue is not durable)."""
        pending = self.repo.versions_in_states([*PENDING_STATES, KnowledgeStatus.INDEXING.value])
        for v in pending:
            if v.status == KnowledgeStatus.INDEXING.value and v.processed_filename:
                self.index_runner.submit(f"kb-index:{v.id}", self.indexer.index_version, v.id)
            else:
                self._schedule_parse(v.id)
        if pending:
            logger.info("Re-queued %d pending Knowledge Base versions", len(pending))
        return len(pending)

    # =============================================================== helpers
    def _receive_and_validate(
        self, stream: BinaryIO, filename: str | None, mime_type: str | None
    ) -> tuple[ReceivedFile, DetectedFile]:
        received = self.storage.receive(stream, filename, mime_type)
        try:
            detected = detect_file(received.temp_path, received.filename)
            if not mime_allowed(detected.format, mime_type):
                raise UnsupportedFileError(
                    f"Il tipo MIME dichiarato ({mime_type}) non è coerente con un file {detected.format.value.upper()}."
                )
            existing = self.repo.find_version_by_checksum(received.checksum_sha256)
            if existing is not None:
                record_event(self.session, AuditEventType.KB_DUPLICATE_REJECTED, entity_type="upload",
                             entity_id=received.checksum_sha256[:16],
                             details={"filename": received.filename, "checksum_sha256": received.checksum_sha256,
                                      "existing_document_id": existing.document.document_id,
                                      "existing_version": existing.version})
                self.session.commit()
                raise DuplicateDocumentError(
                    f"Questo file è già presente nella Knowledge Base: fonte {existing.document.document_id}, "
                    f"versione {existing.version}.",
                    details={"document_id": existing.document.document_id, "version": existing.version,
                             "checksum_sha256": received.checksum_sha256},
                )
        except AppError as exc:
            if not isinstance(exc, DuplicateDocumentError):
                record_event(self.session, AuditEventType.KB_UPLOAD_REJECTED, entity_type="upload",
                             entity_id=received.checksum_sha256[:16],
                             details={"filename": received.filename, "error_code": str(exc.code),
                                      "message": exc.message})
                self.session.commit()
            self.storage.discard(received)
            raise
        except BaseException:
            self.storage.discard(received)
            raise
        return received, detected

    def _new_version(
        self, doc: KnowledgeDocument, meta: VersionMetadata, received: ReceivedFile, detected: DetectedFile
    ) -> KnowledgeVersion:
        version_id = str(uuid.uuid4())
        stored = f"{version_id}{detected.extension}"
        version = KnowledgeVersion(
            id=version_id,
            document_pk=doc.id,
            version=meta.version,
            is_current=False,
            filename=received.filename,
            stored_filename=stored,
            file_format=detected.format.value,
            mime_type=received.mime_type,
            size_bytes=received.size_bytes,
            checksum_sha256=received.checksum_sha256,
            publication_date=meta.publication_date,
            effective_date=meta.effective_date,
            expiration_date=meta.expiration_date,
            notes=meta.notes,
            status=KnowledgeStatus.UPLOADED.value,
            warnings=[],
        )
        self.session.add(version)
        self.session.flush()
        self.storage.store_kb_file(received, stored)
        return version

    def _schedule_parse(self, version_id: str) -> None:
        self.runner.submit(f"kb-parse:{version_id}", self.pipeline.run, version_id)
        # The job uses its own session: drop cached state so reads see its updates.
        self.session.expire_all()

    def _unique_document_id(self, base: str) -> str:
        candidate, n = base, 2
        while self.repo.document_id_exists(candidate):
            candidate = f"{base}-{n}"
            n += 1
        return candidate

    def _require_document(self, document_id: str) -> KnowledgeDocument:
        doc = self.repo.get_document(document_id)
        if doc is None:
            raise NotFoundError(f"Fonte '{document_id}' non trovata.")
        return doc

    def _require_version(self, version_id: str) -> KnowledgeVersion:
        v = self.repo.get_version(version_id)
        if v is None:
            raise NotFoundError("Versione non trovata.")
        return v

    @staticmethod
    def _upload_details(doc: KnowledgeDocument, v: KnowledgeVersion) -> dict[str, object]:
        return {"version_id": v.id, "version": v.version, "filename": v.filename, "format": v.file_format,
                "size_bytes": v.size_bytes, "checksum_sha256": v.checksum_sha256,
                "authority_level": doc.authority_level}

    @staticmethod
    def _is_usable(doc: KnowledgeDocument) -> bool:
        """Eligible as a reference source: active, processed current version in force,
        and — for internal sources — validated by a human."""
        cur = doc.current_version
        if not (doc.active and cur and cur.status == KnowledgeStatus.INDEXED.value and cur.in_force()):
            return False
        return doc.authority_level != AuthorityLevel.INTERNAL.value or doc.human_validated

    @staticmethod
    def _effective_status(doc: KnowledgeDocument) -> KnowledgeStatus:
        if not doc.active:
            return KnowledgeStatus.DISABLED
        latest = doc.latest_version
        return KnowledgeStatus(latest.status) if latest else KnowledgeStatus.UPLOADED

    @staticmethod
    def _version_out(v: KnowledgeVersion) -> KnowledgeVersionOut:
        data = {c: getattr(v, c) for c in KnowledgeVersionOut.model_fields if c != "in_force"}
        return KnowledgeVersionOut(**data, in_force=v.in_force())

    def _source_out(self, d: KnowledgeDocument) -> KnowledgeSourceOut:
        current, latest = d.current_version, d.latest_version
        notices: list[str] = []
        if not d.active:
            notices.append("Fonte disattivata: esclusa dalle analisi.")
        if current is None:
            notices.append("Nessuna versione indicizzata: fonte non ancora utilizzabile.")
        elif not current.in_force():
            today = date.today()
            if current.effective_date and current.effective_date > today:
                notices.append(f"Non ancora efficace (dal {current.effective_date.isoformat()}).")
            else:
                notices.append("Versione scaduta: esclusa dalle analisi.")
        if latest and current and latest.id != current.id and latest.status != KnowledgeStatus.INDEXED.value:
            notices.append(
                f"Nuova versione {latest.version} in stato {latest.status}: resta in uso la versione {current.version}."
            )
        if d.authority_level == AuthorityLevel.INTERNAL.value and not d.human_validated:
            notices.append("Fonte interna non ancora validata: non può essere usata come riferimento normativo.")
        return KnowledgeSourceOut(
            document_id=d.document_id,
            title=d.title,
            issuer=d.issuer,
            source_type=d.source_type,
            document_type=d.document_type,
            authority_level=d.authority_level,
            entity_types=d.entity_types,
            sectors=d.sectors,
            tags=d.tags,
            description=d.description,
            active=d.active,
            human_validated=d.human_validated,
            index_exclusions=d.index_exclusions,
            created_at=d.created_at,
            updated_at=d.updated_at,
            status=self._effective_status(d),
            current_version=self._version_out(current) if current else None,
            latest_version=self._version_out(latest) if latest else None,
            version_count=len(d.versions),
            notices=notices,
        )
