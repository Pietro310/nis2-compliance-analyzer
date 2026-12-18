"""Company documents and analyses: business rules (spec §18, §37, §43, §59)."""

from __future__ import annotations

import logging
import re
from collections import Counter
from collections.abc import Callable
from datetime import timedelta
from pathlib import Path
from typing import BinaryIO

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.errors import AppError, ErrorCode, InvalidStateError, NotFoundError
from app.models.analysis import Analysis, AnalysisDocument, CompanyDocument, Report
from app.models.audit import AuditEvent
from app.models.enums import AnalysisStatus, AuditEventType, EntityType
from app.models.knowledge import utcnow
from app.models.requirements import CatalogDocument, Requirement
from app.models.retrieval import RetrievalTrace
from app.schemas.analysis import (
    MAX_DOCUMENTS_PER_ANALYSIS,
    AnalysisCreate,
    AnalysisDetail,
    AnalysisDocumentOut,
    AnalysisReadiness,
    AnalysisRequirementOut,
    AnalysisSummary,
    CatalogDocumentOut,
    DocumentOut,
    EvidenceOut,
    FindingOut,
    FindingReview,
    ReportOut,
    SelectionUpdate,
)
from app.services.analysis.documents import upload_document
from app.services.analysis.report import generate_report, summary_counts
from app.services.audit import record_event
from app.services.jobs import JobRunner
from app.services.knowledge.service import kb_readiness
from app.services.knowledge.storage import FileStorage

logger = logging.getLogger(__name__)

ACTIVE_STATES = [s.value for s in AnalysisStatus if s.is_active]


class KbNotReadyError(AppError):
    code = ErrorCode.KB_NOT_READY
    http_status = 409


class AnalysisService:
    def __init__(
        self,
        session: Session,
        settings: Settings,
        storage: FileStorage,
        runner: JobRunner,
        run_pipeline: Callable[[str], None],
        llm_model: str,
        embedding_model: str,
    ) -> None:
        self.session = session
        self.settings = settings
        self.storage = storage
        self.runner = runner
        self.run_pipeline = run_pipeline
        self.llm_model = llm_model
        self.embedding_model = embedding_model

    # =============================================================== documents
    def upload(self, stream: BinaryIO, filename: str | None, mime_type: str | None) -> DocumentOut:
        return self._document_out(upload_document(self.session, self.storage, stream, filename, mime_type))

    def get_document(self, document_id: str) -> DocumentOut:
        return self._document_out(self._require_document(document_id))

    def delete_document(self, document_id: str) -> None:
        """Remove an upload not (yet) used by an analysis."""
        doc = self._require_document(document_id)
        if doc.link is not None:
            raise InvalidStateError("Il documento fa parte di un'analisi: eliminare l'analisi.")
        self._purge_document(doc, reason="removed_before_analysis")
        self.session.commit()

    # ================================================================ analyses
    def catalog_documents(self) -> list[CatalogDocumentOut]:
        return [CatalogDocumentOut.model_validate(c) for c in
                self.session.scalars(select(CatalogDocument).order_by(CatalogDocument.code))]

    def readiness(self) -> AnalysisReadiness:
        usable, fingerprint = kb_readiness(self.session)
        rows = list(self.session.scalars(select(Requirement.entity_types).where(Requirement.active.is_(True))))
        by_entity = {e.value: sum(1 for t in rows if e.value in (t or [])) for e in EntityType}
        issues: list[str] = []
        if usable == 0:
            issues.append("Knowledge Base non configurata: nessuna fonte normativa indicizzata e utilizzabile. "
                          "Caricare le fonti, indicizzarle e verificarne lo stato.")
        if not rows:
            issues.append("Catalogo requisiti vuoto: importarlo dalla pagina «Catalogo requisiti».")
        return AnalysisReadiness(
            ready=not issues, kb_usable_sources=usable, kb_fingerprint=fingerprint, catalog_active=len(rows),
            catalog_by_entity_type=by_entity, llm_model=self.llm_model, embedding_model=self.embedding_model,
            max_upload_size_mb=self.settings.max_upload_size_mb, max_documents=MAX_DOCUMENTS_PER_ANALYSIS,
            issues=issues,
        )

    def create(self, body: AnalysisCreate) -> AnalysisDetail:
        ready = self.readiness()
        if not ready.ready:
            raise KbNotReadyError(" ".join(ready.issues))
        if ready.catalog_by_entity_type.get(body.entity_type.value, 0) == 0:
            raise KbNotReadyError(f"Nessun requisito del catalogo è applicabile al profilo «{body.entity_type}».")
        docs: list[CompanyDocument] = []
        for item in body.documents:
            doc = self._require_document(item.document_id)
            if doc.link is not None:
                raise InvalidStateError(f"Il documento «{doc.filename}» è già associato a un'altra analisi: "
                                        "caricarlo di nuovo per una nuova analisi.")
            if not doc.stored_filename:
                raise InvalidStateError(f"Il file di «{doc.filename}» non è più disponibile: caricarlo di nuovo.")
            docs.append(doc)
        title = body.title or (body.project_name or body.company_name or docs[0].filename)
        analysis = Analysis(
            title=title[:200], company_name=body.company_name, project_name=body.project_name,
            entity_type=body.entity_type.value, sectors=body.sectors, notes=body.notes,
            analysis_mode=body.analysis_mode,
            declared_document_type=next((d.declared_type.value for d in body.documents if d.declared_type), None),
            status=AnalysisStatus.QUEUED.value, progress_message="In coda.",
            catalog_info=self._catalog_info(body.entity_type.value),
        )
        self.session.add(analysis)
        self.session.flush()
        for pos, (item, doc) in enumerate(zip(body.documents, docs, strict=True)):
            code = (item.catalog_code or "").strip().upper() or None
            if code and self.session.scalar(select(CatalogDocument.id).where(CatalogDocument.code == code)) is None:
                raise NotFoundError(f"Documento {code} non presente nel catalogo documenti.")
            self.session.add(AnalysisDocument(analysis_id=analysis.id, document_id=doc.id, position=pos,
                                              declared_type=item.declared_type.value if item.declared_type else None,
                                              declared_catalog_code=code))
        record_event(self.session, AuditEventType.ANALYSIS_CREATED, entity_type="analysis", entity_id=analysis.id,
                     details={"title": analysis.title, "entity_type": analysis.entity_type,
                              "documents": [{"id": d.id, "filename": d.filename, "checksum_sha256": d.checksum_sha256}
                                            for d in docs],
                              "catalog": analysis.catalog_info})
        self.session.commit()
        self._submit(analysis.id)
        return self.get(analysis.id)

    def list(self, status: str | None = None, limit: int = 100) -> list[AnalysisSummary]:
        stmt = select(Analysis).order_by(Analysis.created_at.desc()).limit(limit)
        if status:
            stmt = stmt.where(Analysis.status == status)
        return [self._summary(a) for a in self.session.scalars(stmt)]

    def get(self, analysis_id: str) -> AnalysisDetail:
        a = self._require(analysis_id)
        return AnalysisDetail(
            **self._summary(a).model_dump(), sectors=a.sectors, notes=a.notes, analysis_mode=a.analysis_mode,
            analysis_date=a.analysis_date, error_code=a.error_code,
            cancel_requested=a.cancel_requested, llm_model=a.llm_model, embedding_model=a.embedding_model,
            kb_fingerprint=a.kb_fingerprint, catalog_info=a.catalog_info, prompts=a.prompts,
            parameters=a.parameters, step_durations_ms=a.step_durations_ms, started_at=a.started_at,
            analysis_requested_at=a.analysis_requested_at, analyzed_at=a.analyzed_at,
            can_run_requirements=self._selection_open(a) and any(r.selected for r in a.requirements),
            documents=[AnalysisDocumentOut(document=self._document_out(link.document), position=link.position,
                                           declared_type=link.declared_type, effective_type=link.effective_type,
                                           declared_catalog_code=link.declared_catalog_code,
                                           catalog_code=link.catalog_code,
                                           classification_status=link.classification_status,
                                           classification=link.classification, checks=link.checks)
                       for link in a.documents],
        )

    def requirements(self, analysis_id: str, *, only_candidates: bool = False) -> list[AnalysisRequirementOut]:
        a = self._require(analysis_id)
        rows = [r for r in a.requirements if r.candidate or r.selected or not only_candidates]
        current = {r.id: r for r in self.session.scalars(select(Requirement).where(
            Requirement.id.in_([x.requirement_pk for x in rows])))}
        out = []
        for r in rows:
            cat = current.get(r.requirement_pk)
            out.append(AnalysisRequirementOut(
                id=r.id, requirement_pk=r.requirement_pk, requirement_id=r.requirement_id, variant=r.variant,
                title=r.title, rank=r.rank, score=r.score, domain_match=r.domain_match, candidate=r.candidate,
                selected=r.selected, selection_origin=r.selection_origin, reasons=r.reasons, matches=r.matches,
                policy_domains=cat.policy_domains if cat else [],
                catalog_documents=r.catalog_documents or [], catalog_primary=r.catalog_primary,
                catalog_changed=cat is None or not cat.active or cat.source_text_sha256 != r.requirement_text_sha256,
            ))
        return out

    def update_selection(self, analysis_id: str, body: SelectionUpdate) -> list[AnalysisRequirementOut]:
        a = self._require(analysis_id)
        if not self._selection_open(a):
            raise InvalidStateError("La selezione dei requisiti è modificabile solo a pre-analisi completata "
                                    "e con l'analisi ferma.")
        by_id = {r.id: r for r in a.requirements}
        changed: list[dict[str, object]] = []
        for c in body.changes:
            row = by_id.get(c.id)
            if row is None:
                raise NotFoundError(f"Requisito {c.id} non presente in questa analisi.")
            if row.selected != c.selected:
                row.selected = c.selected
                row.selection_origin = "human"
                changed.append({"requirement_id": row.requirement_id, "variant": row.variant, "selected": c.selected})
        if changed:
            a.summary = {**a.summary, "selected": sum(1 for r in a.requirements if r.selected)}
            record_event(self.session, AuditEventType.ANALYSIS_SELECTION_UPDATED, entity_type="analysis",
                         entity_id=a.id, details={"changes": changed})
        self.session.commit()
        return self.requirements(analysis_id)

    def run_requirements(self, analysis_id: str) -> AnalysisDetail:
        """Start (or repeat) the requirement-by-requirement analysis on the selected requirements."""
        a = self._require(analysis_id)
        if not self._selection_open(a):
            raise InvalidStateError("L'analisi dei requisiti si avvia a pre-analisi completata e con l'analisi ferma.")
        selected = sum(1 for r in a.requirements if r.selected)
        if selected == 0:
            raise InvalidStateError("Selezionare almeno un requisito da analizzare.")
        a.analysis_requested_at = utcnow()
        a.status = AnalysisStatus.QUEUED.value
        a.stage = None
        a.cancel_requested = False
        a.error_code = a.error_message = None
        a.progress_message = f"In coda: analisi di {selected} requisiti."
        a.summary = {k: v for k, v in a.summary.items() if k not in ("progress", "findings", "analyzed", "failed",
                                                                      "needs_review", "engine_corrections",
                                                                      "human_reviewed")}
        self.session.commit()
        self._submit(a.id)
        return self.get(analysis_id)

    def findings(self, analysis_id: str) -> list[FindingOut]:
        a = self._require(analysis_id)
        out = []
        for f in a.findings:
            ev = [EvidenceOut.model_validate(e) for e in f.evidences]
            out.append(FindingOut(
                id=f.id, position=f.position, requirement_pk=f.requirement_pk, requirement_id=f.requirement_id,
                variant=f.variant, title=f.title, requirement_text=f.requirement_text,
                elements_source=f.elements_source, outcome=f.outcome, status=f.status, llm_status=f.llm_status,
                confidence=f.confidence, llm_confidence=f.llm_confidence, confidence_label=f.confidence_label,
                relation=f.relation, recommendations=f.recommendations or [], checks=f.checks or {}, engine=f.engine,
                summary=f.summary, reason=f.reason, elements=f.elements,
                covered_elements=[e["name"] for e in f.elements if e["status"] == "FOUND"],
                missing_elements=[e["name"] for e in f.elements if e["status"] != "FOUND"],
                corrective_actions=f.corrective_actions, suggested_text=f.suggested_text,
                needs_human_review=f.needs_human_review, review_reasons=f.review_reasons,
                validation_issues=f.validation_issues, retrieval_trace_id=f.retrieval_trace_id,
                retrieval=f.retrieval, prompt=f.prompt, llm=f.llm, error_code=f.error_code,
                error_message=f.error_message, company_evidence=[e for e in ev if e.kind == "company"],
                regulatory_evidence=[e for e in ev if e.kind == "regulatory"], review_status=f.review_status,
                reviewed_status=f.reviewed_status, effective_status=f.effective_status, review_note=f.review_note,
                reviewed_by=f.reviewed_by, reviewed_at=f.reviewed_at, created_at=f.created_at,
            ))
        return out

    def review_finding(self, analysis_id: str, finding_id: str, body: FindingReview) -> FindingOut:
        a = self._require(analysis_id)
        if a.status not in (AnalysisStatus.ANALYZED.value, AnalysisStatus.COMPLETED.value):
            raise InvalidStateError("La revisione è possibile ad analisi dei requisiti completata.")
        f = next((x for x in a.findings if x.id == finding_id), None)
        if f is None:
            raise NotFoundError("Esito non trovato in questa analisi.")
        before = {"review_status": f.review_status, "status": f.effective_status}
        if body.decision == "reset":
            f.review_status, f.reviewed_status, f.review_note, f.reviewed_by, f.reviewed_at = \
                "pending", None, None, None, None
        else:
            f.review_status = "confirmed" if body.decision == "confirm" else "overridden"
            f.reviewed_status = body.status.value if body.decision == "override" and body.status else None
            f.review_note = (body.note or "").strip() or None
            f.reviewed_by = "local-user"
            f.reviewed_at = utcnow()
        a.summary = {**a.summary, **summary_counts(a)}
        record_event(self.session, AuditEventType.FINDING_REVIEWED, entity_type="analysis", entity_id=a.id,
                     details={"requirement_id": f.requirement_id, "variant": f.variant, "decision": body.decision,
                              "before": before, "after": {"review_status": f.review_status,
                                                          "status": f.effective_status},
                              "engine_status": f.status, "note": f.review_note})
        if a.status == AnalysisStatus.COMPLETED.value:
            generate_report(self.session, self.storage, a, reason="human_review")
        self.session.commit()
        return next(x for x in self.findings(analysis_id) if x.id == finding_id)

    def generate_report(self, analysis_id: str) -> ReportOut:
        a = self._require(analysis_id)
        if a.status not in (AnalysisStatus.ANALYZED.value, AnalysisStatus.COMPLETED.value) or not a.findings:
            raise InvalidStateError("Il report si genera ad analisi dei requisiti completata.")
        a.summary = {**a.summary, **summary_counts(a)}
        report = generate_report(self.session, self.storage, a, reason="manual")
        a.status = AnalysisStatus.COMPLETED.value
        a.finished_at = a.finished_at or utcnow()
        a.progress_message = "Analisi completata."
        self.session.commit()
        return self._report_out(report, with_content=True)

    def reports(self, analysis_id: str) -> list[ReportOut]:
        return [self._report_out(r) for r in self._require(analysis_id).reports]

    def report(self, analysis_id: str, version: int | None = None) -> ReportOut:
        return self._report_out(self._require_report(analysis_id, version), with_content=True)

    def report_file(self, analysis_id: str, kind: str, version: int | None = None) -> tuple[Path, str]:
        r = self._require_report(analysis_id, version)
        name = r.html_filename if kind == "html" else r.csv_filename
        path = self.storage.report_path(name)
        if not path.is_file():
            raise NotFoundError("File del report non trovato: rigenerare il report.")
        a = r.analysis
        slug = re.sub(r"[^A-Za-z0-9]+", "-", a.title).strip("-")[:60] or "analisi"
        return path, f"report-{slug}-v{r.version}.{kind}"

    def _require_report(self, analysis_id: str, version: int | None) -> Report:
        a = self._require(analysis_id)
        reports = a.reports
        r = next((x for x in reports if x.version == version), None) if version else (reports[0] if reports else None)
        if r is None:
            raise NotFoundError("Report non disponibile per questa analisi.")
        return r

    @staticmethod
    def _report_out(r: Report, *, with_content: bool = False) -> ReportOut:
        base = f"/api/analyses/{r.analysis_id}/report"
        return ReportOut(id=r.id, version=r.version, reason=r.reason, generator_version=r.generator_version,
                         created_at=r.created_at, html_url=f"{base}.html?version={r.version}",
                         csv_url=f"{base}.csv?version={r.version}", content=r.content if with_content else None)

    def cancel(self, analysis_id: str) -> AnalysisDetail:
        a = self._require(analysis_id)
        if a.status not in ACTIVE_STATES:
            raise InvalidStateError(f"L'analisi non è in corso ({a.status}).")
        if a.status == AnalysisStatus.QUEUED.value:  # not started: the job will skip it
            a.status = AnalysisStatus.CANCELLED.value
            a.progress_message = "Analisi annullata prima dell'avvio."
            a.finished_at = utcnow()
            record_event(self.session, AuditEventType.ANALYSIS_CANCELLED, entity_type="analysis", entity_id=a.id,
                         details={"stage": None})
        else:
            a.cancel_requested = True
            a.progress_message = "Annullamento richiesto: l'analisi si fermerà al termine del passo corrente."
        self.session.commit()
        return self.get(analysis_id)

    def retry(self, analysis_id: str) -> AnalysisDetail:
        a = self._require(analysis_id)
        if a.status not in (AnalysisStatus.FAILED.value, AnalysisStatus.CANCELLED.value):
            raise InvalidStateError("Si può rilanciare solo un'analisi fallita o annullata.")
        if a.analysis_requested_at is not None:  # the requirement analysis failed: it needs no original files
            return self.run_requirements(analysis_id)
        missing = [link.document.filename for link in a.documents if not link.document.stored_filename]
        if missing:
            raise InvalidStateError("File originali non più disponibili: " + ", ".join(missing) +
                                    ". Creare una nuova analisi caricando di nuovo i documenti.")
        a.status = AnalysisStatus.QUEUED.value
        a.stage = None
        a.cancel_requested = False
        a.error_code = a.error_message = None
        a.progress_message = "In coda (nuovo tentativo)."
        a.catalog_info = self._catalog_info(a.entity_type)
        self.session.commit()
        self._submit(a.id)
        return self.get(analysis_id)

    def delete(self, analysis_id: str) -> None:
        """Complete deletion (spec §43): documents, extracted content, chunks, results, traces."""
        a = self._require(analysis_id)
        if a.status in ACTIVE_STATES:
            raise InvalidStateError("Analisi in corso: annullarla prima di eliminarla.")
        docs = [link.document for link in a.documents]
        for r in a.reports:
            self.storage.delete_report(r.html_filename)
            self.storage.delete_report(r.csv_filename)
        traces = self.session.execute(delete(RetrievalTrace).where(RetrievalTrace.analysis_id == a.id)).rowcount
        record_event(self.session, AuditEventType.ANALYSIS_DELETED, entity_type="analysis", entity_id=a.id,
                     details={"title": a.title, "status": a.status, "documents": [d.filename for d in docs],
                              "retrieval_traces": traces})
        self.session.delete(a)  # links and requirement rows cascade
        self.session.flush()
        for doc in docs:
            self.session.refresh(doc)
            self._purge_document(doc, reason="analysis_deleted")
        self.session.commit()

    def events(self, analysis_id: str, limit: int = 200) -> list[AuditEvent]:
        a = self._require(analysis_id)
        ids = [a.id, *[link.document_id for link in a.documents]]
        stmt = select(AuditEvent).where(AuditEvent.entity_id.in_(ids)).order_by(AuditEvent.id.desc()).limit(limit)
        return list(self.session.scalars(stmt))

    # ================================================================= startup
    def fail_interrupted(self) -> int:
        rows = list(self.session.scalars(select(Analysis).where(Analysis.status.in_(ACTIVE_STATES))))
        for a in rows:
            a.status = AnalysisStatus.FAILED.value
            a.error_code = ErrorCode.ANALYSIS_FAILED.value
            a.error_message = "Interrotta dal riavvio dell'applicazione: rilanciare l'analisi."
            a.finished_at = utcnow()
            record_event(self.session, AuditEventType.ANALYSIS_FAILED, entity_type="analysis", entity_id=a.id,
                         details={"stage": a.stage, "message": a.error_message})
        self.session.commit()
        return len(rows)

    def cleanup_orphans(self) -> int:
        """Uploads never attached to an analysis are removed after ORPHAN_UPLOAD_TTL_HOURS."""
        limit = utcnow() - timedelta(hours=self.settings.orphan_upload_ttl_hours)
        rows = [d for d in self.session.scalars(select(CompanyDocument).where(CompanyDocument.created_at < limit))
                if d.link is None]
        for d in rows:
            self._purge_document(d, reason="orphan_upload_expired")
        self.session.commit()
        return len(rows)

    # ================================================================= helpers
    @staticmethod
    def _selection_open(a: Analysis) -> bool:
        """Prepared (Phase 7 done) and not running."""
        return a.prepared_at is not None and a.status in (
            AnalysisStatus.PREPARED.value, AnalysisStatus.ANALYZED.value, AnalysisStatus.COMPLETED.value,
            AnalysisStatus.FAILED.value, AnalysisStatus.CANCELLED.value)

    def _submit(self, analysis_id: str) -> None:
        self.runner.submit(f"analysis:{analysis_id}", self.run_pipeline, analysis_id)
        self.session.expire_all()  # the job uses its own session

    def _catalog_info(self, entity_type: str) -> dict[str, object]:
        rows = [r for r in self.session.scalars(select(Requirement).where(Requirement.active.is_(True)))
                if entity_type in (r.entity_types or [])]
        last = self.session.scalars(select(AuditEvent).where(
            AuditEvent.event_type == AuditEventType.REQ_CATALOG_IMPORTED.value).order_by(AuditEvent.id.desc())).first()
        return {"applicable": len(rows), "elements_status": dict(Counter(r.elements_status for r in rows)),
                "last_import_at": last.created_at.isoformat() if last else None,
                "sources": last.details.get("sources", []) if last else []}

    def _purge_document(self, doc: CompanyDocument, *, reason: str) -> None:
        self.storage.delete_upload(doc.stored_filename)
        self.storage.delete_processed(doc.processed_filename)
        record_event(self.session, AuditEventType.DOC_FILE_DELETED, entity_type="document", entity_id=doc.id,
                     details={"reason": reason, "filename": doc.filename, "checksum_sha256": doc.checksum_sha256})
        self.session.delete(doc)

    def _require(self, analysis_id: str) -> Analysis:
        a = self.session.get(Analysis, analysis_id)
        if a is None:
            raise NotFoundError("Analisi non trovata.")
        return a

    def _require_document(self, document_id: str) -> CompanyDocument:
        d = self.session.get(CompanyDocument, document_id)
        if d is None:
            raise NotFoundError("Documento non trovato.")
        return d

    @staticmethod
    def _document_out(d: CompanyDocument) -> DocumentOut:
        return DocumentOut(
            id=d.id, filename=d.filename, file_format=d.file_format, mime_type=d.mime_type, size_bytes=d.size_bytes,
            checksum_sha256=d.checksum_sha256, status=d.status, status_message=d.status_message,
            error_code=d.error_code, parser_name=d.parser_name, parser_version=d.parser_version,
            detected_title=d.detected_title, page_count=d.page_count, block_count=d.block_count,
            section_count=d.section_count, table_count=d.table_count, warnings=d.warnings or [],
            chunk_count=d.chunk_count, structure=d.structure, created_at=d.created_at, parsed_at=d.parsed_at,
            file_available=d.stored_filename is not None, analysis_id=d.link.analysis_id if d.link else None,
        )

    @staticmethod
    def _summary(a: Analysis) -> AnalysisSummary:
        return AnalysisSummary(
            id=a.id, title=a.title, company_name=a.company_name, project_name=a.project_name,
            entity_type=a.entity_type, status=a.status, stage=a.stage, progress_message=a.progress_message,
            error_message=a.error_message, document_count=len(a.documents), summary=a.summary or {},
            created_at=a.created_at, prepared_at=a.prepared_at, finished_at=a.finished_at,
        )

