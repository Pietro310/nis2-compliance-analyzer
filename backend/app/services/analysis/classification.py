"""Document classification and topic extraction (spec §20, §24).

The LLM (prompt `document_classification`) sees an excerpt of the document (outline +
section openings) and proposes:

* the document type (policy, procedure, plan, register, …) with an operational confidence;
* the security topics it covers, chosen ONLY from the policy domains of the requirements
  catalog (a) … p)), each with a verbatim quote of the excerpt.

Every topic quote is checked (grounding): a topic whose quote is not in the excerpt, or
whose domain is not in the catalog vocabulary, is REJECTED and recorded, never kept.
Accepted quotes are located in the document to give them a citation (page, section, …).
The type declared by the user always prevails over the proposed one.
"""

from __future__ import annotations

import re
from typing import Any, Literal

from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.models.enums import CompanyDocumentType
from app.models.requirements import Requirement
from app.services.analysis.structure import Excerpt
from app.services.llm.base import ChatMessage, LLMProvider
from app.services.llm.prompts import PromptTemplate, load_prompt
from app.services.llm.structured import run_structured
from app.services.parsers.models import BlockType, DocumentContent
from app.services.requirements.elements import is_grounded, normalize_for_grounding

PROMPT_ID = "document_classification"
MIN_TOPIC_QUOTE_WORDS = 4
DOMAIN_LETTER_RE = re.compile(r"^\s*([a-z])\)\s*(.+?)\.?\s*$")

DocumentTypeValue = Literal[
    "politica", "procedura", "piano", "registro", "istruzione_operativa", "report_verbale",
    "contratto_accordo", "altro",
]
assert set(DocumentTypeValue.__args__) == {t.value for t in CompanyDocumentType}  # type: ignore[attr-defined]


class TopicOut(BaseModel):
    domain: str = Field(min_length=1, max_length=5, description="Lettera del dominio, es. 'i'")
    evidence_quote: str = Field(min_length=10, max_length=500)


class ClassificationOut(BaseModel):
    """Field order = reasoning order: catalog match first, generic type after."""

    catalog_code: str = Field(max_length=20, description="Codice del catalogo tra i candidati, oppure NESSUNO")
    catalog_confidence: Literal["alta", "media", "bassa"]
    mismatch: str | None = Field(default=None, max_length=400)
    document_type: DocumentTypeValue
    confidence: Literal["alta", "media", "bassa"]
    rationale: str = Field(min_length=5, max_length=500)
    topics: list[TopicOut] = Field(max_length=12)


def catalog_domains(session: Session) -> dict[str, str]:
    """Policy-domain vocabulary of the active catalog: letter -> full label ('i' -> 'i) Gestione …')."""
    out: dict[str, str] = {}
    for domains in session.scalars(select(Requirement.policy_domains).where(Requirement.active.is_(True))):
        for d in domains or []:
            m = DOMAIN_LETTER_RE.match(d)
            if m:
                out.setdefault(m.group(1), d.strip())
    return dict(sorted(out.items()))


def locate_quote(content: DocumentContent, quote: str) -> dict[str, Any] | None:
    """Block where the (first part of the) quote appears: its id and citation."""
    first = re.split(r"\.\.\.|…", quote)[0]
    needle = normalize_for_grounding(first).strip(" .,;:\"'")
    if not needle:
        return None
    for b in content.blocks:
        if b.type is BlockType.HEADING:
            continue
        if needle in normalize_for_grounding(b.text):
            return {"block_id": b.id, "citation": b.location.label(), "section_path": b.location.section_path}
    return None


class DocumentClassifier:
    def __init__(self, settings: Settings, llm: LLMProvider) -> None:
        self.settings = settings
        self.llm = llm

    @staticmethod
    def template() -> PromptTemplate:
        return load_prompt(PROMPT_ID)

    def classify(
        self, content: DocumentContent, excerpt: Excerpt, *, filename: str, domains: dict[str, str],
        declared_type: str | None, candidates: list[dict[str, Any]] | None = None,
        declared_catalog_code: str | None = None,
    ) -> dict[str, Any]:
        template = self.template()
        candidates = candidates or []
        declared = []
        if declared_type:
            declared.append(f"Tipologia dichiarata dall'utente: {declared_type}")
        if declared_catalog_code:
            declared.append(f"Documento del catalogo dichiarato dall'utente: {declared_catalog_code}")
        system, user = template.render(
            domains="\n".join(f"{k}: {v}" for k, v in domains.items()) or "(catalogo senza domini)",
            catalog_candidates="\n".join(
                f"{c['code']} — {c['title']} — {c.get('doc_type') or '?'} — {c.get('category') or '?'}"
                + (" (codice citato nel documento)" if c.get("mentioned") else "") for c in candidates)
            or "(catalogo documenti non disponibile: scrivi NESSUNO)",
            filename=filename,
            declared_type="\n".join(declared) + ("\n" if declared else ""),
            excerpt=excerpt.full,
        )
        result = run_structured(self.llm, [ChatMessage("system", system), ChatMessage("user", user)],
                                ClassificationOut, max_concurrent=self.settings.max_concurrent_llm_jobs)
        value = result.value
        topics: list[dict[str, Any]] = []
        rejected: list[dict[str, Any]] = []
        seen: set[str] = set()
        for t in value.topics:
            letter = t.domain.strip().lower().rstrip(")").strip()
            quote = t.evidence_quote.strip()
            reason = None
            if letter not in domains:
                reason = "dominio non presente nel catalogo"
            elif letter in seen:
                continue
            elif len(normalize_for_grounding(quote).split()) < MIN_TOPIC_QUOTE_WORDS:
                reason = "citazione troppo breve"
            elif not is_grounded(quote, excerpt.full):
                reason = "citazione non presente nel documento"
            if reason:
                rejected.append({"domain": t.domain, "evidence_quote": quote, "reason": reason})
                continue
            seen.add(letter)
            topics.append({"domain": domains[letter], "letter": letter, "evidence_quote": quote,
                           "location": locate_quote(content, quote)})
        by_code = {c["code"]: c for c in candidates}
        code = value.catalog_code.strip().upper()
        catalog = None
        rejected_catalog = None
        if code in by_code:
            c = by_code[code]
            catalog = {"code": code, "title": c["title"], "doc_type": (c.get("doc_type") or "").lower() or None,
                       "category": c.get("category"), "confidence": value.catalog_confidence,
                       "mentioned": bool(c.get("mentioned")), "origin": "classifier"}
        elif code not in ("", "NESSUNO", "NONE"):
            rejected_catalog = {"code": value.catalog_code, "reason": "codice non tra i candidati del catalogo"}
        mentioned = [c["code"] for c in candidates if c.get("mentioned")]
        mismatch = (value.mismatch or "").strip() or None
        if mentioned and (catalog is None or catalog["code"] not in mentioned):
            note = (f"Il documento cita il codice {', '.join(mentioned)} ma il contenuto "
                    + (f"corrisponde a {catalog['code']}." if catalog
                       else "non corrisponde a un documento del catalogo."))
            mismatch = f"{mismatch} {note}".strip() if mismatch else note
        return {
            "catalog": catalog,
            "catalog_candidates": [{"code": c["code"], "score": c.get("score"), "mentioned": bool(c.get("mentioned"))}
                                   for c in candidates],
            "rejected_catalog": rejected_catalog,
            "mismatch": mismatch,
            "document_type": value.document_type,
            "confidence": value.confidence,
            "rationale": value.rationale.strip(),
            "declared_type": declared_type,
            "type_agrees_with_declared": (declared_type == value.document_type) if declared_type else None,
            "topics": topics,
            "rejected_topics": rejected,
            "excerpt": {"tokens_budget": self.settings.analysis_classification_max_tokens,
                        "truncated": excerpt.truncated, "blocks_shown": len(excerpt.block_ids)},
            "prompt": template.ref,
            "llm": result.meta(),
        }


CATALOG_INSTRUCTION = "Given a company document, retrieve the entry of the NIS2 document catalog that describes it"
CATALOG_CANDIDATES = 8


def catalog_candidates(
    session: Session, embedder: Any, content: DocumentContent, excerpt: Excerpt, *, limit: int = CATALOG_CANDIDATES,
) -> list[dict[str, Any]]:
    """Catalog documents to offer the classifier: codes cited in the document first, then the most
    similar entries (document profile vs catalog title/type/content)."""
    from app.models.requirements import CatalogDocument
    from app.services.analysis.discovery import cached_embeddings

    catalog = list(session.scalars(select(CatalogDocument).order_by(CatalogDocument.code)))
    if not catalog:
        return []
    text = content.full_text()
    mentioned = {c.code for c in catalog if re.search(rf"(?<![A-Z0-9-]){re.escape(c.code)}(?![0-9])", text)}
    entries = [f"{c.title}. Tipologia: {c.doc_type or ''}. Categoria: {c.category or ''}. {c.minimum_content or ''}"
               for c in catalog]
    vectors = cached_embeddings(session, embedder, entries)
    profile = f"{content.metadata.title or ''}\n{excerpt.outline}\n{excerpt.text[:1500]}"
    q = embedder.embed_queries([profile], instruction=CATALOG_INSTRUCTION)[0]
    import numpy as np

    m = np.asarray(vectors, dtype=np.float32)
    m /= np.linalg.norm(m, axis=1, keepdims=True).clip(min=1e-9)
    qv = np.asarray(q, dtype=np.float32)
    scores = m @ (qv / (np.linalg.norm(qv) or 1.0))
    ranked = sorted(range(len(catalog)), key=lambda i: -scores[i])
    chosen = [i for i in range(len(catalog)) if catalog[i].code in mentioned]
    chosen += [i for i in ranked if i not in chosen][: max(0, limit - len(chosen))]
    return [{"code": catalog[i].code, "title": catalog[i].title, "doc_type": catalog[i].doc_type,
             "category": catalog[i].category, "score": round(float(scores[i]), 4),
             "mentioned": catalog[i].code in mentioned} for i in chosen]
