"""Requirements Catalog administration: import, browse, edit, validate, AI proposals."""

from __future__ import annotations

import logging
import uuid
from collections import Counter
from collections.abc import Callable
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.errors import AppError, InvalidStateError, NotFoundError, ValidationFailedError
from app.models.audit import AuditEvent
from app.models.enums import AuditEventType
from app.models.knowledge import KnowledgeDocument, utcnow
from app.models.requirements import Requirement
from app.schemas.requirements import (
    CatalogImportOut,
    CatalogStats,
    ElementIn,
    ElementOut,
    ProposeRequest,
    RequirementDetail,
    RequirementSummary,
    RequirementUpdate,
)
from app.services.audit import record_event
from app.services.job_store import JobStore
from app.services.jobs import JobRunner
from app.services.knowledge.storage import FileStorage
from app.services.llm.base import LLMProvider
from app.services.requirements.catalog import ANNEX_TYPES, DATASET_TYPE, CatalogBuilder
from app.services.requirements.document_catalog import (
    documents_for_requirement,
    import_document_catalog,
    normalize_requirement_code,
)
from app.services.requirements.elements import ElementProposer, is_grounded

logger = logging.getLogger(__name__)
PROPOSE_JOB = "requirements.propose_elements"


def _elements_out(items: list[dict[str, Any]], text: str) -> list[ElementOut]:
    return [ElementOut(id=e["id"], name=e["name"], description=e.get("description", ""),
                       evidence_quote=e.get("evidence_quote"), origin=e.get("origin", "human"),
                       created_at=e.get("created_at"),
                       grounded=bool(e.get("evidence_quote")) and is_grounded(e["evidence_quote"], text))
            for e in items]


class RequirementsService:
    def __init__(
        self,
        session: Session,
        settings: Settings,
        storage: FileStorage,
        llm: LLMProvider,
        llm_runner: JobRunner,
        session_factory: Callable[[], Session],
    ) -> None:
        self.session = session
        self.settings = settings
        self.storage = storage
        self.llm = llm
        self.llm_runner = llm_runner
        self.sessions = session_factory
        self.jobs = JobStore(session_factory)

    # ================================================================== queries
    def list(
        self, *, entity_type: str | None = None, function_code: str | None = None, kind: str | None = None,
        elements_status: str | None = None, active: bool | None = True, q: str | None = None,
    ) -> list[RequirementSummary]:
        stmt = select(Requirement)
        if active is not None:
            stmt = stmt.where(Requirement.active.is_(active))
        for col, val in ((Requirement.function_code, function_code), (Requirement.kind, kind),
                         (Requirement.elements_status, elements_status)):
            if val:
                stmt = stmt.where(col == val)
        rows = list(self.session.scalars(stmt))
        if entity_type:
            rows = [r for r in rows if entity_type in r.entity_types]
        if q:
            needle = normalize_requirement_code(q.strip()).casefold()  # "GV.RR-02/1" == "GV.RR-02.1"
            rows = [r for r in rows if needle in f"{r.requirement_id} {r.title} {r.description} "
                                                 f"{r.category_name or ''}".casefold()]
        rows.sort(key=lambda r: (r.kind != "security_measure", r.measure_code, r.point or 0, r.variant))
        return [self._summary(r) for r in rows]

    def get(self, row_id: str) -> RequirementDetail:
        return self._detail(self._require(row_id))

    def stats(self) -> CatalogStats:
        rows = list(self.session.scalars(select(Requirement)))
        active = [r for r in rows if r.active]
        last = self.session.scalars(select(AuditEvent).where(
            AuditEvent.event_type == AuditEventType.REQ_CATALOG_IMPORTED.value).order_by(AuditEvent.id.desc())).first()
        changed: list[str] = []
        if last is not None:
            used = {s["document_id"]: s["version"] for s in last.details.get("sources", [])}
            docs = self.session.scalars(select(KnowledgeDocument).where(
                KnowledgeDocument.document_type.in_((DATASET_TYPE, *ANNEX_TYPES)), KnowledgeDocument.active.is_(True)))
            for d in docs:
                cur = d.current_version
                if cur and used.get(d.document_id) != cur.version:
                    changed.append(d.document_id)
        return CatalogStats(
            total=len(rows), active=len(active),
            by_kind=dict(Counter(r.kind for r in active)),
            by_elements_status=dict(Counter(r.elements_status for r in active)),
            by_function=dict(Counter(r.function_code or "—" for r in active)),
            applicable_essenziale=sum(1 for r in active if "essenziale" in r.entity_types),
            applicable_importante=sum(1 for r in active if "importante" in r.entity_types),
            last_import_at=last.created_at.isoformat() if last else None,
            sources_changed_since_import=sorted(changed),
        )

    # ================================================================= commands
    def import_catalog(self) -> CatalogImportOut:
        report = CatalogBuilder(self.session, self.storage).run()
        docs = import_document_catalog(self.session, self.storage)
        self.session.commit()
        return CatalogImportOut(**report.__dict__, document_catalog=docs.__dict__)

    def update(self, row_id: str, patch: RequirementUpdate) -> RequirementDetail:
        req = self._require(row_id)
        changes: dict[str, Any] = {}
        if patch.clear_severity:
            changes["severity"] = {"from": req.severity, "to": None}
            req.severity = None
        elif patch.severity is not None and patch.severity != req.severity:
            changes["severity"] = {"from": req.severity, "to": patch.severity}
            req.severity = patch.severity
        if patch.active is not None and patch.active != req.active:
            changes["active"] = {"from": req.active, "to": patch.active}
            req.active = patch.active
        elements_changed = False
        for field in ("mandatory_elements", "expected_evidence"):
            incoming = getattr(patch, field)
            if incoming is None:
                continue
            merged = self._merge_elements(getattr(req, field), incoming)
            if merged != getattr(req, field):
                changes[field] = {"from": len(getattr(req, field)), "to": len(merged)}
                setattr(req, field, merged)
                elements_changed = True
        if elements_changed:
            was_validated = req.elements_status == "validated"
            req.elements_status = "draft" if (req.mandatory_elements or req.expected_evidence) else "none"
            req.validated_by = req.validated_at = None
            if was_validated:
                req.status_note = "Elementi modificati dopo la validazione: validare di nuovo."
        if changes:
            record_event(self.session, AuditEventType.REQ_UPDATED, entity_type="requirement",
                         entity_id=req.requirement_id, details={"variant": req.variant, "changes": changes})
        self.session.commit()
        return self._detail(req)

    def validate(self, row_id: str, note: str | None) -> RequirementDetail:
        req = self._require(row_id)
        if not req.mandatory_elements:
            raise ValidationFailedError("Per validare serve almeno un elemento obbligatorio.")
        req.elements_status = "validated"
        req.validated_by = "local-user"
        req.validated_at = utcnow()
        req.validation_note = note
        req.status_note = None
        record_event(self.session, AuditEventType.REQ_VALIDATED, entity_type="requirement",
                     entity_id=req.requirement_id, details={
                         "variant": req.variant, "mandatory": [e["name"] for e in req.mandatory_elements],
                         "evidence": [e["name"] for e in req.expected_evidence],
                         "origins": dict(Counter(e.get("origin")
                                                 for e in req.mandatory_elements + req.expected_evidence)),
                         "note": note})
        self.session.commit()
        return self._detail(req)

    def propose(self, request: ProposeRequest) -> str:
        """Queue an AI proposal job (single or bulk). Returns the job id."""
        stmt = select(Requirement).where(Requirement.active.is_(True))
        rows = list(self.session.scalars(stmt))
        if request.requirement_ids:
            wanted = set(request.requirement_ids)
            rows = [r for r in rows if r.id in wanted]
            if len(rows) != len(wanted):
                raise NotFoundError("Uno o più requisiti non trovati o non attivi.")
        if request.entity_type:
            rows = [r for r in rows if request.entity_type in r.entity_types]
        if request.only_missing and not request.requirement_ids:
            rows = [r for r in rows if r.elements_status in ("none", "needs_revalidation")]
        if not request.force:
            skipped = [r for r in rows if r.elements_status == "validated"]
            if request.requirement_ids and skipped:
                raise InvalidStateError("Il requisito ha elementi già validati: confermare esplicitamente per "
                                        "sostituirli con una nuova proposta.")
            rows = [r for r in rows if r.elements_status != "validated"]
        rows.sort(key=lambda r: (r.measure_code, r.point or 0, r.variant))
        if request.limit:
            rows = rows[: request.limit]
        if not rows:
            raise InvalidStateError("Nessun requisito da elaborare con i criteri indicati.")
        ids = [r.id for r in rows]
        job_id = self.jobs.create(PROPOSE_JOB, len(ids), request.model_dump() | {"count": len(ids)})
        self.llm_runner.submit(f"{PROPOSE_JOB}:{job_id}", self._propose_job, job_id, ids, request.force)
        return job_id

    def _propose_job(self, job_id: str, ids: list[str], force: bool) -> None:
        self.jobs.start(job_id)
        done = failed = 0
        errors: list[str] = []
        for row_id in ids:
            if self.jobs.cancel_requested(job_id):
                self.jobs.finish(job_id, "CANCELLED", f"Annullato dopo {done} requisiti.",
                                 {"errors": errors[:20]})
                return
            with self.sessions() as s:
                req = s.get(Requirement, row_id)
                label = req.requirement_id if req else row_id
                try:
                    if req is not None:
                        ElementProposer(s, self.settings, self.llm).propose(req, force=force)
                except AppError as exc:
                    failed += 1
                    errors.append(f"{label}: {exc.message}")
                except Exception as exc:  # noqa: BLE001 - one failure must not stop the batch
                    logger.exception("Proposal failed for %s", label)
                    failed += 1
                    errors.append(f"{label}: errore inatteso {type(exc).__name__}")
            done += 1
            self.jobs.progress(job_id, done=done, failed=failed, message=f"Ultimo: {label}")
        status = "COMPLETED" if failed < len(ids) else "FAILED"
        self.jobs.finish(job_id, status, f"{done - failed} proposte, {failed} errori.", {"errors": errors[:50]})

    # ================================================================== helpers
    @staticmethod
    def _merge_elements(current: list[dict[str, Any]], incoming: list[ElementIn]) -> list[dict[str, Any]]:
        """Unchanged items keep their origin (ai/human); new or edited items become origin 'human'."""
        by_id = {e["id"]: e for e in current}
        out: list[dict[str, Any]] = []
        for item in incoming:
            quote = (item.evidence_quote or "").strip() or None
            prev = by_id.get(item.id or "")
            if prev and prev["name"] == item.name.strip() and prev.get("description", "") == item.description.strip() \
                    and (prev.get("evidence_quote") or None) == quote:
                out.append(prev)
                continue
            out.append({"id": prev["id"] if prev else uuid.uuid4().hex[:12], "name": item.name.strip(),
                        "description": item.description.strip(), "evidence_quote": quote, "origin": "human",
                        "created_at": utcnow().isoformat()})
        return out

    def _require(self, row_id: str) -> Requirement:
        req = self.session.get(Requirement, row_id)
        if req is None:
            raise NotFoundError("Requisito non trovato.")
        return req

    @staticmethod
    def _summary(r: Requirement) -> RequirementSummary:
        return RequirementSummary(
            id=r.id, requirement_id=r.requirement_id, variant=r.variant, kind=r.kind, measure_code=r.measure_code,
            point=r.point, function_code=r.function_code, category_code=r.category_code,
            category_name=r.category_name, title=r.title, entity_types=r.entity_types,
            policy_domains=r.policy_domains, source_document_id=r.source_document_id,
            source_citation=r.source_citation, elements_status=r.elements_status,
            mandatory_count=len(r.mandatory_elements), evidence_count=len(r.expected_evidence),
            severity=r.severity, active=r.active,
        )

    def _detail(self, r: Requirement) -> RequirementDetail:
        return RequirementDetail(
            **self._summary(r).model_dump(), function_name=r.function_name, description=r.description,
            measure_description=r.measure_description, sectors=r.sectors, source_version_id=r.source_version_id,
            source_version=r.source_version, source_section=r.source_section, source_page=r.source_page,
            source_chunk_id=r.source_chunk_id, structured_sources=r.structured_sources,
            mandatory_elements=_elements_out(r.mandatory_elements, r.description),
            expected_evidence=_elements_out(r.expected_evidence, r.description),
            elements_proposal=r.elements_proposal, validated_by=r.validated_by, validated_at=r.validated_at,
            validation_note=r.validation_note, status_note=r.status_note,
            catalog_documents=[{"code": c.code, "title": c.title, "doc_type": c.doc_type,
                                "board_approval": c.board_approval, "review": c.review,
                                "entity_types": [e for e in ("essenziale", "importante")
                                                 if r.requirement_id in c.requirements_for(e)]}
                               for c in documents_for_requirement(self.session, r.requirement_id)],
            created_at=r.created_at,
            updated_at=r.updated_at,
        )
