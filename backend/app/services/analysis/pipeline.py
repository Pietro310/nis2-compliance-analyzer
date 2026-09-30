"""Analysis pipeline, Phase 7 part (spec §20, §37):

    QUEUED
      -> PARSING       parse every document, structure analysis / section detection
      -> DISCOVERING   evidence chunks + embeddings, document classification and topic
                       extraction (LLM, grounded), candidate requirement discovery
      -> PREPARED      waiting for the user to confirm the requirement selection
    (FAILED / CANCELLED at any step)

Requirement-by-requirement analysis (RETRIEVING -> ANALYZING -> BUILDING_REPORT ->
COMPLETED) continues from PREPARED in the next phases.

Runs on the analysis runner (one analysis at a time); LLM calls are additionally
serialised by MAX_CONCURRENT_LLM_JOBS. Each step persists its state, so progress
is visible to the polling UI and a failure is always recorded with its cause.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable

from sqlalchemy import delete
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.errors import AppError, ErrorCode
from app.models.analysis import Analysis, AnalysisRequirement
from app.models.enums import AnalysisStatus, AuditEventType
from app.models.knowledge import utcnow
from app.services.analysis.classification import DocumentClassifier, catalog_domains
from app.services.analysis.discovery import DISCOVERY_VERSION, CandidateDiscovery, ChunkRef
from app.services.analysis.documents import chunk_and_embed, chunk_vector, parse_document
from app.services.analysis.structure import STRUCTURE_VERSION, build_excerpt
from app.services.audit import record_event
from app.services.embeddings.base import EmbeddingProvider
from app.services.knowledge.service import kb_readiness
from app.services.knowledge.storage import FileStorage
from app.services.llm.base import LLMProvider
from app.services.llm.prompts import register_prompt
from app.services.parsers.models import DocumentContent
from app.services.parsers.registry import ParserRegistry
from app.services.rag.chunker import CHUNKER_VERSION

logger = logging.getLogger(__name__)


class Cancelled(Exception):
    pass


class AnalysisPipeline:
    def __init__(
        self,
        session_factory: Callable[[], Session],
        settings: Settings,
        storage: FileStorage,
        registry: ParserRegistry,
        embedder: EmbeddingProvider,
        llm: LLMProvider,
    ) -> None:
        self._sessions = session_factory
        self.settings = settings
        self.storage = storage
        self.registry = registry
        self.embedder = embedder
        self.llm = llm

    def run(self, analysis_id: str) -> None:
        with self._sessions() as session:
            analysis = session.get(Analysis, analysis_id)
            if analysis is None:
                logger.warning("Analysis %s no longer exists: job ignored", analysis_id)
                return
            if analysis.status != AnalysisStatus.QUEUED.value:
                logger.warning("Analysis %s is %s, not QUEUED: job ignored", analysis_id, analysis.status)
                return
            started = time.perf_counter()
            try:
                self._run(session, analysis)
            except Cancelled:
                session.rollback()
                self._finish(session, analysis, AnalysisStatus.CANCELLED, "Analisi annullata dall'utente.",
                             AuditEventType.ANALYSIS_CANCELLED, started)
            except AppError as exc:
                session.rollback()
                self._finish(session, analysis, AnalysisStatus.FAILED, exc.message, AuditEventType.ANALYSIS_FAILED,
                             started, code=str(exc.code))
            except Exception as exc:  # noqa: BLE001 - recorded as FAILED, trace logged
                logger.exception("Analysis %s failed", analysis_id)
                session.rollback()
                self._finish(session, analysis, AnalysisStatus.FAILED, f"Errore inatteso: {type(exc).__name__}",
                             AuditEventType.ANALYSIS_FAILED, started, code=ErrorCode.ANALYSIS_FAILED.value)
            finally:
                self._apply_retention(session, analysis)

    # ================================================================== steps
    def _run(self, session: Session, a: Analysis) -> None:
        s = self.settings
        durations: dict[str, int] = {}
        warnings: list[str] = []
        usable_sources, fingerprint = kb_readiness(session)
        a.started_at = utcnow()
        a.finished_at = a.prepared_at = None
        a.error_code = a.error_message = None
        a.llm_model = self.llm.model_name
        a.embedding_model = self.embedder.model_name
        a.kb_fingerprint = fingerprint
        a.parameters = {
            "structure_version": STRUCTURE_VERSION, "chunker_version": CHUNKER_VERSION,
            "discovery_version": DISCOVERY_VERSION,
            "chunk_tokens": {"target": s.analysis_chunk_target_tokens, "overlap": s.analysis_chunk_overlap_tokens,
                             "max": s.analysis_chunk_max_tokens},
            "classification_max_tokens": s.analysis_classification_max_tokens,
            "candidate_min_score": s.analysis_candidate_min_score,
            "candidate_domain_min_score": s.analysis_candidate_domain_min_score,
            "kb_usable_sources": usable_sources,
        }
        record_event(session, AuditEventType.ANALYSIS_STARTED, entity_type="analysis", entity_id=a.id, details={
            "documents": [ad.document_id for ad in a.documents], "entity_type": a.entity_type,
            "llm_model": a.llm_model, "embedding_model": a.embedding_model, "kb_fingerprint": fingerprint})
        self._set(session, a, AnalysisStatus.PARSING, "parsing", "Estrazione del testo dai documenti…")

        # 1. parsing + structure -------------------------------------------------------------
        t = time.perf_counter()
        contents: dict[str, DocumentContent] = {}
        for i, link in enumerate(a.documents, start=1):
            self._check_cancel(session, a)
            self._progress(session, a, f"Estrazione {i}/{len(a.documents)}: {link.document.filename}")
            content = parse_document(session, self.storage, self.registry, s, link.document)
            if content is not None:
                contents[link.document_id] = content
            else:
                link.classification_status = "skipped"
                warnings.append(f"{link.document.filename}: {link.document.status_message}")
        durations["parsing"] = _ms(t)
        if not contents:
            raise AppError("Nessun documento analizzabile: " + "; ".join(warnings), code=ErrorCode.PARSING_FAILED)

        # 2. evidence chunks + embeddings ----------------------------------------------------------
        self._set(session, a, AnalysisStatus.DISCOVERING, "chunking", "Suddivisione in evidenze e embedding…")
        t = time.perf_counter()
        chunks: list[ChunkRef] = []
        for link in a.documents:
            if link.document_id not in contents:
                continue
            self._check_cancel(session, a)
            doc = link.document
            for row in chunk_and_embed(session, s, self.embedder, doc, contents[doc.id]):
                chunks.append(ChunkRef(row.id, doc.id, doc.filename, row.citation, row.text, chunk_vector(row)))
        durations["chunking"] = _ms(t)

        # 3. classification + topics (LLM) ------------------------------------------------------------
        t = time.perf_counter()
        domains = catalog_domains(session)
        classifier = DocumentClassifier(s, self.llm)
        template = classifier.template()
        register_prompt(session, template)
        a.prompts = [template.ref]
        topic_letters: set[str] = set()
        for i, link in enumerate([x for x in a.documents if x.document_id in contents], start=1):
            self._check_cancel(session, a)
            self._set(session, a, AnalysisStatus.DISCOVERING, "classification",
                      f"Classificazione {i}: {link.document.filename} (modello {self.llm.model_name})…")
            content = contents[link.document_id]
            excerpt = build_excerpt(content, budget_tokens=s.analysis_classification_max_tokens,
                                    chars_per_token=s.chars_per_token)
            try:
                result = classifier.classify(content, excerpt, filename=link.document.filename, domains=domains,
                                             declared_type=link.declared_type)
            except AppError as exc:
                link.classification_status = "failed"
                link.classification = {"error_code": str(exc.code), "error": exc.message, "prompt": template.ref}
                warnings.append(f"{link.document.filename}: classificazione non riuscita ({exc.message}); "
                                "i requisiti sono proposti solo per corrispondenza semantica.")
                record_event(session, AuditEventType.DOC_CLASSIFICATION_FAILED, entity_type="document",
                             entity_id=link.document_id, details={"analysis_id": a.id, "prompt": template.ref,
                                                                  "error_code": str(exc.code),
                                                                  "error": exc.message[:500]})
                session.commit()
                continue
            link.classification = result
            link.classification_status = "done"
            topic_letters |= {tp["letter"] for tp in result["topics"]}
            if result["type_agrees_with_declared"] is False:
                warnings.append(f"{link.document.filename}: tipologia dichiarata «{link.declared_type}», "
                                f"proposta dal modello «{result['document_type']}». Prevale quella dichiarata.")
            record_event(session, AuditEventType.DOC_CLASSIFIED, entity_type="document", entity_id=link.document_id,
                         details={"analysis_id": a.id, "document_type": result["document_type"],
                                  "confidence": result["confidence"], "declared_type": link.declared_type,
                                  "topics": [tp["letter"] for tp in result["topics"]],
                                  "rejected_topics": len(result["rejected_topics"]), "prompt": template.ref,
                                  "llm": result["llm"]})
            session.commit()
        durations["classification"] = _ms(t)

        # 4. candidate requirements --------------------------------------------------------------------
        self._check_cancel(session, a)
        self._set(session, a, AnalysisStatus.DISCOVERING, "candidates", "Individuazione dei requisiti pertinenti…")
        t = time.perf_counter()
        discovery = CandidateDiscovery(session, s, self.embedder)
        applicable = discovery.applicable(session, a.entity_type)
        if not applicable:
            raise AppError(f"Nessun requisito attivo del catalogo è applicabile al profilo «{a.entity_type}».",
                           code=ErrorCode.KB_NOT_READY)
        found = discovery.run(applicable, chunks, topic_letters)
        session.execute(delete(AnalysisRequirement).where(AnalysisRequirement.analysis_id == a.id))
        for rank, d in enumerate(found, start=1):
            r = d.requirement
            session.add(AnalysisRequirement(
                analysis_id=a.id, requirement_pk=r.id, requirement_id=r.requirement_id, variant=r.variant,
                title=r.title[:200], requirement_text_sha256=r.source_text_sha256, rank=rank, score=d.score,
                domain_match=d.domain_match, candidate=d.candidate, selected=d.candidate, selection_origin="auto",
                reasons=d.reasons, matches=d.matches,
            ))
        durations["candidates"] = _ms(t)
        candidates = sum(1 for d in found if d.candidate)
        record_event(session, AuditEventType.ANALYSIS_CANDIDATES_DISCOVERED, entity_type="analysis", entity_id=a.id,
                     details={"applicable": len(found), "candidates": candidates,
                              "candidate_ids": [d.requirement.requirement_id for d in found if d.candidate],
                              "topics": sorted(topic_letters), "chunks": len(chunks),
                              "thresholds": [s.analysis_candidate_min_score, s.analysis_candidate_domain_min_score]})
        if candidates == 0:
            warnings.append("Nessun requisito ha superato le soglie di pertinenza: selezionare manualmente i "
                            "requisiti da verificare oppure controllare che il documento sia quello corretto.")

        # 5. prepared ---------------------------------------------------------------------------------------
        a.step_durations_ms = durations
        a.summary = {
            "documents": len(a.documents), "documents_usable": len(contents), "chunks": len(chunks),
            "applicable_requirements": len(found), "candidates": candidates, "selected": candidates,
            "topics": sorted(topic_letters), "warnings": warnings,
        }
        a.status = AnalysisStatus.PREPARED.value
        a.stage = None
        a.prepared_at = utcnow()
        a.progress_message = (f"Pre-analisi completata: {candidates} requisiti pertinenti su {len(found)} "
                              "applicabili. Confermare la selezione.")
        record_event(session, AuditEventType.ANALYSIS_PREPARED, entity_type="analysis", entity_id=a.id,
                     details={"summary": a.summary, "durations_ms": durations})
        session.commit()
        logger.info("Analysis %s prepared: %d/%d candidates, %d chunks", a.id, candidates, len(found), len(chunks))

    # ================================================================ helpers
    def _set(self, session: Session, a: Analysis, status: AnalysisStatus, stage: str, message: str) -> None:
        a.status = status.value
        a.stage = stage
        a.progress_message = message
        session.commit()

    def _progress(self, session: Session, a: Analysis, message: str) -> None:
        a.progress_message = message
        session.commit()

    def _check_cancel(self, session: Session, a: Analysis) -> None:
        session.refresh(a, attribute_names=["cancel_requested"])
        if a.cancel_requested:
            raise Cancelled()

    def _finish(
        self, session: Session, a: Analysis, status: AnalysisStatus, message: str, event: AuditEventType,
        started: float, code: str | None = None,
    ) -> None:
        session.refresh(a)
        a.status = status.value
        a.progress_message = message if status is AnalysisStatus.CANCELLED else None
        a.error_code = code
        a.error_message = message if status is AnalysisStatus.FAILED else None
        a.finished_at = utcnow()
        record_event(session, event, entity_type="analysis", entity_id=a.id, details={
            "stage": a.stage, "error_code": code, "message": message, "duration_ms": _ms(started)})
        session.commit()
        logger.warning("Analysis %s %s at stage %s: %s", a.id, status.value, a.stage, message)

    def _apply_retention(self, session: Session, a: Analysis) -> None:
        """Spec §43: original uploads are removed after processing unless retention is enabled."""
        if self.settings.retain_uploaded_documents:
            return
        try:
            session.refresh(a)
            for link in a.documents:
                doc = link.document
                if doc.stored_filename:
                    self.storage.delete_upload(doc.stored_filename)
                    record_event(session, AuditEventType.DOC_FILE_DELETED, entity_type="document", entity_id=doc.id,
                                 details={"reason": "retention", "filename": doc.filename})
                    doc.stored_filename = None
                    doc.file_deleted_at = utcnow()
            session.commit()
        except Exception:  # noqa: BLE001 - never mask the analysis outcome
            logger.exception("Retention cleanup failed for analysis %s", a.id)


def _ms(started: float) -> int:
    return round((time.perf_counter() - started) * 1000)

