"""Requirements Engine (spec §28, §29): deterministic verification of the LLM assessment.

The LLM performs the semantic analysis (status + per-element FOUND/PARTIAL/MISSING with the
evidence it relies on). The engine does NOT trust the verdict: it recomputes a status from
the verified element coverage and combines the two conservatively. Pure functions, no I/O.

1. Required elements
   * catalog mandatory elements when the requirement has them (validated or draft); a catalog
     element the model did not assess counts as NOT_ASSESSED;
   * otherwise the elements the model derived from the requirement text; an element whose
     `requirement_quote` is not found verbatim in the requirement text is out of scope and
     not required (it typically comes from another point of the same measure) — unless no element
     is anchored, in which case all are kept (scope cannot be established).

2. Element coverage (per required element)
   COVERED     model FOUND and supported by at least one existing company evidence reference
   PARTIAL     model PARTIAL with support
   UNVERIFIED  model FOUND/PARTIAL without any existing evidence reference
   MISSING     model MISSING, or NOT_ASSESSED

3. Engine status from coverage
   no required elements            -> NON_DETERMINABILE (nothing verifiable)
   all COVERED                     -> CONFORME
   none COVERED/PARTIAL/UNVERIFIED -> MANCANTE
   otherwise                       -> PARZIALE

4. Final status (llm x engine), most conservative, never promoting uncertainty:
   * llm NON_DETERMINABILE / NON_APPLICABILE -> kept (NON_APPLICABILE always needs review);
   * llm CONFORME requires engine CONFORME and >= 1 verbatim company citation, otherwise the
     engine status (or NON_DETERMINABILE if engine says CONFORME but nothing is cited);
   * llm PARZIALE: engine CONFORME -> PARZIALE (the model saw a gap the elements do not show);
     engine PARZIALE/MANCANTE -> engine status;
   * llm MANCANTE: engine MANCANTE -> MANCANTE; engine PARZIALE -> PARZIALE (verified partial
     evidence exists); engine CONFORME -> NON_DETERMINABILE (contradiction).

5. Operational confidence (§28): the model's confidence capped by the conditions that weaken it
   (status corrected, contradictions, weak evidence, unvalidated elements, output issues).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from app.services.requirements.elements import normalize_for_grounding as normalize_name

ENGINE_VERSION = "1.0.0"

STATUS_ORDER = {"MANCANTE": 0, "PARZIALE": 1, "CONFORME": 2}
CAPS = {
    "status_corrected": 0.5,
    "contradiction": 0.3,
    "weak_evidence": 0.5,
    "elements_not_validated": 0.75,
    "elements_derived_by_model": 0.6,
    "output_issues": 0.6,
    "no_company_citation": 0.4,
}


@dataclass
class EngineResult:
    status: str
    engine_status: str
    confidence: float | None
    coverage: dict[str, int]
    elements: list[dict[str, Any]]
    rules: list[str] = field(default_factory=list)
    review_reasons: list[str] = field(default_factory=list)
    caps: list[str] = field(default_factory=list)

    def as_dict(self, llm_status: str | None) -> dict[str, Any]:
        return {"version": ENGINE_VERSION, "llm_status": llm_status, "engine_status": self.engine_status,
                "final_status": self.status, "status_changed": llm_status != self.status,
                "coverage": self.coverage, "rules": self.rules, "confidence_caps": self.caps}


def element_coverage(el: dict[str, Any]) -> str:
    status, supported = el.get("status"), bool(el.get("supported"))
    if status == "FOUND":
        return "COVERED" if supported else "UNVERIFIED"
    if status == "PARTIAL":
        return "PARTIAL" if supported else "UNVERIFIED"
    return "MISSING"


def required_elements(model_elements: list[dict[str, Any]], catalog_elements: list[dict[str, Any]]
                      ) -> list[dict[str, Any]]:
    """One entry per required element with its coverage (catalog elements prevail when defined)."""
    if not catalog_elements:
        # Model-derived elements not anchored in the requirement text are out of scope (not required),
        # unless none is anchored: then scope cannot be told apart and all of them are kept.
        in_scope = [e for e in model_elements if e.get("in_scope", True)] or model_elements
        return [{"name": e["name"], "catalog_element_id": None, "model_status": e.get("status"),
                 "coverage": element_coverage(e)} for e in in_scope]
    by_name = {normalize_name(e["name"]): e for e in model_elements}
    by_id = {e.get("catalog_element_id"): e for e in model_elements if e.get("catalog_element_id")}
    out = []
    for c in catalog_elements:
        m = by_id.get(c["id"]) or by_name.get(normalize_name(c["name"]))
        out.append({"name": c["name"], "catalog_element_id": c["id"],
                    "model_status": m.get("status") if m else None,
                    "coverage": element_coverage(m) if m else "NOT_ASSESSED"})
    return out


def engine_status(required: list[dict[str, Any]]) -> str:
    if not required:
        return "NON_DETERMINABILE"
    cov = [r["coverage"] for r in required]
    if all(c == "COVERED" for c in cov):
        return "CONFORME"
    if all(c in ("MISSING", "NOT_ASSESSED") for c in cov):
        return "MANCANTE"
    return "PARZIALE"


def evaluate(
    *,
    llm_status: str,
    llm_confidence: float | None,
    model_elements: list[dict[str, Any]],
    catalog_elements: list[dict[str, Any]],
    elements_source: str,
    company_citations: int,
    weak_evidence: bool,
    output_issue_types: list[str],
) -> EngineResult:
    required = required_elements(model_elements, catalog_elements)
    eng = engine_status(required)
    coverage: dict[str, int] = {}
    for r in required:
        coverage[r["coverage"]] = coverage.get(r["coverage"], 0) + 1
    rules: list[str] = []
    review: list[str] = []
    caps: list[str] = []

    if coverage.get("UNVERIFIED"):
        rules.append(f"{coverage['UNVERIFIED']} elementi dichiarati presenti senza evidenza: non contano come coperti")
    if coverage.get("NOT_ASSESSED"):
        rules.append(f"{coverage['NOT_ASSESSED']} elementi del catalogo non valutati dal modello: "
                     "contano come mancanti")

    final = llm_status
    if llm_status in ("NON_DETERMINABILE", "NON_APPLICABILE"):
        if llm_status == "NON_APPLICABILE":
            review.append("non applicabilità dichiarata dal modello: da confermare")
    elif eng == "NON_DETERMINABILE":
        final = "NON_DETERMINABILE"
        rules.append("stato impostato a NON_DETERMINABILE: nessun elemento verificabile")
    elif llm_status == "MANCANTE" and eng == "CONFORME":
        final = "NON_DETERMINABILE"
        caps.append("contradiction")
        rules.append("stato impostato a NON_DETERMINABILE: il modello indica MANCANTE ma tutti gli elementi "
                     "risultano coperti da evidenze")
    elif llm_status == "MANCANTE" and eng == "PARZIALE":
        final = "PARZIALE"
        rules.append("stato corretto da MANCANTE a PARZIALE: alcuni elementi hanno evidenze verificate")
    else:
        final = min(llm_status, eng, key=lambda s: STATUS_ORDER[s])
        if final != llm_status:
            rules.append(f"stato corretto da {llm_status} a {final}: copertura degli elementi "
                         f"{_coverage_text(coverage, len(required))}")
    if final == "CONFORME" and company_citations == 0:
        final = "NON_DETERMINABILE"
        caps.append("no_company_citation")
        rules.append("stato impostato a NON_DETERMINABILE: CONFORME senza alcuna citazione verificata del documento")

    if final != llm_status:
        caps.append("status_corrected")
        review.append(f"esito corretto dal Requirements Engine ({llm_status} → {final})")
    if weak_evidence:
        caps.append("weak_evidence")
    if elements_source == "draft":
        caps.append("elements_not_validated")
    elif elements_source == "none":
        caps.append("elements_derived_by_model")
    if output_issue_types:
        caps.append("output_issues")

    confidence = llm_confidence
    if confidence is not None:
        for c in dict.fromkeys(caps):
            confidence = min(confidence, CAPS[c])
        confidence = round(confidence, 3)
    return EngineResult(status=final, engine_status=eng, confidence=confidence, coverage=coverage,
                        elements=required, rules=rules, review_reasons=review, caps=list(dict.fromkeys(caps)))


def _coverage_text(coverage: dict[str, int], total: int) -> str:
    return f"{coverage.get('COVERED', 0)}/{total} coperti" + "".join(
        f", {n} {label}" for key, label in (("PARTIAL", "parziali"), ("UNVERIFIED", "non verificati"),
                                            ("MISSING", "mancanti"), ("NOT_ASSESSED", "non valutati"))
        if (n := coverage.get(key)))
