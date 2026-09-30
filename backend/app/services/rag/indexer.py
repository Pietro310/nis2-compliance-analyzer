"""Knowledge Base indexing: chunks -> embeddings -> Qdrant (spec §10-§14, §45).

    PARSED -> INDEXING -> INDEXED   (then the version is promoted to "current")
                       -> FAILED    (error code + message; the previous current version stays in use)

Rules
* Only the CURRENT version of each source lives in Qdrant. When a new version
  is promoted, the vectors of the previous one are removed (its chunks stay in
  SQLite for traceability).
* Vectors from different embedding models are never mixed. Every physical
  collection is registered in `vector_indexes` with its model and MEASURED
  dimension. If EMBEDDING_MODEL changes, the active index is STALE: new
  versions wait (status PARSED) until "Rebuild Knowledge Base Index" builds a
  new collection side by side and swaps the alias atomically (all-or-nothing).
* Embeddings are cached by (model, SHA-256 of the embedded text): unchanged
  chunks are never re-embedded (re-index, rebuild with the same model).
"""

from __future__ import annotations

import logging
import time
from array import array
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.errors import AppError, ErrorCode, InvalidStateError
from app.models.enums import AuditEventType, AuthorityLevel, KnowledgeStatus, VectorIndexStatus
from app.models.index import EmbeddingCacheEntry, KnowledgeChunk, VectorIndex
from app.models.knowledge import KnowledgeDocument, KnowledgeVersion, utcnow
from app.services.audit import record_event
from app.services.embeddings.base import EmbeddingProvider
from app.services.knowledge.storage import FileStorage
from app.services.rag.chunker import CHUNKER_VERSION, Chunk, Chunker, ChunkerConfig
from app.services.rag.keyword_index import KeywordIndex
from app.services.rag.vector_store import CollectionInfo, VectorPoint, VectorStore

logger = logging.getLogger(__name__)

SessionFactory = Callable[[], Session]
ALL_ENTITY_TYPES = ["essenziale", "importante"]


# --------------------------------------------------------------------- helpers
def _pack(vector: list[float]) -> bytes:
    return array("f", vector).tobytes()


def _unpack(data: bytes) -> list[float]:
    arr = array("f")
    arr.frombytes(data)
    return arr.tolist()


def _iso(d: date | None) -> str | None:
    return d.isoformat() if d else None


def document_payload(doc: KnowledgeDocument) -> dict[str, Any]:
    """Source-level payload fields (re-synced to Qdrant when metadata change)."""
    authority = AuthorityLevel(doc.authority_level)
    entity_types = list(doc.entity_types) or list(ALL_ENTITY_TYPES)
    return {
        "document_id": doc.document_id,
        "document_title": doc.title,
        "issuer": doc.issuer,
        "source_type": doc.source_type,
        "document_type": doc.document_type,
        "authority_level": authority.value,
        "authority_rank": authority.rank,
        "active": doc.active,
        # Internal sources count as a normative reference only once validated (spec §17).
        "usable_as_reference": authority is not AuthorityLevel.INTERNAL or doc.human_validated,
        "entity_types": entity_types,
        "applicability": entity_types,
        "sectors": list(doc.sectors),
        "tags": list(doc.tags),
    }


def version_payload(v: KnowledgeVersion) -> dict[str, Any]:
    return {
        "version_id": v.id,
        "document_version": v.version,
        "publication_date": v.publication_date,
        "effective_date": _iso(v.effective_date),
        "expiration_date": _iso(v.expiration_date),
        "source_checksum": v.checksum_sha256,
    }


def chunk_payload(chunk: Chunk) -> dict[str, Any]:
    path = chunk.section_path
    return {
        "chunk_id": chunk.chunk_id,
        "chunk_index": chunk.chunk_index,
        "text": chunk.text,
        "context_header": chunk.context_header,
        "citation": chunk.citation,
        "section": path[0] if path else None,
        "subsection": path[-1] if len(path) > 1 else None,
        "section_path": path,
        "page": chunk.page_start,
        "page_end": chunk.page_end,
        "sheet": chunk.sheet,
        "row_start": chunk.row_start,
        "row_end": chunk.row_end,
        "cell_range": chunk.cell_range,
        "requirement_id": chunk.requirement_id,
        "requirement_family": chunk.requirement_family,
        "identifiers": chunk.identifiers,
        "block_ids": chunk.block_ids,
        "token_estimate": chunk.token_estimate,
        "checksum": chunk.text_sha256,
    }


@dataclass
class PreparedVersion:
    version_id: str
    chunks: list[Chunk]
    points: list[VectorPoint]
    cache_hits: int = 0
    embedded: int = 0
    stats: dict[str, Any] = field(default_factory=dict)


@dataclass
class IndexState:
    alias: str
    configured_model: str
    active: VectorIndex | None
    building: VectorIndex | None
    # Blocking: the active index was built with another embedding model (vectors incompatible).
    stale: bool
    stale_reason: str | None
    # Non-blocking: same model, older chunker -> rebuild recommended to benefit from improvements.
    outdated_reason: str | None = None


# ------------------------------------------------------------------ indexer
class KnowledgeIndexer:
    def __init__(
        self,
        session_factory: SessionFactory,
        storage: FileStorage,
        embedder: EmbeddingProvider,
        vector_store: VectorStore,
        settings: Settings,
    ) -> None:
        self._sessions = session_factory
        self._storage = storage
        self._embedder = embedder
        self._store = vector_store
        self._settings = settings
        self.alias = settings.qdrant_collection
        self.chunker = Chunker(ChunkerConfig(
            target_tokens=settings.chunk_target_tokens,
            overlap_tokens=settings.chunk_overlap_tokens,
            max_tokens=settings.chunk_max_tokens,
            chars_per_token=settings.chars_per_token,
        ))

    # ============================================================ index state
    def collection_info(self) -> CollectionInfo:
        return self._store.collection_info(self.alias)

    def state(self, session: Session) -> IndexState:
        active = session.scalars(select(VectorIndex).where(
            VectorIndex.alias == self.alias, VectorIndex.status == VectorIndexStatus.ACTIVE.value)).first()
        building = session.scalars(select(VectorIndex).where(
            VectorIndex.alias == self.alias, VectorIndex.status == VectorIndexStatus.BUILDING.value)).first()
        model = self._embedder.model_name
        reason = outdated = None
        if active is not None and active.embedding_model != model:
            reason = (f"L'indice attivo è stato creato con '{active.embedding_model}', ma il modello configurato è "
                      f"'{model}'. Eseguire 'Ricostruisci indice'.")
        elif active is not None and active.chunker_version != CHUNKER_VERSION:
            outdated = (f"L'indice usa il chunker v{active.chunker_version}, è disponibile la v{CHUNKER_VERSION}: "
                        "ricostruzione consigliata (l'indice attuale resta valido).")
        return IndexState(self.alias, model, active, building, reason is not None, reason, outdated)

    def _new_index(self, session: Session) -> VectorIndex:
        """Create (not yet active) a new physical collection sized from the model's real output."""
        dim = self._embedder.dimension()
        last = session.scalar(select(func.max(VectorIndex.index_version)).where(VectorIndex.alias == self.alias))
        n = (last or 0) + 1
        name = f"{self.alias}__v{n}"
        self._store.drop_collection(name)  # leftover of an aborted build
        self._store.create_collection(name, dim, "Cosine")
        index = VectorIndex(
            alias=self.alias, collection_name=name, index_version=n, embedding_model=self._embedder.model_name,
            embedding_dimension=dim, distance="Cosine", chunker_version=CHUNKER_VERSION,
            status=VectorIndexStatus.BUILDING.value, chunk_count=0,
        )
        session.add(index)
        session.flush()
        return index

    def ensure_active_index(self, session: Session) -> VectorIndex:
        state = self.state(session)
        if state.active is not None:
            if state.stale:
                raise InvalidStateError(state.stale_reason or "Indice da ricostruire.")
            if self._store.resolve_alias(self.alias) != state.active.collection_name:
                raise InvalidStateError(
                    f"La collection Qdrant '{state.active.collection_name}' non è raggiungibile tramite l'alias "
                    f"'{self.alias}' (dati Qdrant rimossi?). Eseguire 'Ricostruisci indice'."
                )
            return state.active
        info = self._store.collection_info(self.alias)
        if info.exists and info.physical_name is None:
            raise InvalidStateError(
                f"Esiste una collection Qdrant chiamata '{self.alias}' non gestita dall'applicazione: "
                "rimuoverla o cambiare QDRANT_COLLECTION."
            )
        index = self._new_index(session)
        self._store.point_alias_to(self.alias, index.collection_name)
        index.status = VectorIndexStatus.ACTIVE.value
        index.activated_at = utcnow()
        session.commit()
        return index

    # ======================================================= prepare (pure-ish)
    def prepare(self, session: Session, version: KnowledgeVersion, index: VectorIndex) -> PreparedVersion:
        """Chunk + embed a version (no writes to Qdrant or to the version row)."""
        if not version.processed_filename:
            raise InvalidStateError("Contenuto estratto non disponibile: elaborare prima il documento.")
        doc = version.document
        content = self._storage.read_processed(version.processed_filename)
        chunks = self.chunker.chunk(content, version_id=version.id, source_title=doc.title,
                                    source_version=version.version, exclusions=doc.index_exclusions)
        vectors, hits = self._embed(session, [c.embed_text for c in chunks], [c.text_sha256 for c in chunks],
                                    index.embedding_model)
        base = {**document_payload(doc), **version_payload(version), "embedding_model": index.embedding_model,
                "index_version": index.index_version, "chunker_version": CHUNKER_VERSION}
        points = [VectorPoint(c.chunk_id, vec, {**base, **chunk_payload(c)}) for c, vec in zip(chunks, vectors,
                                                                                              strict=True)]
        return PreparedVersion(version.id, chunks, points, cache_hits=hits, embedded=len(chunks) - hits)

    def _embed(
        self, session: Session, texts: list[str], hashes: list[str], model: str
    ) -> tuple[list[list[float]], int]:
        if model != self._embedder.model_name:
            raise InvalidStateError("Il modello di embedding dell'indice non corrisponde a quello configurato.")
        cached: dict[str, list[float]] = {}
        unique = list(dict.fromkeys(hashes))
        for i in range(0, len(unique), 500):
            rows = session.scalars(select(EmbeddingCacheEntry).where(
                EmbeddingCacheEntry.model == model, EmbeddingCacheEntry.text_sha256.in_(unique[i:i + 500])))
            cached.update({r.text_sha256: _unpack(r.vector) for r in rows})
        missing = [(h, t) for h, t in dict(zip(hashes, texts, strict=True)).items() if h not in cached]
        if missing:
            new_vectors = self._embedder.embed_documents([t for _, t in missing])
            for (h, _), vec in zip(missing, new_vectors, strict=True):
                cached[h] = vec
                session.merge(EmbeddingCacheEntry(model=model, text_sha256=h, dimension=len(vec), vector=_pack(vec)))
            session.flush()
        missing_set = {h for h, _ in missing}
        hits = sum(1 for h in hashes if h not in missing_set)
        return [cached[h] for h in hashes], hits

    def _write_points(self, collection: str, prepared: PreparedVersion) -> None:
        batch = max(1, self._settings.index_upsert_batch)
        for i in range(0, len(prepared.points), batch):
            self._store.upsert(collection, prepared.points[i:i + batch])
        keep = {p.id for p in prepared.points}
        stale = [pid for pid in self._store.ids_where(collection, "version_id", prepared.version_id) if pid not in keep]
        self._store.delete_ids(collection, stale)

    @staticmethod
    def _store_chunks(session: Session, prepared: PreparedVersion, document_id: str) -> None:
        session.execute(delete(KnowledgeChunk).where(KnowledgeChunk.version_id == prepared.version_id))
        if KeywordIndex.available(session):  # lexical channel of the hybrid retrieval
            KeywordIndex.replace_version(session, prepared.version_id, [
                {"chunk_id": c.chunk_id, "header": c.context_header, "body": c.text, "identifiers": c.identifiers,
                 "requirement_id": c.requirement_id}
                for c in prepared.chunks
            ])
        for chunk, point in zip(prepared.chunks, prepared.points, strict=True):
            session.add(KnowledgeChunk(
                id=chunk.chunk_id, version_id=prepared.version_id, document_id=document_id,
                chunk_index=chunk.chunk_index, text=chunk.text, context_header=chunk.context_header,
                token_estimate=chunk.token_estimate, text_sha256=chunk.text_sha256, payload=point.payload,
                chunker_version=CHUNKER_VERSION,
            ))

    # ========================================================= index a version
    def index_version(self, version_id: str) -> None:
        """Background job: index one version into the active index, then promote it."""
        started = time.perf_counter()
        with self._sessions() as session:
            version = session.get(KnowledgeVersion, version_id)
            if version is None or not version.processed_filename:
                return
            state = self.state(session)
            if state.stale:
                version.status = KnowledgeStatus.PARSED.value
                version.status_message = f"In attesa di indicizzazione: {state.stale_reason}"
                session.commit()
                return
            document_id = version.document.document_id
            try:
                index = self.ensure_active_index(session)
                version.status = KnowledgeStatus.INDEXING.value
                version.status_message = None
                version.error_code = None
                record_event(session, AuditEventType.KB_INDEX_STARTED, entity_type="knowledge_version",
                             entity_id=version_id, details={"document_id": document_id, "version": version.version,
                                                            "collection": index.collection_name})
                session.commit()

                prepared = self.prepare(session, version, index)
                self._write_points(index.collection_name, prepared)
                self._store_chunks(session, prepared, document_id)
                version.status = KnowledgeStatus.INDEXED.value
                version.chunk_count = len(prepared.chunks)
                version.chunker_version = CHUNKER_VERSION
                version.vector_index_id = index.id
                version.indexed_at = utcnow()
                self._promote(session, version, index)
                index.chunk_count = self._store.count(index.collection_name)
                record_event(session, AuditEventType.KB_INDEX_COMPLETED, entity_type="knowledge_version",
                             entity_id=version_id, details={
                                 "document_id": document_id, "version": version.version, "chunks": len(prepared.chunks),
                                 "embedded": prepared.embedded, "cache_hits": prepared.cache_hits,
                                 "embedding_model": index.embedding_model, "dimension": index.embedding_dimension,
                                 "collection": index.collection_name, "chunker_version": CHUNKER_VERSION,
                                 "duration_ms": round((time.perf_counter() - started) * 1000)})
                session.commit()
                logger.info("Indexed %s v%s: %d chunks (%d embedded, %d cached)", document_id, version.version,
                            len(prepared.chunks), prepared.embedded, prepared.cache_hits)
            except AppError as exc:
                session.rollback()
                self._fail(version_id, exc.code, exc.message, started)
            except Exception as exc:  # noqa: BLE001 - recorded as FAILED, trace logged
                session.rollback()
                logger.exception("Unexpected indexing error for version %s", version_id)
                self._fail(version_id, ErrorCode.INDEXING_FAILED, f"Errore inatteso: {type(exc).__name__}", started)

    def _promote(self, session: Session, version: KnowledgeVersion, index: VectorIndex) -> None:
        if version.is_current:
            return
        previous = session.scalars(select(KnowledgeVersion).where(
            KnowledgeVersion.document_pk == version.document_pk, KnowledgeVersion.is_current.is_(True))).first()
        if previous is not None:
            self._store.delete_where(index.collection_name, "version_id", previous.id)
            previous.is_current = False
            previous.vector_index_id = None
            if previous.status == KnowledgeStatus.INDEXED.value:
                previous.status = KnowledgeStatus.PARSED.value
            previous.status_message = f"Sostituita dalla versione {version.version}: rimossa dall'indice."
            session.flush()  # respect the "one current version" unique index
        version.is_current = True
        record_event(session, AuditEventType.KB_VERSION_PROMOTED, entity_type="knowledge_version",
                     entity_id=version.id, details={"document_id": version.document.document_id,
                                                    "version": version.version,
                                                    "replaced_version": previous.version if previous else None})

    def _fail(self, version_id: str, code: ErrorCode, message: str, started: float) -> None:
        with self._sessions() as session:
            version = session.get(KnowledgeVersion, version_id)
            if version is None:
                return
            version.status = KnowledgeStatus.FAILED.value
            version.error_code = str(code)
            version.status_message = f"Indicizzazione non riuscita: {message}"
            record_event(session, AuditEventType.KB_INDEX_FAILED, entity_type="knowledge_version",
                         entity_id=version_id, details={"document_id": version.document.document_id,
                                                        "version": version.version, "error_code": str(code),
                                                        "message": message,
                                                        "duration_ms": round((time.perf_counter() - started) * 1000)})
            session.commit()
        logger.warning("Indexing failed for version %s: %s %s", version_id, code, message)

    # ====================================================== payload sync
    def sync_document_payload(self, session: Session, doc: KnowledgeDocument) -> None:
        """Propagate source metadata (active, authority, applicability, …) to its vectors and chunks."""
        payload = document_payload(doc)
        state = self.state(session)
        if state.active is not None and self._store.resolve_alias(self.alias):
            self._store.set_payload_where(self.alias, "document_id", doc.document_id, payload)
        for chunk in session.scalars(select(KnowledgeChunk).where(KnowledgeChunk.document_id == doc.document_id)):
            chunk.payload = {**chunk.payload, **payload}

    def sync_version_payload(self, session: Session, version: KnowledgeVersion) -> None:
        payload = version_payload(version)
        if version.vector_index_id is not None and self._store.resolve_alias(self.alias):
            self._store.set_payload_where(self.alias, "version_id", version.id, payload)
        for chunk in session.scalars(select(KnowledgeChunk).where(KnowledgeChunk.version_id == version.id)):
            chunk.payload = {**chunk.payload, **payload}

    def remove_document(self, document_id: str) -> None:
        if self._store.resolve_alias(self.alias):
            self._store.delete_where(self.alias, "document_id", document_id)

    # ============================================================= rebuild
    def rebuild_candidates(self, session: Session) -> list[KnowledgeVersion]:
        """Per source: the current version, or (none current yet) the latest processed one."""
        out: list[KnowledgeVersion] = []
        for doc in session.scalars(select(KnowledgeDocument)):
            cur = doc.current_version
            if cur is not None and cur.processed_filename:
                out.append(cur)
                continue
            latest = next((v for v in doc.versions if v.processed_filename
                           and v.status != KnowledgeStatus.OCR_REQUIRED.value), None)
            if latest is not None:
                out.append(latest)
        return out

    def begin_rebuild(self, session: Session) -> int:
        """Register the BUILDING index and create its collection (synchronous, fast), so that
        callers polling the index state see the rebuild immediately. Returns the index id."""
        old = self.state(session).active
        try:
            index = self._new_index(session)
            record_event(session, AuditEventType.KB_REBUILD_STARTED, entity_type="vector_index",
                         entity_id=index.collection_name, details={
                             "embedding_model": index.embedding_model, "dimension": index.embedding_dimension,
                             "replaces": old.collection_name if old else None})
            session.commit()
        except AppError as exc:
            session.rollback()
            record_event(session, AuditEventType.KB_REBUILD_FAILED, entity_type="vector_index",
                         entity_id=self.alias, details={"error_code": str(exc.code), "message": exc.message})
            session.commit()
            raise
        return index.id

    def rebuild(self, index_id: int | None = None) -> None:
        """Build the new collection with the configured model, swap the alias atomically,
        retire the old one. All-or-nothing: on any failure the old index stays in use."""
        started = time.perf_counter()
        with self._sessions() as session:
            if index_id is None:
                index_id = self.begin_rebuild(session)
            index = session.get(VectorIndex, index_id)
            assert index is not None and index.status == VectorIndexStatus.BUILDING.value
            old = self.state(session).active

            prepared: list[tuple[KnowledgeVersion, PreparedVersion]] = []
            try:
                for version in self.rebuild_candidates(session):
                    p = self.prepare(session, version, index)
                    self._write_points(index.collection_name, p)
                    prepared.append((version, p))
                session.commit()  # embedding cache entries

                self._store.point_alias_to(self.alias, index.collection_name)  # atomic switch
                now = utcnow()
                index.status = VectorIndexStatus.ACTIVE.value
                index.activated_at = now
                index.chunk_count = self._store.count(index.collection_name)
                if old is not None:
                    old.status = VectorIndexStatus.RETIRED.value
                    old.retired_at = now
                for version, p in prepared:
                    self._store_chunks(session, p, version.document.document_id)
                    version.status = KnowledgeStatus.INDEXED.value
                    version.status_message = None
                    version.error_code = None
                    version.chunk_count = len(p.chunks)
                    version.chunker_version = CHUNKER_VERSION
                    version.vector_index_id = index.id
                    version.indexed_at = now
                    if not version.is_current:
                        self._promote(session, version, index)
                record_event(session, AuditEventType.KB_REBUILD_COMPLETED, entity_type="vector_index",
                             entity_id=index.collection_name, details={
                                 "sources": len(prepared), "chunks": index.chunk_count,
                                 "embedded": sum(p.embedded for _, p in prepared),
                                 "cache_hits": sum(p.cache_hits for _, p in prepared),
                                 "embedding_model": index.embedding_model, "dimension": index.embedding_dimension,
                                 "retired": old.collection_name if old else None,
                                 "duration_ms": round((time.perf_counter() - started) * 1000)})
                session.commit()
                if old is not None:
                    self._store.drop_collection(old.collection_name)
                logger.info("Rebuilt index %s: %d sources, %d chunks", index.collection_name, len(prepared),
                            index.chunk_count)
            except Exception as exc:
                session.rollback()
                message = exc.message if isinstance(exc, AppError) else f"Errore inatteso: {type(exc).__name__}"
                if not isinstance(exc, AppError):
                    logger.exception("Rebuild failed")
                failed = session.get(VectorIndex, index.id)
                if failed is not None:
                    failed.status = VectorIndexStatus.FAILED.value
                    failed.status_message = message
                record_event(session, AuditEventType.KB_REBUILD_FAILED, entity_type="vector_index",
                             entity_id=index.collection_name, details={"message": message})
                session.commit()
                try:
                    self._store.drop_collection(index.collection_name)
                except AppError:
                    logger.warning("Could not drop failed collection %s", index.collection_name)
                raise
