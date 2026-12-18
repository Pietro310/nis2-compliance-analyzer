"""NIS2 document catalog: the map "company document -> requirement points" (deterministic import).

Source: the active Knowledge Base source with document_type `document_catalog` (XLSX, sheet
"Catalogo documenti"): one row per expected company document (Codice, Categoria, Nome documento,
Tipo, Natura, Applicabilità, Requisiti soddisfatti essenziali/importanti, Approvazione CdA,
Riesame, Contenuto minimo, Note). Requirement points are written "GV.RR-02/1" in the catalog and
"GV.RR-02.1" in the platform: the conversion is exact (verified: all 116 codes exist, same text).

The catalog is an internal mapping: it orients the classification of company documents and tells
which requirements a document is responsible for. It is NEVER used as regulatory evidence.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from typing import Any

import openpyxl
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.enums import KnowledgeStatus
from app.models.knowledge import KnowledgeDocument, utcnow
from app.models.requirements import CatalogDocument, Requirement
from app.services.knowledge.storage import FileStorage

logger = logging.getLogger(__name__)

CATALOG_DOCUMENT_TYPE = "document_catalog"
SHEET = "Catalogo documenti"
_POINT = re.compile(r"\b([A-Z]{2}\.[A-Z]{2,3}-\d{2})\s*[/.]\s*(\d{1,2})\b")
DOC_CODE_RE = re.compile(r"\b([A-Z]{2,4}-\d{2})\b")
HEADERS = {
    "code": "codice", "category": "categoria", "title": "nome documento", "doc_type": "tipo", "nature": "natura",
    "applicability": "applicabilit", "ess": "essenziali", "imp": "importanti", "board": "approvazione",
    "review": "riesame", "minimum": "contenuto minimo", "notes": "note",
}


def normalize_requirement_code(text: str) -> str:
    """'GV.RR-02/1' or 'GV.RR-02 / 1' -> 'GV.RR-02.1' (other text unchanged)."""
    return _POINT.sub(lambda m: f"{m.group(1)}.{m.group(2)}", text)


def parse_points(cell: Any) -> list[str]:
    return list(dict.fromkeys(f"{m.group(1)}.{m.group(2)}" for m in _POINT.finditer(str(cell or ""))))


@dataclass
class DocumentCatalogReport:
    source_document_id: str | None = None
    source_version: str | None = None
    created: int = 0
    updated: int = 0
    removed: int = 0
    unknown_requirements: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def _column_map(header: tuple[Any, ...]) -> dict[str, int]:
    names = [str(h or "").strip().lower() for h in header]
    out: dict[str, int] = {}
    for key, needle in HEADERS.items():
        for i, n in enumerate(names):
            if needle in n and i not in out.values():
                if key == "doc_type" and n != "tipo":
                    continue
                out[key] = i
                break
    return out


def import_document_catalog(session: Session, storage: FileStorage) -> DocumentCatalogReport:
    report = DocumentCatalogReport()
    doc = session.scalar(select(KnowledgeDocument).where(
        KnowledgeDocument.document_type == CATALOG_DOCUMENT_TYPE, KnowledgeDocument.active.is_(True)))
    version = doc.current_version if doc else None
    if doc is None or version is None or version.status not in (KnowledgeStatus.PARSED.value,
                                                                 KnowledgeStatus.INDEXED.value):
        report.warnings.append("Catalogo documenti non presente o non elaborato nella normativa: importazione saltata.")
        return report
    report.source_document_id, report.source_version = doc.document_id, version.version
    wb = openpyxl.load_workbook(storage.kb_path(version.stored_filename), read_only=True, data_only=True)
    if SHEET not in wb.sheetnames:
        report.warnings.append(f"Foglio «{SHEET}» non trovato nel catalogo documenti.")
        return report
    rows = list(wb[SHEET].iter_rows(values_only=True))
    cols = _column_map(rows[0]) if rows else {}
    if not {"code", "title"} <= cols.keys():
        report.warnings.append("Intestazioni del catalogo documenti non riconosciute "
                               "(servono Codice e Nome documento).")
        return report

    def cell(row: tuple[Any, ...], key: str) -> str | None:
        i = cols.get(key)
        v = row[i] if i is not None and i < len(row) else None
        return str(v).strip() if v not in (None, "") else None

    known = set(session.scalars(select(Requirement.requirement_id).where(Requirement.active.is_(True))))
    existing = {c.code: c for c in session.scalars(select(CatalogDocument))}
    seen: set[str] = set()
    for row in rows[1:]:
        code = cell(row, "code")
        if not code or not DOC_CODE_RE.fullmatch(code):
            continue
        seen.add(code)
        ess, imp = parse_points(cell(row, "ess")), parse_points(cell(row, "imp"))
        report.unknown_requirements += [r for r in ess + imp if known and r not in known]
        values = dict(
            category=cell(row, "category"), title=cell(row, "title") or code, doc_type=cell(row, "doc_type"),
            nature=cell(row, "nature"), applicability=cell(row, "applicability"),
            requirements_essenziale=ess, requirements_importante=imp,
            board_approval=(cell(row, "board") or "").lower().startswith("s") if cell(row, "board") else None,
            review=normalize_requirement_code(cell(row, "review") or "") or None,
            minimum_content=cell(row, "minimum"), notes=normalize_requirement_code(cell(row, "notes") or "") or None,
            source_document_id=doc.document_id, source_version=version.version,
        )
        current = existing.get(code)
        if current is None:
            session.add(CatalogDocument(code=code, **values))
            report.created += 1
        elif any(getattr(current, k) != v for k, v in values.items()):
            for k, v in values.items():
                setattr(current, k, v)
            current.imported_at = utcnow()
            report.updated += 1
    for code, c in existing.items():
        if code not in seen:
            session.delete(c)
            report.removed += 1
    report.unknown_requirements = sorted(set(report.unknown_requirements))
    if report.unknown_requirements:
        report.warnings.append("Requisiti citati dal catalogo documenti ma assenti dal catalogo requisiti: "
                               + ", ".join(report.unknown_requirements[:20]))
    session.flush()
    logger.info("Document catalog imported: %s", report)
    return report


def documents_for_requirement(session: Session, requirement_id: str, entity_type: str | None = None
                              ) -> list[CatalogDocument]:
    """Catalog documents that serve a requirement point (for an entity type, or for any)."""
    out = []
    for c in session.scalars(select(CatalogDocument).order_by(CatalogDocument.code)):
        reqs = c.requirements_for(entity_type) if entity_type else c.requirements_essenziale + c.requirements_importante
        if requirement_id in reqs:
            out.append(c)
    return out
