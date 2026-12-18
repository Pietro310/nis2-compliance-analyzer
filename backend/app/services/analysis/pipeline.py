"""Analysis pipeline (spec §20, §21, §37).

Preparation (Phase 7):

    QUEUED
      -> PARSING       parse every document, structure analysis / section detection
      -> DISCOVERING   evidence chunks + embeddings, document classification and topic
                       extraction (LLM, grounded), candidate requirement discovery
      -> PREPARED      waiting for the user to confirm the requirement selection
    (FAILED / CANCELLED at any step)

Requirement-by-requirement analysis (Phase 8), started by the user from PREPARED:

    QUEUED -> (RETRIEVING -> ANALYZING) for each selected requirement -> ANALYZED

Each requirement gets a Finding; a requirement whose analysis fails is recorded as a failed
finding (NON_DETERMINABILE + error) and the analysis continues. The analysis fails as a whole
only when the model runtime or the Knowledge Base index is unavailable.
Each LLM assessment is verified by the deterministic Requirements Engine (Phase 9,
app.services.analysis.engine) before it is stored; then BUILDING_REPORT -> COMPLETED (report, Phase 10).

Runs on the analysis runner (one analysis at a time); LLM calls are additionally
serialised by MAX_CONCURRENT_LLM_JOBS. Each step persists its state, so progress
is visible to the polling UI and a failure is always recorded with its cause.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from datetime import date

import numpy as np
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.errors import (
    AppError,
    ErrorCode,
    InvalidStateError,
    ModelNotInstalledError,
    OllamaUnavailableError,
    QdrantUnavailableError,
)
from app.models.analysis import Analysis, AnalysisRequirement, CompanyDocument, DocumentChunk, Finding
from app.models.enums import AnalysisStatus, AssessmentStatus, AuditEventType, DocumentStatus
from app.models.knowledge import utcnow
from app.models.requirements import Requirement
from app.services.analysis import temporal
from app.services.analysis.assessment import AssessmentContext, CompanyCorpus, RequirementAssessor, verify
from app.services.analysis.classification import DocumentClassifier, catalog_candidates, catalog_domains
from app.services.analysis.discovery import DISCOVERY_VERSION, CandidateDiscovery, ChunkRef
from app.services.analysis.document_map import DocumentMap, catalog_context, temporal_context
from app.services.analysis.documents import chunk_and_embed, chunk_vector, parse_document
from app.services.analysis.engine import ENGINE_VERSION
from app.services.analysis.report import generate_report, summary_counts
from app.services.analysis.structure import STRUCTURE_VERSION, build_excerpt
from app.services.analysis.temporal import requirement_is_temporal
from app.services.audit import record_event
from app.services.embeddings.base import EmbeddingProvider
from app.services.knowledge.service import kb_readiness
from app.services.knowledge.storage import FileStorage
from app.services.llm.base import LLMProvider
from app.services.llm.prompts import register_prompt
from app.services.parsers.models import DocumentContent
from app.services.parsers.registry import ParserRegistry
from app.services.rag.chunker import CHUNKER_VERSION
from app.services.rag.retrieval import RetrievalEngine
from app.services.rag.vector_store import VectorStore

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
        vector_store: VectorStore,
    ) -> None:
        self._sessions = session_factory
        self.vector_store = vector_store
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
                if analysis.analysis_requested_at is not None:
                    self._run_requirements(session, analysis)
                else:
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
        a.analysis_date = date.today()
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
                link.checks = temporal.analyse(content, a.analysis_date).as_dict()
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
        dmap = DocumentMap.load(session)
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
                candidates = catalog_candidates(session, self.embedder, content, excerpt)
                result = classifier.classify(content, excerpt, filename=link.document.filename, domains=domains,
                                             declared_type=link.declared_type, candidates=candidates,
                                             declared_catalog_code=link.declared_catalog_code)
                declared = dmap.entry(link.declared_catalog_code)
                if declared:  # the document stated by the user prevails over the proposal
                    result["catalog_proposed"] = result.get("catalog")
                    result["catalog"] = {**declared, "confidence": "alta", "mentioned": False, "origin": "user"}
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
        # Document map: requirements the catalog assigns to the analysed document(s) are always proposed.
        codes = {link.catalog_code for link in a.documents if link.catalog_code}
        for d in found:
            d.expected = dmap.expected(d.requirement.requirement_id, a.entity_type)
            d.primary = any(x["code"] in codes for x in d.expected)
            if d.primary:
                owner = ", ".join(sorted(x["code"] for x in d.expected if x["code"] in codes))
                d.reasons.insert(0, f"previsto dal catalogo documenti per {owner}")
                d.candidate = True
        found.sort(key=lambda d: (not d.primary, *d.sort_key))
        session.execute(delete(AnalysisRequirement).where(AnalysisRequirement.analysis_id == a.id))
        for rank, d in enumerate(found, start=1):
            r = d.requirement
            session.add(AnalysisRequirement(
                analysis_id=a.id, requirement_pk=r.id, requirement_id=r.requirement_id, variant=r.variant,
                title=r.title[:200], requirement_text_sha256=r.source_text_sha256, rank=rank, score=d.score,
                domain_match=d.domain_match, candidate=d.candidate, selected=d.candidate, selection_origin="auto",
                reasons=d.reasons, matches=d.matches, catalog_documents=d.expected, catalog_primary=d.primary,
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

    # =========================================================== requirements
    def _run_requirements(self, session: Session, a: Analysis) -> None:
        s = self.settings
        started = time.perf_counter()
        rows = [r for r in a.requirements if r.selected]
        if not rows:
            raise AppError("Nessun requisito selezionato.", code=ErrorCode.VALIDATION_ERROR)
        usable_sources, fingerprint = kb_readiness(session)
        if usable_sources == 0:
            raise AppError("Knowledge Base non utilizzabile: nessuna fonte indicizzata.", code=ErrorCode.KB_NOT_READY)
        a.error_code = a.error_message = None
        a.finished_at = a.analyzed_at = None
        a.llm_model = self.llm.model_name
        a.embedding_model = self.embedder.model_name
        a.kb_fingerprint = fingerprint
        engine = RetrievalEngine(session, s, self.embedder, self.vector_store)
        assessor = RequirementAssessor(s, self.llm, self.embedder, engine)
        template = assessor.template()
        register_prompt(session, template)
        a.prompts = [p for p in a.prompts if p.get("prompt_id") != template.prompt_id] + [template.ref]
        a.parameters = {**a.parameters, "engine_version": ENGINE_VERSION, "evidence_top_k": s.analysis_evidence_top_k,
                        "evidence_max_tokens": s.analysis_evidence_max_tokens,
                        "evidence_min_score": s.analysis_evidence_min_score,
                        "regulatory_context_max_tokens": s.rag_context_max_tokens,
                        "rag_final_top_k": s.rag_final_top_k, "llm_num_ctx": s.llm_num_ctx,
                        "llm_temperature": s.llm_temperature, "llm_seed": s.llm_seed}
        session.execute(delete(Finding).where(Finding.analysis_id == a.id))
        record_event(session, AuditEventType.ANALYSIS_REQUIREMENTS_STARTED, entity_type="analysis", entity_id=a.id,
                     details={"requirements": [r.requirement_id for r in rows], "llm_model": a.llm_model,
                              "embedding_model": a.embedding_model, "kb_fingerprint": fingerprint,
                              "prompt": template.ref})
        session.commit()

        a.analysis_date = date.today()
        for link in a.documents:  # validity is judged at THIS analysis date
            doc = link.document
            if doc.processed_filename and doc.status == DocumentStatus.PARSED.value:
                link.checks = temporal.analyse(self.storage.read_processed(doc.processed_filename),
                                               a.analysis_date).as_dict()
        session.commit()
        dmap = DocumentMap.load(session)
        temporal_text, temporal_problem, temporal_reasons, ambiguous_blocks = temporal_context(list(a.documents))
        borderline = any(((link.classification or {}).get("catalog") or {}).get("confidence") == "bassa"
                         or (link.classification or {}).get("mismatch") for link in a.documents)
        corpus, documents_label, partial = self._corpus(session, a, ambiguous_blocks)
        catalog = {r.id: r for r in session.scalars(select(Requirement).where(
            Requirement.id.in_([x.requirement_pk for x in rows])))}
        present = [catalog[x.requirement_pk] for x in rows if x.requirement_pk in catalog]
        vectors = dict(zip([r.id for r in present],
                           CandidateDiscovery(session, s, self.embedder).requirement_vectors(present), strict=True))
        session.commit()  # embedding cache entries

        counts: dict[str, int] = {}
        relations: dict[str, int] = {}
        failed = review = corrected = 0
        for i, row in enumerate(rows, start=1):
            self._check_cancel(session, a)
            label = row.requirement_id + (f" ({row.variant})" if row.variant else "")
            self._set(session, a, AnalysisStatus.RETRIEVING, "retrieval",
                      f"Requisito {i}/{len(rows)}: {label} — recupero fonti ed evidenze…")
            req = catalog.get(row.requirement_pk)
            finding = Finding(analysis_id=a.id, analysis_requirement_id=row.id, position=i,
                              requirement_pk=row.requirement_pk, requirement_id=row.requirement_id,
                              variant=row.variant, title=row.title,
                              requirement_text=req.description if req else "",
                              requirement_text_sha256=req.source_text_sha256 if req else row.requirement_text_sha256,
                              elements_source="none", prompt=template.ref)
            t = time.perf_counter()
            try:
                if req is None or not req.active:
                    raise AppError("Requisito non più presente o disattivato nel catalogo.",
                                   code=ErrorCode.NOT_FOUND)
                a.status = AnalysisStatus.ANALYZING.value
                a.stage = "llm"
                a.progress_message = f"Requisito {i}/{len(rows)}: {label} — valutazione con {self.llm.model_name}…"
                cat_text, expected, listed, codes = catalog_context(dmap, req.requirement_id, a.entity_type,
                                                                    list(a.documents))
                ctx = AssessmentContext(
                    mode=a.analysis_mode, analysis_date=a.analysis_date, catalog_context=cat_text,
                    temporal_context=temporal_text, catalog_listed=listed, expected_documents=expected,
                    corpus_codes=codes, temporal_problem=temporal_problem, temporal_reasons=temporal_reasons,
                    borderline_classification=borderline)
                result = assessor.assess(a, req, corpus, vectors[req.id], documents_label=documents_label,
                                         extraction_partial=partial, context=ctx)
            except (OllamaUnavailableError, ModelNotInstalledError, QdrantUnavailableError, InvalidStateError):
                raise  # nothing else can be analysed: the analysis fails, the cause is shown
            except AppError as exc:
                session.rollback()
                failed += 1
                self._failed_finding(session, finding, str(exc.code), exc.message, t)
                counts[finding.status] = counts.get(finding.status, 0) + 1
                self._progress_summary(session, a, i, len(rows), failed, counts)
                continue
            v = result.value
            assert v is not None
            verdict = verify(result, req, s, ctx)
            finding.elements_source = result.elements_source
            finding.llm_status = v.status
            finding.status = verdict.status
            finding.llm_confidence = round(v.confidence, 3)
            finding.confidence = verdict.confidence
            finding.engine = verdict.as_dict(v.status) | {"elements": verdict.elements}
            finding.summary = v.summary.strip()
            finding.reason = v.reason.strip()
            finding.elements = result.elements
            actions = [x.strip() for x in v.corrective_actions if x.strip()]
            if verdict.drop_suggested_text:  # the requirement belongs to another document: do not edit this one
                actions = []
            finding.corrective_actions = ([verdict.catalog_action] if verdict.catalog_action else []) + actions
            finding.suggested_text = None if verdict.drop_suggested_text else ((v.suggested_text or "").strip() or None)
            finding.recommendations = [x.strip() for x in v.recommendations if x.strip()]
            finding.relation = verdict.relation
            finding.confidence_label = verdict.confidence_label
            finding.checks = {
                "relation_reason": v.relation_reason.strip(), "llm_relation": v.relation,
                "expected_documents": ctx.expected_documents, "catalog_listed": ctx.catalog_listed,
                "mode": ctx.mode, "analysis_date": a.analysis_date.isoformat() if a.analysis_date else None,
                "cause": verdict.cause, "approval": verdict.approval,
                "temporal": {"requirement_temporal": requirement_is_temporal(req.description),
                             "problem": ctx.temporal_problem, "reasons": ctx.temporal_reasons},
                "ambiguous_evidence": result.ambiguous_evidence,
                "limitations": result.limitations,
            }
            finding.review_reasons = list(dict.fromkeys([*verdict.review_reasons, *result.review_reasons]))
            finding.needs_human_review = bool(finding.review_reasons) or finding.status == "NON_DETERMINABILE"
            finding.validation_issues = result.issues
            finding.retrieval_trace_id = result.trace_id
            finding.retrieval = result.retrieval
            finding.llm = result.llm | {"duration_total_ms": _ms(t)}
            finding.evidences = result.evidences
            session.add(finding)
            review += int(finding.needs_human_review)
            corrected += int(finding.status != v.status)
            relations[finding.relation or "?"] = relations.get(finding.relation or "?", 0) + 1
            counts[finding.status] = counts.get(finding.status, 0) + 1
            record_event(session, AuditEventType.REQUIREMENT_ANALYZED, entity_type="analysis", entity_id=a.id,
                         details={"requirement_id": row.requirement_id, "variant": row.variant,
                                  "status": finding.status, "llm_status": v.status,
                                  "engine_rules": verdict.rules, "confidence": finding.confidence,
                                  "needs_human_review": finding.needs_human_review,
                                  "company_evidence": sum(1 for e in finding.evidences if e.kind == "company"),
                                  "regulatory_evidence": sum(1 for e in finding.evidences if e.kind == "regulatory"),
                                  "issues": [x["type"] for x in result.issues], "trace_id": result.trace_id,
                                  "llm": result.llm})
            self._progress_summary(session, a, i, len(rows), failed, counts)

        a.step_durations_ms = {**a.step_durations_ms, "requirements": _ms(started)}
        a.summary = {**a.summary, "findings": counts, "analyzed": len(rows), "failed": failed,
                     "needs_review": review + failed, "engine_corrections": corrected, "relations": relations,
                     "analysis_mode": a.analysis_mode}
        a.status = AnalysisStatus.ANALYZED.value
        a.stage = None
        a.analyzed_at = utcnow()
        a.summary = {**a.summary, **summary_counts(a)}
        a.progress_message = (f"Analisi requisiti completata: {len(rows)} requisiti, {review + failed} da rivedere"
                              + (f", {failed} non riusciti" if failed else "") + ".")
        record_event(session, AuditEventType.ANALYSIS_ANALYZED, entity_type="analysis", entity_id=a.id,
                     details={"findings": counts, "failed": failed, "needs_review": review + failed,
                              "engine_corrections": corrected, "engine_version": ENGINE_VERSION,
                              "duration_ms": _ms(started)})
        session.commit()
        logger.info("Analysis %s analyzed: %s (%d failed)", a.id, counts, failed)
        self._build_report(session, a, reason="analysis_completed")

    def _build_report(self, session: Session, a: Analysis, *, reason: str) -> None:
        """BUILDING_REPORT -> COMPLETED. A report failure keeps the findings (status ANALYZED, retryable)."""
        self._set(session, a, AnalysisStatus.BUILDING_REPORT, "report", "Generazione del report…")
        try:
            generate_report(session, self.storage, a, reason=reason)
        except Exception as exc:  # noqa: BLE001 - findings stay available, the report can be regenerated
            logger.exception("Report generation failed for analysis %s", a.id)
            session.rollback()
            a.status = AnalysisStatus.ANALYZED.value
            a.stage = None
            a.progress_message = "Analisi completata, ma la generazione del report non è riuscita: rigenerarlo."
            record_event(session, AuditEventType.REPORT_FAILED, entity_type="analysis", entity_id=a.id,
                         details={"error": f"{type(exc).__name__}: {str(exc)[:300]}"})
            session.commit()
            return
        a.status = AnalysisStatus.COMPLETED.value
        a.stage = None
        a.finished_at = utcnow()
        session.commit()

    def _corpus(self, session: Session, a: Analysis, ambiguous_blocks: set[str] | None = None,
                ) -> tuple[CompanyCorpus, str, bool]:
        doc_ids = [link.document_id for link in a.documents]
        chunks = list(session.scalars(select(DocumentChunk).where(DocumentChunk.document_id.in_(doc_ids))
                                      .order_by(DocumentChunk.document_id, DocumentChunk.chunk_index)))
        if not chunks:
            raise AppError("Nessuna evidenza estratta dai documenti: rilanciare la pre-analisi.",
                           code=ErrorCode.ANALYSIS_FAILED)
        models = {c.embedding_model for c in chunks}
        if models != {self.embedder.model_name}:
            raise AppError("Le evidenze sono state calcolate con un altro modello di embedding: creare una nuova "
                           "analisi.", code=ErrorCode.ANALYSIS_FAILED)
        docs = {d.id: d for d in session.scalars(select(CompanyDocument).where(CompanyDocument.id.in_(doc_ids)))}
        matrix = np.asarray([chunk_vector(c) for c in chunks], dtype=np.float32)
        norms = np.linalg.norm(matrix, axis=1, keepdims=True)
        norms[norms == 0] = 1.0
        corpus = CompanyCorpus(
            chunk_ids=[c.id for c in chunks], document_ids=[c.document_id for c in chunks],
            filenames=[docs[c.document_id].filename for c in chunks], citations=[c.citation for c in chunks],
            texts=[c.text for c in chunks], tokens=[c.token_estimate for c in chunks], matrix=matrix / norms,
            ambiguous=[bool(set((c.location or {}).get("block_ids", [])) & (ambiguous_blocks or set()))
                       for c in chunks],
        )
        label = ", ".join(d.filename for d in docs.values())
        partial = any(d.status == DocumentStatus.PARSED.value and d.status_message for d in docs.values())
        return corpus, label, partial

    def _failed_finding(self, session: Session, f: Finding, code: str, message: str, started: float) -> None:
        f.outcome = "failed"
        f.status = AssessmentStatus.NON_DETERMINABILE.value
        f.needs_human_review = True
        f.review_reasons = ["analisi del requisito non riuscita"]
        f.error_code = code
        f.error_message = message
        f.llm = {"duration_total_ms": _ms(started)}
        session.add(f)
        record_event(session, AuditEventType.REQUIREMENT_ANALYSIS_FAILED, entity_type="analysis",
                     entity_id=f.analysis_id, details={"requirement_id": f.requirement_id, "variant": f.variant,
                                                       "error_code": code, "error": message[:500]})
        session.commit()
        logger.warning("Requirement %s failed in analysis %s: %s", f.requirement_id, f.analysis_id, message)

    def _progress_summary(self, session: Session, a: Analysis, done: int, total: int, failed: int,
                          counts: dict[str, int]) -> None:
        a.summary = {**a.summary, "progress": {"done": done, "total": total, "failed": failed}, "findings": counts}
        session.commit()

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

