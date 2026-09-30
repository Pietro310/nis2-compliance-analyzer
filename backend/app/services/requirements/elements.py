"""AI proposal of mandatory elements / expected evidence for a requirement (spec §17, §24).

The LLM (prompt `requirement_extraction`) proposes elements from the requirement text
ONLY. Every proposed element must carry a verbatim quote of the requirement text;
the quote is checked here (grounding): elements whose quote is not found in the text
are REJECTED and recorded (never silently kept). Accepted elements are stored with
origin "ai" and the set becomes `proposed`: a human must validate it.

A proposal never overwrites a human-validated set unless explicitly forced.
"""

from __future__ import annotations

import re
import unicodedata
import uuid
from typing import Any

from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.errors import InvalidStateError
from app.models.enums import AuditEventType
from app.models.knowledge import utcnow
from app.models.requirements import Requirement
from app.services.audit import record_event
from app.services.llm.base import ChatMessage, LLMProvider
from app.services.llm.prompts import load_prompt, register_prompt
from app.services.llm.structured import run_structured

PROMPT_ID = "requirement_extraction"
MIN_QUOTE_CHARS = 8


class ProposedItem(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    description: str = Field(min_length=2, max_length=600)
    evidence_quote: str = Field(min_length=1, max_length=800)


class ElementsProposal(BaseModel):
    mandatory_elements: list[ProposedItem] = Field(max_length=15)
    expected_evidence: list[ProposedItem] = Field(max_length=10)


_QUOTES = str.maketrans({"’": "'", "‘": "'", "`": "'", "´": "'", "“": '"', "”": '"', "«": '"', "»": '"',
                         "–": "-", "—": "-"})


def normalize_for_grounding(text: str) -> str:
    text = unicodedata.normalize("NFKC", text).translate(_QUOTES).lower()
    return " ".join(text.split())


def is_grounded(quote: str, source: str) -> bool:
    """True if the quote (possibly with ellipses) appears verbatim, in order, in the source."""
    src = normalize_for_grounding(source)
    parts = [normalize_for_grounding(p).strip(" .,;:\"'") for p in re.split(r"\.\.\.|…", quote)]
    parts = [p for p in parts if p]
    if not parts or sum(len(p) for p in parts) < MIN_QUOTE_CHARS:
        return False
    pos = 0
    for p in parts:
        idx = src.find(p, pos)
        if idx < 0:
            return False
        pos = idx + len(p)
    return True


def _element(item: ProposedItem, origin: str) -> dict[str, Any]:
    return {"id": uuid.uuid4().hex[:12], "name": item.name.strip(), "description": item.description.strip(),
            "evidence_quote": item.evidence_quote.strip(), "origin": origin, "created_at": utcnow().isoformat()}


class ElementProposer:
    def __init__(self, session: Session, settings: Settings, llm: LLMProvider) -> None:
        self.session = session
        self.settings = settings
        self.llm = llm

    def propose(self, req: Requirement, *, force: bool = False) -> Requirement:
        if req.elements_status == "validated" and not force:
            raise InvalidStateError("Gli elementi di questo requisito sono già validati: una nuova proposta "
                                    "richiede una conferma esplicita.")
        template = load_prompt(PROMPT_ID)
        label = (f"punto {req.point} della misura {req.measure_code}" if req.point is not None
                 else "tipologia di incidente significativo")
        system, user = template.render(
            requirement_id=req.requirement_id, requirement_label=label, measure_code=req.measure_code,
            measure_description=req.measure_description or "—", requirement_text=req.description,
        )
        try:
            result = run_structured(self.llm, [ChatMessage("system", system), ChatMessage("user", user)],
                                    ElementsProposal, max_concurrent=self.settings.max_concurrent_llm_jobs)
        except Exception as exc:
            register_prompt(self.session, template)
            record_event(self.session, AuditEventType.REQ_ELEMENTS_PROPOSAL_FAILED, entity_type="requirement",
                         entity_id=req.requirement_id, details={"variant": req.variant, "prompt": template.ref,
                                                                "error": str(exc)[:500]})
            self.session.commit()
            raise

        accepted: dict[str, list[dict[str, Any]]] = {"mandatory_elements": [], "expected_evidence": []}
        rejected: list[dict[str, Any]] = []
        for field in accepted:
            seen: set[str] = set()
            for item in getattr(result.value, field):
                key = normalize_for_grounding(item.name)
                if key in seen:
                    continue
                seen.add(key)
                if is_grounded(item.evidence_quote, req.description):
                    accepted[field].append(_element(item, "ai"))
                else:
                    rejected.append({"field": field, **item.model_dump(),
                                     "reason": "citazione non presente nel testo del requisito"})

        register_prompt(self.session, template)
        req.mandatory_elements = accepted["mandatory_elements"]
        req.expected_evidence = accepted["expected_evidence"]
        req.elements_status = "draft"
        req.validated_by = req.validated_at = None
        req.status_note = None
        req.elements_proposal = {"proposed_at": utcnow().isoformat(), "prompt": template.ref,
                                 "llm": result.meta(), "rejected": rejected}
        record_event(self.session, AuditEventType.REQ_ELEMENTS_PROPOSED, entity_type="requirement",
                     entity_id=req.requirement_id, details={
                         "variant": req.variant, "prompt": template.ref, "llm": result.meta(),
                         "mandatory": len(accepted["mandatory_elements"]),
                         "evidence": len(accepted["expected_evidence"]), "rejected": len(rejected),
                         "forced_over_validated": force})
        self.session.commit()
        return req
