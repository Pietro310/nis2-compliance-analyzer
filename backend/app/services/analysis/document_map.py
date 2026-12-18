"""Document map: what the catalog expects for a requirement, and the temporal/structural context
of the analysed documents, in the form used by the prompt (text) and by the Requirements Engine (data)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.analysis import AnalysisDocument
from app.models.requirements import CatalogDocument

TEMPORAL_ROLES = {"issue": "emissione", "last_update": "ultimo aggiornamento/verifica",
                  "next_review": "prossimo riesame/validità", "deadline": "scadenza di un'attività",
                  "approval": "approvazione"}
VALIDITY_ANOMALIES = ("review_overdue", "stale", "future_event", "impossible_date")


@dataclass
class DocumentMap:
    by_code: dict[str, CatalogDocument] = field(default_factory=dict)

    @classmethod
    def load(cls, session: Session) -> DocumentMap:
        return cls({c.code: c for c in session.scalars(select(CatalogDocument).order_by(CatalogDocument.code))})

    def expected(self, requirement_id: str, entity_type: str) -> list[dict[str, Any]]:
        return [{"code": c.code, "title": c.title, "doc_type": c.doc_type}
                for c in self.by_code.values() if requirement_id in c.requirements_for(entity_type)]

    def entry(self, code: str | None) -> dict[str, Any] | None:
        c = self.by_code.get(code or "")
        return {"code": c.code, "title": c.title, "doc_type": (c.doc_type or "").lower() or None,
                "category": c.category} if c else None


def catalog_context(dmap: DocumentMap, requirement_id: str, entity_type: str, links: list[AnalysisDocument]
                    ) -> tuple[str, list[dict[str, Any]], bool, set[str]]:
    """(prompt text, expected documents, requirement assigned to an analysed document, analysed codes)."""
    expected = dmap.expected(requirement_id, entity_type)
    codes = {link.catalog_code for link in links if link.catalog_code}
    listed = any(d["code"] in codes for d in expected)
    if not dmap.by_code:
        return "(catalogo documenti non disponibile)", [], False, codes
    lines = ["Documenti previsti dal catalogo per questo requisito: "
             + ("; ".join(f"{d['code']} – {d['title']} ({d['doc_type'] or '?'})" for d in expected) or "nessuno")]
    for link in links:
        e = dmap.entry(link.catalog_code)
        name = link.document.filename
        lines.append(f"Documento analizzato «{name}»: " + (f"{e['code']} – {e['title']} (tipologia {e['doc_type']})"
                                                           if e else "non associato a un documento del catalogo"))
    lines.append("Il documento analizzato È tra quelli previsti per il requisito (relazione PRIMARIO)." if listed
                 else "Il documento analizzato NON è tra quelli previsti per il requisito: la relazione può essere "
                      "SECONDARIO, CORRELATO o FUORI_AMBITO, mai PRIMARIO.")
    return "\n".join(lines), expected, listed, codes


def temporal_context(links: list[AnalysisDocument]) -> tuple[str, bool, list[str], set[str]]:
    """(prompt text, validity problem, short reasons, ambiguous table block ids)."""
    lines: list[str] = []
    problem = False
    reasons: list[str] = []
    ambiguous: set[str] = set()
    for link in links:
        c = link.checks or {}
        if not c:
            continue
        name = link.document.filename
        facts = [f for f in c.get("facts", []) if f["role"] in TEMPORAL_ROLES]
        seen: set[tuple[str, str]] = set()
        for f in facts:
            key = (f["role"], f["value"])
            if key in seen or len(seen) >= 8:
                continue
            seen.add(key)
            lines.append(f"- {name}: {TEMPORAL_ROLES[f['role']]} «{f['text']}» ({f['citation']})")
        if c.get("declared_frequency"):
            lines.append(f"- {name}: frequenza di aggiornamento dichiarata: {c['declared_frequency']}")
        for an in c.get("anomalies", []):
            lines.append(f"- ANOMALIA {name}: {an['message']}")
            if an["type"] in VALIDITY_ANOMALIES:
                problem = True
                reasons.append(an["message"].split(":")[0] if an["type"] != "review_overdue" else "riesame scaduto")
        ambiguous |= set(c.get("ambiguous_table_blocks", []))
    if not lines:
        return "(nessuna data o anomalia rilevata dal sistema)", False, [], ambiguous
    return "\n".join(lines), problem, list(dict.fromkeys(reasons)), ambiguous
