"""Requirements Engine (spec §28, §29): deterministic verification of the LLM assessment.

The LLM performs the semantic analysis; the engine does NOT trust its verdict. Pure functions, no I/O.

0. Relation document <-> requirement (decided BEFORE the status)
   PRIMARIO only when the document catalog assigns the requirement to (one of) the analysed document(s);
   otherwise the model's SECONDARIO / CORRELATO / FUORI_AMBITO (a model "PRIMARIO" becomes SECONDARIO).

1. Required elements: catalog mandatory elements when defined (not assessed -> NOT_ASSESSED), otherwise
   the model-derived ones anchored in the requirement text (unanchored = out of scope, unless none is anchored).
   When the requirement asks for an approval, the approval check is a required element too.

2. Element coverage
   COVERED          FOUND, supported by an existing company evidence, same object, not only from an ambiguous
                    table, and — for approval/adoption elements — not only declarations
   PARTIAL          PARTIAL with support; or FOUND backed only by an ambiguous table, or an approval element
                    backed only by declarations ("il documento è considerato approvato")
   UNVERIFIED       FOUND/PARTIAL without any existing evidence reference
   OBJECT_MISMATCH  an element claimed FOUND whose evidence acts on another object (e.g. inventory review cited
                    for role review), when the model's flag is confirmed by the text (the element's key words are
                    absent from the evidence); a PARTIAL element with that flag stays PARTIAL
   UNDETERMINED     the model cannot tell from this document
   MISSING          MISSING, or NOT_ASSESSED

3. Engine status: all COVERED -> CONFORME; any COVERED/PARTIAL -> PARZIALE; else any UNDETERMINED or
   UNVERIFIED -> NON_DETERMINABILE (an unverifiable presence is not a verified absence); else MANCANTE;
   no required element -> NON_DETERMINABILE.

4. Final status (llm x engine), most conservative, never promoting uncertainty:
   llm NON_DETERMINABILE / NON_APPLICABILE kept; engine NON_DETERMINABILE -> NON_DETERMINABILE;
   llm MANCANTE x engine PARZIALE -> PARZIALE; llm MANCANTE x engine CONFORME -> NON_DETERMINABILE;
   otherwise the lower of the two (MANCANTE < PARZIALE < CONFORME); CONFORME also needs >= 1 verbatim
   company citation.

5. Declared limitations: a requirement asking for completeness (list, inventory, "tutti") cannot be CONFORME
   when the evidence shown declares exclusions / exceptions / discretion -> PARZIALE.
   Temporal validity: a requirement about currency (aggiornato, periodicamente, almeno ogni…) or approval
   cannot be CONFORME when the document's review is overdue / stale or dates are impossible or future.
   Outdated is not missing: MANCANTE -> PARZIALE when the analysed document is the one the catalog foresees
   (PRIMARIO), it is cited as evidence and the only problem is its validity.

6. Scope of the analysis
   DOCUMENT_ANALYSIS: CORRELATO / FUORI_AMBITO -> NON_DETERMINABILE ("verify the document foreseen by
   the catalog"), never MANCANTE; MANCANTE only for PRIMARIO / SECONDARIO.
   CORPUS_ANALYSIS: MANCANTE only if a document the catalog expects for the requirement is in the
   corpus; otherwise NON_DETERMINABILE ("expected document not uploaded").

7. Confidence (§28): the model's confidence capped by the weakening conditions; label alta / media / bassa;
   mandatory human review for contradictions, temporal anomalies, doubtful approvals, ambiguous tables,
   missing related documents, borderline classification.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from app.services.requirements.elements import normalize_for_grounding as normalize_name

ENGINE_VERSION = "2.0.0"

STATUS_ORDER = {"MANCANTE": 0, "PARZIALE": 1, "CONFORME": 2}
CAPS = {
    "status_corrected": 0.5,
    "contradiction": 0.3,
    "weak_evidence": 0.5,
    "elements_not_validated": 0.75,
    "elements_derived_by_model": 0.6,
    "output_issues": 0.6,
    "no_company_citation": 0.4,
    "temporal_problem": 0.5,
    "ambiguous_table": 0.5,
    "approval_doubtful": 0.5,
    "out_of_document_scope": 0.5,
    "borderline_classification": 0.6,
}
APPROVAL_ACTS = {"approvazione", "autorizzazione", "ratifica", "delibera", "firma"}
APPROVAL_NAME_RE = re.compile(r"approv|adott", re.I)
RANK = ["MISSING", "OBJECT_MISMATCH", "UNVERIFIED", "NOT_ASSESSED", "UNDETERMINED", "PARTIAL", "COVERED"]
COVERAGE_LABELS = {"COVERED": "coperti", "PARTIAL": "parziali", "UNVERIFIED": "non verificati",
                   "OBJECT_MISMATCH": "con oggetto diverso", "UNDETERMINED": "non determinabili",
                   "MISSING": "mancanti", "NOT_ASSESSED": "non valutati"}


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
    relation: str | None = None
    confidence_label: str | None = None
    cause: str | None = None  # why NON_DETERMINABILE, when it is
    catalog_action: str | None = None  # "Verificare/creare/aggiornare il documento previsto dal catalogo: …"
    drop_suggested_text: bool = False
    approval: dict[str, Any] | None = None

    def as_dict(self, llm_status: str | None) -> dict[str, Any]:
        return {"version": ENGINE_VERSION, "llm_status": llm_status, "engine_status": self.engine_status,
                "final_status": self.status, "status_changed": llm_status != self.status,
                "coverage": self.coverage, "rules": self.rules, "confidence_caps": self.caps,
                "relation": self.relation, "confidence_label": self.confidence_label, "cause": self.cause,
                "catalog_action": self.catalog_action, "approval": self.approval}


# --------------------------------------------------------------------------- elements
def element_coverage(el: dict[str, Any]) -> str:
    status, supported = el.get("status"), bool(el.get("supported"))
    if status == "UNDETERMINED":
        return "UNDETERMINED"
    if status not in ("FOUND", "PARTIAL"):
        return "MISSING"
    if not supported:
        return "UNVERIFIED"
    if el.get("object_match") is False and el.get("mismatch_confirmed", True) and status == "FOUND":
        # a claimed full coverage by evidence about another object is a false positive to block; an element the
        # model itself calls PARTIAL already concedes the gap and stays PARTIAL (flagged for review)
        return "OBJECT_MISMATCH"
    kinds = el.get("evidence_kinds") or []
    # a declaration is the evidence of a written rule (a policy states it), not of an act: it only weakens
    # elements about approvals / adoption by a subject
    declaration_only = bool(kinds and all(k == "dichiarazione" for k in kinds))
    weak = (declaration_only and bool(APPROVAL_NAME_RE.search(el.get("name") or ""))) or bool(el.get("ambiguous_only"))
    if status == "FOUND" and not weak:
        return "COVERED"
    return "PARTIAL"


def approval_coverage(approval: dict[str, Any] | None, analysis_date: date | None) -> tuple[str, str] | None:
    """Coverage of the approval required by the requirement, with the reason."""
    if not approval or not approval.get("required"):
        return None
    act = (approval.get("act") or "nessuno").lower()
    if act not in APPROVAL_ACTS:
        label = act.replace("_", " ")
        return "MISSING", (f"l'atto documentato è «{label}», non un'approvazione" if act != "nessuno"
                           else "nessuna approvazione documentata")
    if approval.get("competent") is False:
        return "MISSING", f"approvazione da un soggetto non competente ({approval.get('approver') or '?'})"
    when = _parse_date(approval.get("date"))
    if when and analysis_date and when > analysis_date:
        return "MISSING", "approvazione con data futura presentata come avvenuta"
    if approval.get("competent") is None:
        return "UNDETERMINED", "competenza dell'approvatore non verificabile"
    return "COVERED", "approvazione del soggetto competente documentata"


def required_elements(model_elements: list[dict[str, Any]], catalog_elements: list[dict[str, Any]]
                      ) -> list[dict[str, Any]]:
    """One entry per required element with its coverage (catalog elements prevail when defined)."""
    if not catalog_elements:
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
    if any(c in ("COVERED", "PARTIAL") for c in cov):
        return "PARZIALE"
    if any(c in ("UNDETERMINED", "UNVERIFIED") for c in cov):
        # a presence that cannot be verified is not a verified absence: never MANCANTE on this ground
        return "NON_DETERMINABILE"
    return "MANCANTE"


# --------------------------------------------------------------------------- evaluation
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
    relation: str | None = None,
    catalog_listed: bool = False,
    mode: str = "DOCUMENT_ANALYSIS",
    expected_documents: list[dict[str, Any]] | None = None,
    corpus_codes: set[str] | None = None,
    requirement_temporal: bool = False,
    temporal_problem: bool = False,
    temporal_reasons: list[str] | None = None,
    approval: dict[str, Any] | None = None,
    analysis_date: date | None = None,
    ambiguous_evidence: bool = False,
    borderline_classification: bool = False,
    scope_limitations: list[str] | None = None,
) -> EngineResult:
    required = required_elements(model_elements, catalog_elements)
    rules: list[str] = []
    review: list[str] = []
    caps: list[str] = []

    # approval: a required element of its own when the requirement asks for it
    appr = approval_coverage(approval, analysis_date)
    approval_out = None
    if appr is not None:
        cov, why = appr
        approval_out = {**(approval or {}), "coverage": cov, "reason": why}
        named = [r for r in required if APPROVAL_NAME_RE.search(r["name"])]
        for r in named:  # the deterministic check can only lower the model's view
            if RANK.index(cov) < RANK.index(r["coverage"]):
                r["coverage"] = cov
        if not named:
            required.append({"name": "Approvazione del soggetto competente", "catalog_element_id": None,
                             "model_status": None, "coverage": cov})
        if cov != "COVERED":
            rules.append(f"approvazione non dimostrata: {why}")
            review.append(f"approvazione dubbia: {why}")
            caps.append("approval_doubtful")

    eng = engine_status(required)
    coverage: dict[str, int] = {}
    for r in required:
        coverage[r["coverage"]] = coverage.get(r["coverage"], 0) + 1
    for key, text in (("UNVERIFIED", "dichiarati presenti senza evidenza: non contano come coperti"),
                      ("OBJECT_MISMATCH", "con evidenza su un oggetto diverso da quello richiesto: non coperti"),
                      ("NOT_ASSESSED", "del catalogo non valutati dal modello: contano come mancanti")):
        if coverage.get(key):
            rules.append(f"{coverage[key]} elementi {text}")

    # 0. relation
    rel = relation
    if catalog_listed:
        rel = "PRIMARIO"
    elif rel == "PRIMARIO":
        rel = "SECONDARIO"
        rules.append("relazione ridotta a SECONDARIO: il catalogo non assegna il requisito a questo documento")

    # 4. llm x engine
    final = llm_status
    if llm_status in ("NON_DETERMINABILE", "NON_APPLICABILE"):
        if llm_status == "NON_APPLICABILE":
            review.append("non applicabilità dichiarata dal modello: da confermare")
    elif eng == "NON_DETERMINABILE":
        final = "NON_DETERMINABILE"
        rules.append("stato impostato a NON_DETERMINABILE: nessun elemento verificabile dal documento")
    elif llm_status == "MANCANTE" and eng == "CONFORME":
        final = "NON_DETERMINABILE"
        caps.append("contradiction")
        review.append("contraddizione tra valutazione del modello ed elementi coperti")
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

    # 5. temporal validity
    if temporal_problem and (requirement_temporal or (approval and approval.get("required"))):
        caps.append("temporal_problem")
        reasons = "; ".join(temporal_reasons or ["validità non dimostrata"])
        review.append(f"anomalie temporali: {reasons}")
        if final == "CONFORME":
            final = "PARZIALE"
            rules.append(f"stato corretto da CONFORME a PARZIALE: validità temporale non dimostrata alla data "
                         f"di analisi ({reasons})")

    # 5a. declared limitations: a document that excludes part of what a completeness requirement asks for
    # (list, inventory, "tutti") cannot prove it fully
    if scope_limitations:
        review.append("il documento dichiara esclusioni o eccezioni: " + " | ".join(scope_limitations[:2]))
        if final == "CONFORME":
            final = "PARZIALE"
            rules.append("stato corretto da CONFORME a PARZIALE: il documento dichiara limitazioni della copertura "
                         f"(«{scope_limitations[0][:120]}»)")

    # 5b. outdated is not missing: the document the catalog foresees for the requirement is the one analysed,
    # it is cited as evidence, and the only problem is its validity at the analysis date
    if final == "MANCANTE" and rel == "PRIMARIO" and company_citations > 0 and temporal_problem:
        final = "PARZIALE"
        rules.append("stato corretto da MANCANTE a PARZIALE: il documento previsto dal catalogo esiste ed è citato, "
                     "ma non risulta aggiornato alla data di analisi")

    # 6. scope of the analysis
    cause = None
    action = None
    drop_text = False
    docs = expected_documents or []
    docs_text = "; ".join(f"{d['code']} – {d['title']}" for d in docs)
    if mode == "DOCUMENT_ANALYSIS" and rel in ("CORRELATO", "FUORI_AMBITO") and final != "NON_APPLICABILE":
        cause = ("il documento analizzato è solo un input per questo requisito" if rel == "CORRELATO"
                 else "il requisito riguarda un altro documento o processo")
        if final != "NON_DETERMINABILE":
            rules.append(f"stato impostato a NON_DETERMINABILE da {final}: {cause} (analisi di singolo documento)")
            final = "NON_DETERMINABILE"
        caps.append("out_of_document_scope")
        drop_text = True
        if docs:
            action = f"Verificare/creare/aggiornare il documento previsto dal catalogo: {docs_text}."
        review.append(f"documento correlato da verificare{': ' + docs_text if docs else ''}")
    elif mode == "CORPUS_ANALYSIS" and final == "MANCANTE" and docs:
        missing_docs = [d for d in docs if d["code"] not in (corpus_codes or set())]
        if len(missing_docs) == len(docs):
            final = "NON_DETERMINABILE"
            cause = "i documenti attesi dal catalogo non fanno parte dei documenti caricati"
            action = ("Verificare/creare/aggiornare il documento previsto dal catalogo: "
                      + "; ".join(f"{d['code']} – {d['title']}" for d in missing_docs) + ".")
            rules.append(f"stato impostato a NON_DETERMINABILE da MANCANTE: {cause}")
            review.append("documenti attesi non caricati: " + ", ".join(d["code"] for d in missing_docs))
    if final == "NON_DETERMINABILE" and cause is None:
        cause = next((r.split(": ", 1)[-1] for r in rules if "NON_DETERMINABILE" in r), None)

    if final != llm_status:
        caps.append("status_corrected")
        review.insert(0, f"esito corretto dal Requirements Engine ({llm_status} → {final})")
    if weak_evidence:
        caps.append("weak_evidence")
    if ambiguous_evidence:
        caps.append("ambiguous_table")
        review.append("evidenze tratte da una tabella ambigua")
    if borderline_classification:
        caps.append("borderline_classification")
        review.append("classificazione del documento incerta o incongruente")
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
    label = None
    if confidence is not None:
        label = "alta" if confidence >= 0.75 else "media" if confidence >= 0.5 else "bassa"
        if label == "alta" and review:
            label = "media"
    return EngineResult(status=final, engine_status=eng, confidence=confidence, coverage=coverage,
                        elements=required, rules=rules, review_reasons=list(dict.fromkeys(review)),
                        caps=list(dict.fromkeys(caps)), relation=rel, confidence_label=label, cause=cause,
                        catalog_action=action, drop_suggested_text=drop_text, approval=approval_out)


def _parse_date(value: Any) -> date | None:
    if not value:
        return None
    from app.services.analysis.temporal import find_dates

    found = find_dates(str(value))
    return found[0][1] if found else None


def _coverage_text(coverage: dict[str, int], total: int) -> str:
    return f"{coverage.get('COVERED', 0)}/{total} coperti" + "".join(
        f", {n} {COVERAGE_LABELS[key]}" for key in ("PARTIAL", "UNVERIFIED", "OBJECT_MISMATCH", "UNDETERMINED",
                                                    "MISSING", "NOT_ASSESSED") if (n := coverage.get(key)))
