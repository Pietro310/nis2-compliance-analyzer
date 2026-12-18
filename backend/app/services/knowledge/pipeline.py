"""Knowledge Base ingestion pipeline (spec §10).

    UPLOADED -> PARSING -> PARSED            (this module)
                        -> OCR_REQUIRED      (scanned PDF: nothing extracted, user informed)
                        -> FAILED            (error code + message stored, full trace in log)
    PARSED   -> INDEXING -> INDEXED          (app.services.rag.indexer, chained via `on_parsed`)

Each step persists its state before and after running, so a failure is
always visible on the version and recorded in the audit trail.

Promotion to *current* version happens only after successful indexing
(see KnowledgeIndexer): until then the previous current version stays in use.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from typing import Any

from sqlalchemy.orm import Session

from app.core.errors import AppError, ErrorCode
from app.models.enums import AuditEventType, KnowledgeStatus
from app.models.knowledge import KnowledgeVersion, utcnow
from app.services.audit import record_event
from app.services.knowledge.storage import FileStorage
from app.services.parsers.models import ExtractionStatus
from app.services.parsers.registry import ParserRegistry

logger = logging.getLogger(__name__)

SessionFactory = Callable[[], Session]


class KnowledgeParsePipeline:
    def __init__(
        self,
        session_factory: SessionFactory,
        storage: FileStorage,
        registry: ParserRegistry,
        on_parsed: Callable[[str], None] | None = None,
    ) -> None:
        self._sessions = session_factory
        self._storage = storage
        self._registry = registry
        self._on_parsed = on_parsed  # e.g. schedule indexing

    def run(self, version_id: str) -> None:
        with self._sessions() as session:
            version = session.get(KnowledgeVersion, version_id)
            if version is None:
                logger.warning("Parse job for unknown version %s ignored", version_id)
                return
            document_id = version.document.document_id
            version.status = KnowledgeStatus.PARSING.value
            version.status_message = None
            version.error_code = None
            record_event(session, AuditEventType.KB_PARSE_STARTED, entity_type="knowledge_version",
                         entity_id=version_id, details={"document_id": document_id, "version": version.version})
            session.commit()
            path = self._storage.kb_path(version.stored_filename)
            filename = version.filename

        started = time.perf_counter()
        try:
            content = self._registry.parse(path, filename=filename)
        except AppError as exc:
            self._fail(version_id, exc.code, exc.message, started)
            return
        except Exception as exc:  # noqa: BLE001 - recorded as FAILED, trace logged
            logger.exception("Unexpected parsing error for version %s", version_id)
            self._fail(version_id, ErrorCode.PARSING_FAILED, f"Errore inatteso: {type(exc).__name__}", started)
            return

        processed = self._storage.write_processed(version_id, content)
        duration_ms = round((time.perf_counter() - started) * 1000)
        with self._sessions() as session:
            version = session.get(KnowledgeVersion, version_id)
            if version is None:  # deleted while parsing
                self._storage.delete_processed(processed)
                return
            previous = version.processed_filename
            version.processed_filename = processed
            if previous and previous != processed:
                self._storage.delete_processed(previous)
            version.parser_name = content.metadata.parser
            version.parser_version = content.metadata.parser_version
            version.detected_title = (content.metadata.title or "")[:300] or None
            version.page_count = content.metadata.page_count
            version.block_count = len(content.blocks)
            version.section_count = len(content.sections)
            version.table_count = len(content.tables)
            version.warnings = content.warnings
            version.parsed_at = utcnow()
            if content.status is ExtractionStatus.OCR_REQUIRED:
                version.status = KnowledgeStatus.OCR_REQUIRED.value
                version.error_code = ErrorCode.OCR_REQUIRED.value
                version.status_message = (
                    "Documento senza testo estraibile (scansione): serve l'OCR. Non verrà usato come fonte."
                )
            else:
                version.status = KnowledgeStatus.PARSED.value
                version.status_message = (
                    "Estrazione parziale: alcune pagine non sono leggibili (vedi avvisi)."
                    if content.status is ExtractionStatus.PARTIAL
                    else None
                )
            details: dict[str, Any] = {
                "document_id": version.document.document_id,
                "version": version.version,
                "status": version.status,
                "extraction_status": content.status.value,
                "parser": content.metadata.parser,
                "parser_version": content.metadata.parser_version,
                "checksum_sha256": version.checksum_sha256,
                "blocks": version.block_count,
                "sections": version.section_count,
                "warnings": len(content.warnings),
                "duration_ms": duration_ms,
            }
            record_event(session, AuditEventType.KB_PARSE_COMPLETED, entity_type="knowledge_version",
                         entity_id=version_id, details=details)
            parsed = version.status == KnowledgeStatus.PARSED.value
            session.commit()
        if parsed and self._on_parsed is not None:
            self._on_parsed(version_id)

    # ------------------------------------------------------------------ helpers
    def _fail(self, version_id: str, code: ErrorCode, message: str, started: float) -> None:
        with self._sessions() as session:
            version = session.get(KnowledgeVersion, version_id)
            if version is None:
                return
            version.status = KnowledgeStatus.FAILED.value
            version.error_code = code.value
            version.status_message = message
            record_event(
                session, AuditEventType.KB_PARSE_FAILED, entity_type="knowledge_version", entity_id=version_id,
                details={"document_id": version.document.document_id, "version": version.version,
                         "error_code": code.value, "message": message,
                         "duration_ms": round((time.perf_counter() - started) * 1000)},
            )
            session.commit()
        logger.warning("Parsing failed for version %s: %s %s", version_id, code, message)
