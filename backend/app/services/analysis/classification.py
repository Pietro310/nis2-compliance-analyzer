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
        declared_type: str | None,
    ) -> dict[str, Any]:
        template = self.template()
        system, user = template.render(
            domains="\n".join(f"{k}: {v}" for k, v in domains.items()) or "(catalogo senza domini)",
            filename=filename,
            declared_type=(f"Tipologia dichiarata dall'utente: {declared_type}\n" if declared_type else ""),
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
        return {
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
