"""Company document upload, parsing and evidence chunking (spec §18, §19, §20).

Upload rules are the same as for the Knowledge Base: the format is detected from the
content (extension, MIME type, size and minimal structure must agree), encrypted /
macro-enabled / legacy files are rejected, the file is stored under a UUID name and
the client filename is kept only as sanitised display metadata.

Company documents never enter the Knowledge Base or its vector index.
"""

from __future__ import annotations

import hashlib
import logging
import time
import uuid
from typing import Any, BinaryIO

from sqlalchemy import delete
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.errors import AppError, ErrorCode, UnsupportedFileError
from app.models.analysis import CompanyDocument, DocumentChunk
from app.models.enums import AuditEventType, DocumentStatus
from app.models.knowledge import utcnow
from app.services.analysis.structure import analyse_structure
from app.services.audit import record_event
from app.services.embeddings.base import EmbeddingProvider
from app.services.knowledge.storage import FileStorage
from app.services.parsers.detection import detect_file, mime_allowed
from app.services.parsers.models import DocumentContent, ExtractionStatus
from app.services.parsers.registry import ParserRegistry
from app.services.rag.chunker import CHUNKER_VERSION, Chunker, ChunkerConfig
from app.services.rag.indexer import _pack, _unpack

logger = logging.getLogger(__name__)


def processed_key(document_id: str) -> str:
    return f"doc-{document_id}"


def upload_document(
    session: Session, storage: FileStorage, stream: BinaryIO, filename: str | None, mime_type: str | None
) -> CompanyDocument:
    received = storage.receive(stream, filename, mime_type)
    try:
        detected = detect_file(received.temp_path, received.filename)
        if not mime_allowed(detected.format, mime_type):
            raise UnsupportedFileError(
                f"Il tipo MIME dichiarato ({mime_type}) non è coerente con un file {detected.format.value.upper()}."
            )
    except AppError as exc:
        record_event(session, AuditEventType.DOC_UPLOAD_REJECTED, entity_type="upload",
                     entity_id=received.checksum_sha256[:16],
                     details={"filename": received.filename, "error_code": str(exc.code), "message": exc.message})
        session.commit()
        storage.discard(received)
        raise
    except BaseException:
        storage.discard(received)
        raise

    doc_id = str(uuid.uuid4())
    stored = f"{doc_id}{detected.extension}"
    try:
        doc = CompanyDocument(
            id=doc_id, filename=received.filename, stored_filename=stored, file_format=detected.format.value,
            mime_type=received.mime_type, size_bytes=received.size_bytes, checksum_sha256=received.checksum_sha256,
            status=DocumentStatus.UPLOADED.value, warnings=[],
        )
        session.add(doc)
        session.flush()
        storage.store_upload(received, stored)
        record_event(session, AuditEventType.DOC_UPLOADED, entity_type="document", entity_id=doc_id,
                     details={"filename": doc.filename, "format": doc.file_format, "mime_type": doc.mime_type,
                              "size_bytes": doc.size_bytes, "checksum_sha256": doc.checksum_sha256})
        session.commit()
    except BaseException:
        session.rollback()
        storage.discard(received)
        storage.delete_upload(stored)
        raise
    return doc


def parse_document(
    session: Session, storage: FileStorage, registry: ParserRegistry, settings: Settings, doc: CompanyDocument
) -> DocumentContent | None:
    """Parse + structure analysis. Returns the content when usable, None otherwise (state stored on `doc`)."""
    doc.status = DocumentStatus.PARSING.value
    doc.status_message = doc.error_code = None
    session.commit()
    started = time.perf_counter()
    if not doc.stored_filename:
        return _parse_failed(session, doc, ErrorCode.PARSING_FAILED, "Il file originale non è più disponibile.",
                             started)
    try:
        content = registry.parse(storage.upload_path(doc.stored_filename), filename=doc.filename)
    except AppError as exc:
        return _parse_failed(session, doc, exc.code, exc.message, started)
    except Exception as exc:  # noqa: BLE001 - recorded as FAILED, trace logged
        logger.exception("Unexpected parsing error for document %s", doc.id)
        return _parse_failed(session, doc, ErrorCode.PARSING_FAILED, f"Errore inatteso: {type(exc).__name__}",
                             started)

    storage.delete_processed(doc.processed_filename)
    doc.processed_filename = storage.write_processed(processed_key(doc.id), content)
    doc.parser_name = content.metadata.parser
    doc.parser_version = content.metadata.parser_version
    doc.detected_title = (content.metadata.title or "")[:300] or None
    doc.page_count = content.metadata.page_count
    doc.block_count = len(content.blocks)
    doc.section_count = len(content.sections)
    doc.table_count = len(content.tables)
    doc.warnings = content.warnings
    doc.parsed_at = utcnow()
    doc.structure = analyse_structure(content, chars_per_token=settings.chars_per_token)
    usable = content.is_usable
    if content.status is ExtractionStatus.OCR_REQUIRED:
        doc.status = DocumentStatus.OCR_REQUIRED.value
        doc.error_code = ErrorCode.OCR_REQUIRED.value
        doc.status_message = "Documento senza testo estraibile (scansione): serve l'OCR. Non può essere analizzato."
    elif not usable:
        doc.status = DocumentStatus.FAILED.value
        doc.error_code = ErrorCode.PARSING_FAILED.value
        doc.status_message = "Nessun contenuto testuale estratto dal documento."
    else:
        doc.status = DocumentStatus.PARSED.value
        doc.status_message = ("Estrazione parziale: alcune parti non sono leggibili (vedi avvisi)."
                              if content.status is ExtractionStatus.PARTIAL else None)
    record_event(session, AuditEventType.DOC_PARSED if usable else AuditEventType.DOC_PARSE_FAILED,
                 entity_type="document", entity_id=doc.id, details={
                     "filename": doc.filename, "status": doc.status, "extraction_status": content.status.value,
                     "parser": doc.parser_name, "parser_version": doc.parser_version,
                     "checksum_sha256": doc.checksum_sha256, "blocks": doc.block_count,
                     "sections": doc.section_count, "warnings": len(content.warnings),
                     "duration_ms": round((time.perf_counter() - started) * 1000)})
    session.commit()
    return content if usable else None


def _parse_failed(session: Session, doc: CompanyDocument, code: ErrorCode, message: str, started: float) -> None:
    doc.status = DocumentStatus.FAILED.value
    doc.error_code = code.value
    doc.status_message = message
    record_event(session, AuditEventType.DOC_PARSE_FAILED, entity_type="document", entity_id=doc.id,
                 details={"filename": doc.filename, "error_code": code.value, "message": message,
                          "duration_ms": round((time.perf_counter() - started) * 1000)})
    session.commit()
    logger.warning("Parsing failed for company document %s: %s %s", doc.id, code, message)
    return None


def chunk_and_embed(
    session: Session, settings: Settings, embedder: EmbeddingProvider, doc: CompanyDocument, content: DocumentContent
) -> list[DocumentChunk]:
    """Split into evidence chunks (structure-aware) and embed them. Replaces previous chunks."""
    chunker = Chunker(ChunkerConfig(
        target_tokens=settings.analysis_chunk_target_tokens, overlap_tokens=settings.analysis_chunk_overlap_tokens,
        max_tokens=settings.analysis_chunk_max_tokens, chars_per_token=settings.chars_per_token,
    ))
    title = doc.detected_title or doc.filename
    chunks = chunker.chunk(content, version_id=doc.id, source_title=title, source_version="documento aziendale")
    vectors = embedder.embed_documents([c.embed_text for c in chunks]) if chunks else []
    session.execute(delete(DocumentChunk).where(DocumentChunk.document_id == doc.id))
    rows: list[DocumentChunk] = []
    for c, v in zip(chunks, vectors, strict=True):
        location: dict[str, Any] = {k: getattr(c, k) for k in (
            "page_start", "page_end", "sheet", "row_start", "row_end", "cell_range") if getattr(c, k) is not None}
        location["block_ids"] = c.block_ids
        rows.append(DocumentChunk(
            id=c.chunk_id, document_id=doc.id, chunk_index=c.chunk_index, text=c.text,
            context_header=c.context_header, citation=c.citation[:300], section_path=c.section_path,
            location=location, token_estimate=c.token_estimate,
            text_sha256=hashlib.sha256(c.embed_text.encode()).hexdigest(),
            embedding_model=embedder.model_name, embedding=_pack(v),
        ))
    session.add_all(rows)
    doc.chunk_count = len(rows)
    doc.chunker_version = CHUNKER_VERSION
    session.commit()
    return rows


def chunk_vector(chunk: DocumentChunk) -> list[float]:
    return _unpack(chunk.embedding)
