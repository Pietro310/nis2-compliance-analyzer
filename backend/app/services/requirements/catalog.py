"""Requirements Catalog import (spec §17): deterministic, no LLM.

Sources (Knowledge Base, active, current version processed):
* structured datasets — document_type `security_measures_dataset` (ACN "Modalità e specifiche"
  XLSX): one row per measure point (Codice, Punto, Requisito, Descrizione, Categoria,
  Funzione, Ambiti politiche) and one row per significant-incident type (Codice IS-n, Descrizione);
* authoritative texts — document_type `security_measures` / `significant_incidents`
  (ACN annexes, PDF): used for the citation (page, section, block, chunk) of each requirement.

Rules
* One catalog requirement per measure POINT ("GV.RR-02.4") and per incident type ("IS-2").
* Applicability = entity types whose dataset lists the item. When the text differs between
  entity types, one variant per entity type is created (never merged).
* Re-import is idempotent: unchanged items are untouched; if the source text changes, the
  text is updated and validated/proposed elements are flagged `needs_revalidation`
  (kept, never silently discarded); items no longer in the sources are deactivated.
"""

from __future__ import annotations

import hashlib
import logging
import re
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.enums import AuditEventType, KnowledgeStatus
from app.models.index import KnowledgeChunk
from app.models.knowledge import KnowledgeDocument, KnowledgeVersion, utcnow
from app.models.requirements import Requirement
from app.services.audit import record_event
from app.services.knowledge.storage import FileStorage
from app.services.parsers.models import BlockType, DocumentContent, Section

logger = logging.getLogger(__name__)

DATASET_TYPE = "security_measures_dataset"
ANNEX_TYPES = ("security_measures", "significant_incidents")
ENTITY_ORDER = ("essenziale", "importante")
MEASURE_RE = re.compile(r"^[A-Z]{2}\.[A-Z]{2,3}-\d{2}$")
INCIDENT_RE = re.compile(r"^IS-\d{1,2}$")
CODE_IN_TITLE = re.compile(r"\(([A-Z]{2}\.[A-Z]{2,3})\)")


def text_sha(text: str) -> str:
    return hashlib.sha256(" ".join(text.split()).encode("utf-8")).hexdigest()


def short_title(text: str, limit: int = 140) -> str:
    first = re.split(r"(?<=[.;:])\s", text.strip(), maxsplit=1)[0]
    if len(first) <= limit:
        return first.rstrip(":;")
    return first[:limit].rsplit(" ", 1)[0].rstrip(",;:") + "…"


@dataclass
class _Item:
    key: tuple[str, int | None]
    kind: str
    texts: dict[str, str] = field(default_factory=dict)  # entity -> requirement text
    cells: dict[str, dict[str, str]] = field(default_factory=dict)  # entity -> row cells
    structured: list[dict[str, Any]] = field(default_factory=list)


@dataclass
class _Citation:
    document_id: str
    version_id: str
    version: str
    section: str | None
    page: int | None
    label: str | None
    chunk_id: str | None


@dataclass
class ImportReport:
    created: int = 0
    updated: int = 0
    unchanged: int = 0
    deactivated: int = 0
    needs_revalidation: int = 0
    warnings: list[str] = field(default_factory=list)
    sources: list[dict[str, str]] = field(default_factory=list)


class CatalogBuilder:
    def __init__(self, session: Session, storage: FileStorage) -> None:
        self.session = session
        self.storage = storage

    # ----------------------------------------------------------------- sources
    def _sources(self, types: tuple[str, ...]) -> list[tuple[KnowledgeDocument, KnowledgeVersion, DocumentContent]]:
        out = []
        docs = self.session.scalars(select(KnowledgeDocument).where(
            KnowledgeDocument.document_type.in_(types), KnowledgeDocument.active.is_(True)))
        for doc in docs:
            v = doc.current_version
            if v is None or v.status not in (KnowledgeStatus.PARSED.value, KnowledgeStatus.INDEXED.value) \
                    or not v.processed_filename:
                continue
            out.append((doc, v, self.storage.read_processed(v.processed_filename)))
        return out

    def _collect_items(self, report: ImportReport) -> dict[tuple[str, int | None], _Item]:
        items: dict[tuple[str, int | None], _Item] = {}
        datasets = self._sources((DATASET_TYPE,))
        if not datasets:
            report.warnings.append(f"Nessuna fonte attiva di tipo '{DATASET_TYPE}' (XLSX ACN) elaborata.")
        for doc, version, content in datasets:
            if len(doc.entity_types) != 1:
                report.warnings.append(f"{doc.document_id}: il dataset deve riferirsi a un solo tipo di soggetto "
                                       f"(trovati: {doc.entity_types or 'tutti'}); ignorato.")
                continue
            entity = doc.entity_types[0]
            report.sources.append({"document_id": doc.document_id, "version": version.version, "role": "dataset"})
            for b in content.blocks:
                if b.type is not BlockType.SHEET_ROW:
                    continue
                cells: dict[str, str] = b.attrs.get("cells", {})
                code = (cells.get("Codice") or "").strip()
                if MEASURE_RE.match(code) and cells.get("Punto") and cells.get("Requisito"):
                    try:
                        key: tuple[str, int | None] = (code, int(float(cells["Punto"])))
                    except ValueError:
                        report.warnings.append(f"{doc.document_id} {b.location.label()}: punto non numerico")
                        continue
                    kind, text = "security_measure", cells["Requisito"]
                elif INCIDENT_RE.match(code) and cells.get("Descrizione") and not cells.get("Punto"):
                    key, kind, text = (code, None), "significant_incident", cells["Descrizione"]
                else:
                    continue
                item = items.setdefault(key, _Item(key=key, kind=kind))
                item.texts[entity] = text.strip()
                item.cells[entity] = cells
                item.structured.append({"document_id": doc.document_id, "version_id": version.id,
                                        "version": version.version, "entity_type": entity,
                                        "sheet": b.location.sheet, "cell_range": b.location.cell_range,
                                        "citation": b.location.label()})
        return items

    # --------------------------------------------------------------- citations
    def _annex_index(self, report: ImportReport) -> dict[str, dict[tuple[str, int | None], _Citation]]:
        """entity -> (code, point) -> citation in the authoritative annex."""
        index: dict[str, dict[tuple[str, int | None], _Citation]] = {}
        self._structure: dict[str, dict[str, str]] = {}  # category code -> {name, function}
        for doc, version, content in self._sources(ANNEX_TYPES):
            report.sources.append({"document_id": doc.document_id, "version": version.version, "role": "citation"})
            chunks = list(self.session.scalars(select(KnowledgeChunk).where(KnowledgeChunk.version_id == version.id)
                                               .order_by(KnowledgeChunk.chunk_index.desc())))
            chunk_by_req = {(c.payload or {}).get("requirement_id"): c.id for c in chunks}
            # Incident types sit in a table chunk without requirement_id: link the chunk that lists the code.
            chunk_by_code = {i: c.id for c in chunks for i in (c.payload or {}).get("identifiers", [])}
            sections = {s.id: s for s in content.sections}
            self._learn_structure(content.sections, sections)
            entries: dict[tuple[str, int | None], _Citation] = {}
            for s in content.sections:
                if MEASURE_RE.match(s.title):
                    entries[(s.title, None)] = _Citation(doc.document_id, version.id, version.version,
                                                         s.path[-1], s.location.page, s.location.label(),
                                                         chunk_by_req.get(s.title))
            for b in content.blocks:
                sec = sections.get(b.section_id or "")
                if sec and MEASURE_RE.match(sec.title) and b.type is BlockType.LIST_ITEM and b.number \
                        and b.number.rstrip(".").isdigit():
                    entries[(sec.title, int(b.number.rstrip(".")))] = _Citation(
                        doc.document_id, version.id, version.version, sec.path[-1], b.location.page,
                        b.location.label(), chunk_by_req.get(sec.title))
                if b.type is BlockType.TABLE:
                    for code in b.identifiers:
                        if INCIDENT_RE.match(code):
                            entries.setdefault((code, None), _Citation(
                                doc.document_id, version.id, version.version,
                                b.location.section_path[-1] if b.location.section_path else None,
                                b.location.page, b.location.label(), chunk_by_code.get(code)))
            for entity in doc.entity_types or list(ENTITY_ORDER):
                index.setdefault(entity, {}).update(entries)
        return index

    def _learn_structure(self, all_sections: list[Section], by_id: dict[str, Section]) -> None:
        """Category names and their function from annex headings: '1.3 Ruoli, … (GV.RR)' under '1 GOVERNO (GOVERN)'."""
        for s in all_sections:
            m = CODE_IN_TITLE.search(s.title)
            if m:
                parent = by_id.get(s.parent_id or "")
                self._structure.setdefault(m.group(1), {
                    "name": s.title[: m.start()].strip().rstrip(":"),
                    "function": parent.title if parent else "",
                })

    # ------------------------------------------------------------------ import
    def run(self) -> ImportReport:
        report = ImportReport()
        items = self._collect_items(report)
        citations = self._annex_index(report)
        existing = {(r.requirement_id, r.variant): r for r in self.session.scalars(select(Requirement))}
        seen: set[tuple[str, str]] = set()

        for (code, point), item in sorted(items.items(), key=lambda kv: (kv[0][0], kv[0][1] or 0)):
            entities = [e for e in ENTITY_ORDER if e in item.texts]
            distinct = {text_sha(t) for t in item.texts.values()}
            variants = [("", entities)] if len(distinct) == 1 else [(e, [e]) for e in entities]
            for variant, ents in variants:
                rid = f"{code}.{point}" if point is not None else code
                text = item.texts[ents[0]]
                cells = item.cells[ents[0]]
                cite = next((citations.get(e, {}).get((code, point)) or citations.get(e, {}).get((code, None))
                             for e in ents if citations.get(e, {}).get((code, point)) or
                             citations.get(e, {}).get((code, None))), None)
                if cite is None:
                    report.warnings.append(f"{rid}: nessuna citazione trovata negli Allegati (fonte vincolante).")
                category = cells.get("Categoria") or (code.rsplit("-", 1)[0] if item.kind == "security_measure"
                                                      else "IS")
                structure = getattr(self, "_structure", {}).get(category, {})
                if item.kind == "significant_incident":
                    structure = {"name": "Incidenti significativi", "function": ""}
                fields: dict[str, Any] = {
                    "kind": item.kind,
                    "measure_code": code,
                    "point": point,
                    "function_code": cells.get("Funzione") or None,
                    "function_name": structure.get("function") or None,
                    "category_code": category,
                    "category_name": structure.get("name") or None,
                    "title": short_title(text),
                    "description": text,
                    "measure_description": cells.get("Descrizione") if item.kind == "security_measure" else None,
                    "entity_types": ents,
                    "policy_domains": [cells["Ambiti politiche"]] if cells.get("Ambiti politiche") else [],
                    "source_document_id": cite.document_id if cite else None,
                    "source_version_id": cite.version_id if cite else None,
                    "source_version": cite.version if cite else None,
                    "source_section": cite.section if cite else None,
                    "source_page": cite.page if cite else None,
                    "source_citation": cite.label if cite else None,
                    "source_chunk_id": cite.chunk_id if cite else None,
                    "structured_sources": [s for s in item.structured if s["entity_type"] in ents],
                }
                sha = text_sha(text)
                seen.add((rid, variant))
                row = existing.get((rid, variant))
                if row is None:
                    self.session.add(Requirement(requirement_id=rid, variant=variant, source_text_sha256=sha,
                                                 active=True, **fields))
                    report.created += 1
                    continue
                changed = row.source_text_sha256 != sha
                meta_changed = any(getattr(row, k) != v for k, v in fields.items())
                if not changed and not meta_changed and row.active:
                    report.unchanged += 1
                    continue
                for k, v in fields.items():
                    setattr(row, k, v)
                row.active = True
                if changed:
                    row.source_text_sha256 = sha
                    if row.elements_status in ("draft", "validated"):
                        row.elements_status = "needs_revalidation"
                        row.status_note = "Il testo del requisito è cambiato nella fonte: rivedere gli elementi."
                        report.needs_revalidation += 1
                report.updated += 1

        for key, row in existing.items():
            if key not in seen and row.active:
                row.active = False
                row.status_note = "Non più presente nelle fonti ufficiali importate: disattivato (storico conservato)."
                report.deactivated += 1

        record_event(self.session, AuditEventType.REQ_CATALOG_IMPORTED, entity_type="requirements_catalog",
                     entity_id="catalog", details={
                         "created": report.created, "updated": report.updated, "unchanged": report.unchanged,
                         "deactivated": report.deactivated, "needs_revalidation": report.needs_revalidation,
                         "sources": report.sources, "warnings": report.warnings[:50],
                         "imported_at": utcnow().isoformat()})
        self.session.commit()
        logger.info("Catalog import: %s", report)
        return report
