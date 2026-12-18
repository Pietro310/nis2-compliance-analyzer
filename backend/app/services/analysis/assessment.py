"""Requirement-by-requirement analysis (spec §21, §23–§28).

For ONE requirement:

    requirement + mandatory elements (catalog)
    + regulatory sources   (hybrid retrieval on the Knowledge Base -> S1…Sn, trace stored)
    + company evidence     (most similar chunks of the analysed documents -> E1…En)
    -> structured assessment by the LLM (prompt `requirement_analysis`, Pydantic schema)
    -> output checks (this module, deterministic):
         * every cited quote must appear verbatim in the chunk it references, otherwise it is
           dropped and reported; locators come from the chunks, never from the model;
         * element evidence references must exist; FOUND/PARTIAL elements without evidence are flagged;
         * numbers/dates in the suggested text that appear nowhere in the inputs are flagged
           as possibly invented company data;
         * inconsistencies between status and elements are flagged (the Requirements Engine of
           Phase 9 decides the final status; here `status` = the model's answer);
         * weak evidence, unvalidated elements, low confidence, missing own source => human review.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date
from typing import Any, Literal

import numpy as np
from pydantic import BaseModel, Field

from app.core.config import Settings
from app.models.analysis import Analysis, Evidence
from app.models.requirements import Requirement
from app.services.analysis.engine import EngineResult, evaluate
from app.services.analysis.temporal import requirement_is_temporal
from app.services.embeddings.base import EmbeddingProvider
from app.services.llm.base import ChatMessage, LLMProvider
from app.services.llm.prompts import PromptTemplate, load_prompt
from app.services.llm.structured import StructuredResult, run_structured
from app.services.rag.retrieval import RetrievalEngine, RetrievalFilters, RetrievalRequest, RetrievalResult
from app.services.requirements.elements import is_grounded, normalize_for_grounding

PROMPT_ID = "requirement_analysis"
# recorded for traceability, not model errors
INFORMATIONAL_ISSUES = {"regulatory_source_added", "object_mismatch", "element_refs_recovered"}
LOW_CONFIDENCE = 0.6
_NUMBER = re.compile(r"\b\d+(?:[.,/:]\d+)*\b")

AssessmentValue = Literal["CONFORME", "PARZIALE", "MANCANTE", "NON_APPLICABILE", "NON_DETERMINABILE"]


# ------------------------------------------------------------------------ structured output
RelationValue = Literal["PRIMARIO", "SECONDARIO", "CORRELATO", "FUORI_AMBITO"]
ApprovalAct = Literal["nessuno", "redazione", "revisione", "presa_visione", "presa_d_atto", "condivisione",
                      "pubblicazione", "validazione", "approvazione", "autorizzazione", "accettazione_rischio",
                      "ratifica", "delibera", "firma"]


class CompanyCitation(BaseModel):
    ref: str = Field(min_length=2, max_length=6, description="Riferimento, es. E1")
    quote: str = Field(min_length=3, max_length=800, description="Frase copiata alla lettera")
    kind: Literal["diretta", "indiretta", "dichiarazione"] = "diretta"


class CitedEvidence(BaseModel):
    ref: str = Field(min_length=2, max_length=6, description="Riferimento, es. S2")
    quote: str = Field(min_length=3, max_length=800, description="Frase copiata alla lettera")


class ElementAssessment(BaseModel):
    name: str = Field(min_length=2, max_length=160)
    requirement_quote: str = Field(default="", max_length=600, description="Testo del requisito, alla lettera")
    status: Literal["FOUND", "PARTIAL", "MISSING", "UNDETERMINED"]
    evidence_refs: list[str] = Field(default_factory=list, max_length=6)
    evidence_object: str = Field(default="", max_length=200, description="Oggetto su cui agisce l'evidenza")
    object_match: bool = True
    note: str = Field(default="", max_length=400)


class ApprovalCheck(BaseModel):
    required: bool
    act: ApprovalAct = "nessuno"
    approver: str | None = Field(default=None, max_length=200)
    competent: bool | None = None
    date: str | None = Field(default=None, max_length=40)
    evidence_ref: str | None = Field(default=None, max_length=6)


class RequirementAssessment(BaseModel):
    """Field order = reasoning order: relation first, then evidence and elements, verdict after."""

    relation: RelationValue
    relation_reason: str = Field(min_length=3, max_length=400)
    company_evidence: list[CompanyCitation] = Field(max_length=8)
    elements: list[ElementAssessment] = Field(max_length=20)
    approval: ApprovalCheck
    regulatory_evidence: list[CitedEvidence] = Field(max_length=6)
    status: AssessmentValue
    confidence: float = Field(ge=0, le=1)
    summary: str = Field(min_length=5, max_length=500)
    reason: str = Field(min_length=5, max_length=1500)
    corrective_actions: list[str] = Field(max_length=8)
    recommendations: list[str] = Field(default_factory=list, max_length=6)
    suggested_text: str | None = Field(default=None, max_length=3000)
    needs_human_review: bool


def elements_prompt(req: Requirement) -> tuple[str, str]:
    """Mandatory elements for the prompt and their provenance: validated | draft | none."""
    items = req.mandatory_elements or []
    if not items:
        return "Non definiti nel catalogo: ricavali dal solo testo del requisito.", "none"
    source = "validated" if req.elements_status == "validated" else "draft"
    header = ("(validati da una persona)" if source == "validated"
              else "(proposti automaticamente, non ancora validati: usali come guida)")
    lines = [f"- {e['name']}: {e.get('description') or ''}".rstrip(": ") for e in items]
    return header + "\n" + "\n".join(lines), source


# ------------------------------------------------------------------------------ evidence
@dataclass
class EvidenceChunk:
    ref: str
    chunk_id: str
    document_id: str
    filename: str
    citation: str
    text: str
    score: float
    ambiguous: bool = False  # contains a table whose cells cannot be attributed with certainty


@dataclass
class AssessmentContext:
    """What the model and the engine must know beyond the requirement and the evidence."""

    mode: str = "DOCUMENT_ANALYSIS"
    analysis_date: date | None = None
    catalog_context: str = "(catalogo documenti non disponibile)"
    temporal_context: str = "(nessun controllo temporale disponibile)"
    catalog_listed: bool = False
    expected_documents: list[dict[str, Any]] = field(default_factory=list)
    corpus_codes: set[str] = field(default_factory=set)
    temporal_problem: bool = False
    temporal_reasons: list[str] = field(default_factory=list)
    borderline_classification: bool = False


MODE_TEXT = {
    "DOCUMENT_ANALYSIS": "DOCUMENT_ANALYSIS — analisi di uno o pochi documenti: valuta ciò che il documento può "
                         "dimostrare; l'assenza di evidenze che spettano ad altri documenti NON è «Mancante».",
    "CORPUS_ANALYSIS": "CORPUS_ANALYSIS — è stato caricato l'intero corpus documentale: «Mancante» è possibile "
                       "dopo aver verificato i documenti attesi e le evidenze equivalenti.",
}


@dataclass
class CompanyCorpus:
    """All evidence chunks of the analysed documents, with their (normalised) vectors."""

    chunk_ids: list[str]
    document_ids: list[str]
    filenames: list[str]
    citations: list[str]
    texts: list[str]
    tokens: list[int]
    matrix: np.ndarray
    ambiguous: list[bool] = field(default_factory=list)

    def top(self, query: list[float], *, k: int, max_tokens: int, query_text: str = "") -> list[EvidenceChunk]:
        """Hybrid evidence search: semantic similarity fused (RRF) with a keyword channel, so that table rows
        (inventories, lists) that share the requirement's words but read differently are not lost."""
        if not self.chunk_ids:
            return []
        q = np.asarray(query, dtype=np.float32)
        q = q / (np.linalg.norm(q) or 1.0)
        scores = self.matrix @ q
        order = list(np.argsort(-scores))
        if query_text:
            kw = keyword_scores(query_text, self.texts)
            sem_rank = {j: r for r, j in enumerate(order, start=1)}
            kw_order = [j for j in np.argsort(-np.asarray(kw)) if kw[j] > 0]
            kw_rank = {j: r for r, j in enumerate(kw_order, start=1)}
            fused = {j: 1 / (RRF_K + sem_rank[j]) + (1 / (RRF_K + kw_rank[j]) if j in kw_rank else 0.0)
                     for j in range(len(self.chunk_ids))}
            reserved = kw_order[:KEYWORD_SLOTS]
            order = reserved + [j for j in sorted(fused, key=lambda j: -fused[j]) if j not in reserved]
        out: list[EvidenceChunk] = []
        used = 0
        for j in order:
            if len(out) >= k:
                break
            if out and used + self.tokens[j] > max_tokens:
                continue
            out.append(EvidenceChunk(f"E{len(out) + 1}", self.chunk_ids[j], self.document_ids[j], self.filenames[j],
                                     self.citations[j], self.texts[j], round(float(scores[j]), 4),
                                     bool(self.ambiguous[j]) if self.ambiguous else False))
            used += self.tokens[j]
        return out


RRF_K = 60
_WORD = re.compile(r"[a-zàèéìòù]{4,}")
STOPWORDS = {"dell", "dall", "nell", "sull", "all", "alla", "alle", "allo", "agli", "dalla", "dalle", "dallo",
             "dagli", "sulla", "sulle", "sullo", "sugli", "della", "delle", "dello", "degli",
             "nella", "nelle", "nello", "negli",
             "sono", "essere", "anche",
             "come", "questo", "questa", "quale", "quali", "loro", "ogni", "tutti", "tutte", "presente", "almeno",
             "relative", "relativi", "relativa", "relativo", "soggetto", "misura", "punto", "sistemi", "informativi",
             "rete", "mantenuto", "aggiornato", "elenco", "inventario", "documentato", "documentate", "adottate",
             "opportuno", "comunque", "qualora", "nonché", "inclusi", "incluse", "ambito", "riguardo", "accordo",
             "previsto", "previste", "base", "sensi", "modo", "fine", "fini", "attraverso", "mediante", "parte"}


STOP_STEMS = {w[:6] for w in STOPWORDS}
KEYWORD_SLOTS = 2  # best keyword matches always offered to the model


def _stems(text: str) -> set[str]:
    return {w[:6] for w in _WORD.findall(text.lower())} - STOP_STEMS


def key_overlap(element_text: str, texts: list[str]) -> tuple[float | None, set[str]]:
    """Share of the element's key word stems that appear in the given evidence texts (None: no key stems).

    Deterministic relevance arbiter: it confirms (or not) the model's claims that an evidence concerns
    another object, or that an element is missing although a pertinent evidence was cited."""
    key = _stems(element_text)
    if not key:
        return None, set()
    found = set().union(*(_stems(t) for t in texts)) if texts else set()
    hits = key & found
    return len(hits) / len(key), hits


# Statements by which a document restricts its own coverage (exclusions, exceptions, discretion). A requirement
# that asks for completeness (a list, an inventory, "tutti") cannot be CONFORME on a document declaring them.
LIMITATION_RE = re.compile(
    r"senza\s+(?:ulteriore\s+|alcuna\s+)?(?:registrazione|censimento|autorizzazione|tracciamento|approvazione)"
    r"|non\s+(?:sono|vengono|viene|è|risultano)\s+(?:più\s+)?(?:censit|inclus|registrat|riportat|tracciat|elencat"
    r"|considerat|censiti)\w*"
    r"|\besclus[oaie]\b|\besclusion\w*"
    r"|(?:solo|soltanto|unicamente)\s+(?:quando|se|qualora|nei\s+casi|per\s+i)"
    r"|a\s+(?:sua\s+)?discrezione|non\s+è\s+previst[oa]|salvo\s+(?:eccezioni|casi|diversa)"
    r"|su\s+base\s+volontaria|ove\s+ritenut", re.I)
COMPLETENESS_RE = re.compile(r"\belenc|\binventari|\bcensit|\btutt[ie]\b|\bregistr", re.I)


def scope_limitations(chunks: list[EvidenceChunk]) -> list[dict[str, str]]:
    """Coverage limitations declared in the passages shown to the model (sentence + locator)."""
    out: list[dict[str, str]] = []
    for c in chunks:
        for sentence in re.split(r"(?<=[.;:!?])\s+|\n", c.text):
            if LIMITATION_RE.search(sentence):
                out.append({"ref": c.ref, "citation": c.citation, "text": " ".join(sentence.split())[:300]})
    return out


def requirement_is_about_completeness(text: str) -> bool:
    return bool(COMPLETENESS_RE.search(text))


MISMATCH_MAX_OVERLAP = 0.34  # below: the evidence really does not mention the element's object
RELEVANT_MIN_OVERLAP = 0.5  # at or above (and >= 2 stems): a cited evidence pertains to the element
SHOWN_MIN_OVERLAP = 0.6  # at or above (and >= 3 stems): a shown, uncited passage pertains to the element


def keyword_scores(query_text: str, texts: list[str]) -> list[float]:
    """IDF-weighted overlap of word stems (first 6 letters) between the requirement and each chunk."""
    q = _stems(query_text)
    docs = [_stems(t) for t in texts]
    n = len(docs)
    df = {w: sum(1 for d in docs if w in d) for w in q}
    idf = {w: float(np.log((n + 1) / (df[w] + 0.5))) for w in q if df[w]}
    return [sum(idf.get(w, 0.0) for w in d & q) for d in docs]


def evidence_context(chunks: list[EvidenceChunk]) -> str:
    if not chunks:
        return "(nessun passaggio del documento aziendale è risultato pertinente)"
    return "\n\n---\n\n".join(
        f"[{c.ref}] {c.filename} — {c.citation}"
        + (" — ATTENZIONE: TABELLA AMBIGUA (valori non attribuibili con certezza alle colonne)" if c.ambiguous else "")
        + f"\n{c.text}" for c in chunks)


# ------------------------------------------------------------------------------ result
@dataclass
class Assessment:
    value: RequirementAssessment | None
    evidences: list[Evidence] = field(default_factory=list)
    elements: list[dict[str, Any]] = field(default_factory=list)
    issues: list[dict[str, Any]] = field(default_factory=list)
    review_reasons: list[str] = field(default_factory=list)
    retrieval: dict[str, Any] = field(default_factory=dict)
    trace_id: int | None = None
    llm: dict[str, Any] = field(default_factory=dict)
    elements_source: str = "none"
    ambiguous_evidence: bool = False
    limitations: list[dict[str, str]] = field(default_factory=list)


class RequirementAssessor:
    def __init__(self, settings: Settings, llm: LLMProvider, embedder: EmbeddingProvider,
                 engine: RetrievalEngine) -> None:
        self.settings = settings
        self.llm = llm
        self.embedder = embedder
        self.engine = engine

    @staticmethod
    def template() -> PromptTemplate:
        return load_prompt(PROMPT_ID)

    def regulatory(self, a: Analysis, req: Requirement, *, persist: bool = True) -> RetrievalResult:
        query = f"{req.measure_code} {req.description}" if req.kind == "security_measure" else \
            f"{req.requirement_id} {req.description}"
        request = RetrievalRequest(query=query[:2000], filters=RetrievalFilters(entity_type=a.entity_type))
        return self.engine.search(request, purpose="analysis", analysis_id=a.id, persist=persist)

    def assess(
        self, a: Analysis, req: Requirement, corpus: CompanyCorpus, query_vector: list[float],
        *, documents_label: str, extraction_partial: bool, persist: bool = True,
        company: list[EvidenceChunk] | None = None, context: AssessmentContext | None = None,
    ) -> Assessment:
        """`company` overrides the evidence search (evaluation with fixed evidence, spec §52)."""
        s = self.settings
        regulatory = self.regulatory(a, req, persist=persist)
        if company is None:
            company = corpus.top(query_vector, k=s.analysis_evidence_top_k, max_tokens=s.analysis_evidence_max_tokens,
                                 query_text=f"{req.description} {req.measure_description or ''}")
        ctx = context or AssessmentContext()
        elements_text, elements_source = elements_prompt(req)
        template = self.template()
        system, user = template.render(
            analysis_date=(ctx.analysis_date or date.today()).strftime("%d/%m/%Y"),
            analysis_mode=MODE_TEXT.get(ctx.mode, ctx.mode),
            requirement_id=req.requirement_id, requirement_title=req.title,
            measure_code=req.measure_code, measure_description=req.measure_description or "—",
            entity_type=a.entity_type, requirement_text=req.description, elements=elements_text,
            catalog_context=ctx.catalog_context, temporal_context=ctx.temporal_context,
            regulatory_context=regulatory.context or "(nessuna fonte recuperata)",
            documents=documents_label, company_context=evidence_context(company),
        )
        result: StructuredResult[RequirementAssessment] = run_structured(
            self.llm, [ChatMessage("system", system), ChatMessage("user", user)], RequirementAssessment,
            max_concurrent=s.max_concurrent_llm_jobs,
        )
        out = check_assessment(result.value, req, company, regulatory, elements_source, ctx)
        ensure_regulatory_source(out, req, regulatory)
        out.trace_id = regulatory.trace_id
        out.llm = result.meta()
        out.retrieval = {
            "regulatory_sources": [{"ref": c.source_ref, "chunk_id": c.chunk_id, "document_id": c.document_id,
                                    "citation": c.citation, "score": round(c.final_score, 5)}
                                   for c in regulatory.results],
            # The measure itself (any applicable annex/dataset) must be among the sources: the catalog
            # citation may point to the other entity type's annex, excluded by the applicability filter.
            "own_source_retrieved": any(c.requirement_id in own_codes(req) for c in regulatory.results),
            "company_evidence": [{"ref": c.ref, "chunk_id": c.chunk_id, "citation": c.citation, "score": c.score}
                                 for c in company],
            "best_company_score": max((c.score for c in company), default=0.0),
        }
        reasons = out.review_reasons
        if out.value is not None and out.value.needs_human_review:
            reasons.insert(0, "segnalato dal modello")
        if out.value is not None and out.value.confidence < LOW_CONFIDENCE:
            reasons.append(f"confidenza operativa bassa ({out.value.confidence:.2f})")
        if out.retrieval["best_company_score"] < s.analysis_evidence_min_score:
            reasons.append("evidenze aziendali deboli (similarità "
                           f"{out.retrieval['best_company_score']:.2f} < {s.analysis_evidence_min_score:.2f})")
        if not out.retrieval["own_source_retrieved"]:
            reasons.append("la fonte normativa del requisito non è tra le fonti recuperate")
        if elements_source != "validated":
            reasons.append("elementi obbligatori non validati da una persona" if elements_source == "draft"
                           else "elementi obbligatori non definiti nel catalogo (ricavati dal modello)")
        if extraction_partial:
            reasons.append("estrazione del documento parziale")
        return out


def own_codes(req: Requirement) -> set[str]:
    """Structural identifiers of the chunks that contain this requirement (measure code or incident code)."""
    return {req.measure_code, req.requirement_id}


def ensure_regulatory_source(out: Assessment, req: Requirement, regulatory: RetrievalResult) -> None:
    """Every finding shows its normative source (spec §60.23). If the model cited none that could be
    verified, the system adds the retrieved chunk of the requirement's own measure (or the best source),
    quoting the requirement text when it appears there. Recorded as an informational issue."""
    if any(e.kind == "regulatory" for e in out.evidences) or not regulatory.results:
        return
    codes = own_codes(req)
    chunk = next((c for c in regulatory.results if c.requirement_id in codes), regulatory.results[0])
    if is_grounded(req.description, chunk.text):
        quote = req.description
    else:
        text = " ".join(chunk.text.split())
        quote = text if len(text) <= 300 else text[:300].rsplit(" ", 1)[0] + " …"
    out.evidences.append(Evidence(
        position=len(out.evidences) + 1, kind="regulatory", ref=chunk.source_ref, document_id=chunk.document_id,
        document_title=chunk.document_title[:300], document_version=chunk.document_version,
        version_id=chunk.version_id, chunk_id=chunk.chunk_id, citation=chunk.citation[:300], quote=quote,
        grounded=True, score=round(chunk.final_score, 5)))
    out.issues.append({"type": "regulatory_source_added", "ref": chunk.source_ref, "chunk_id": chunk.chunk_id})


# ------------------------------------------------------------------------------ checks
def _numbers(text: str) -> set[str]:
    return set(_NUMBER.findall(text))


def check_assessment(
    value: RequirementAssessment, req: Requirement, company: list[EvidenceChunk], regulatory: RetrievalResult,
    elements_source: str, context: AssessmentContext | None = None,
) -> Assessment:
    ctx = context or AssessmentContext()
    out = Assessment(value=value, elements_source=elements_source)
    out.limitations = scope_limitations(company)
    company_by_ref = {c.ref: c for c in company}
    regulatory_by_ref = {c.source_ref: c for c in regulatory.results}
    position = 0

    seen: set[tuple[str, str]] = set()
    for kind, items, refs in (("company", value.company_evidence, company_by_ref),
                              ("regulatory", value.regulatory_evidence, regulatory_by_ref)):
        for item in items:
            ref = item.ref.strip().strip("[]").upper()
            key = (ref, normalize_for_grounding(item.quote))
            if key in seen:
                continue
            seen.add(key)
            chunk = refs.get(ref)
            if chunk is None:
                out.issues.append({"type": "unknown_reference", "kind": kind, "ref": item.ref, "quote": item.quote})
                continue
            text = chunk.text
            if not is_grounded(item.quote, text):
                out.issues.append({"type": "citation_not_found", "kind": kind, "ref": ref, "quote": item.quote})
                continue
            position += 1
            if kind == "company":
                assert isinstance(chunk, EvidenceChunk)
                out.evidences.append(Evidence(
                    position=position, kind=kind, ref=ref, document_id=chunk.document_id,
                    document_title=chunk.filename, chunk_id=chunk.chunk_id, citation=chunk.citation[:300],
                    quote=item.quote.strip(), grounded=True, score=chunk.score,
                    evidence_kind=getattr(item, "kind", "diretta"), ambiguous=chunk.ambiguous))
            else:
                out.evidences.append(Evidence(
                    position=position, kind=kind, ref=ref, document_id=chunk.document_id,  # type: ignore[union-attr]
                    document_title=chunk.document_title[:300], document_version=chunk.document_version,  # type: ignore[union-attr]
                    version_id=chunk.version_id, chunk_id=chunk.chunk_id,  # type: ignore[union-attr]
                    citation=chunk.citation[:300], quote=item.quote.strip(), grounded=True,
                    score=round(chunk.final_score, 5)))  # type: ignore[union-attr]

    cited_company = {e.ref for e in out.evidences if e.kind == "company"}
    kinds_by_ref: dict[str, list[str]] = {}
    for e in out.evidences:
        if e.kind == "company":
            kinds_by_ref.setdefault(e.ref, []).append(e.evidence_kind or "diretta")
    catalog = {normalize_for_grounding(e["name"]): e for e in req.mandatory_elements or []}
    assessed: set[str] = set()
    for el in value.elements:
        refs = [r.strip().strip("[]").upper() for r in el.evidence_refs]
        if not refs and el.status in ("FOUND", "PARTIAL"):
            # the model sometimes names the evidence in the note ("evidenziato in E2") instead of the field:
            # recover it, but only references that really exist
            noted = [r.upper() for r in re.findall(r"\b[Ee]\d{1,2}\b", f"{el.note} {el.evidence_object}")]
            refs = [r for r in dict.fromkeys(noted) if r in company_by_ref]
            if refs:
                out.issues.append({"type": "element_refs_recovered", "element": el.name, "refs": refs})
        valid = [r for r in refs if r in company_by_ref]
        if len(valid) != len(refs):
            out.issues.append({"type": "unknown_reference", "kind": "element", "element": el.name,
                               "refs": [r for r in refs if r not in company_by_ref]})
        key = normalize_for_grounding(el.name)
        cat = catalog.get(key)
        if cat is not None:
            assessed.add(key)
        supported = bool(valid)
        if el.status in ("FOUND", "PARTIAL") and not supported:
            out.issues.append({"type": "element_without_evidence", "element": el.name, "status": el.status})
        # Without catalog elements the model derives them: each must be anchored in the requirement
        # text, otherwise it is an obligation imported from other points/sources (out of scope).
        in_scope = bool(catalog) or is_grounded(el.requirement_quote, req.description)
        if not in_scope:
            out.issues.append({"type": "element_not_in_requirement", "element": el.name,
                               "requirement_quote": el.requirement_quote})
        ambiguous_only = bool(valid) and all(company_by_ref[r].ambiguous for r in valid)
        if ambiguous_only and el.status in ("FOUND", "PARTIAL"):
            out.ambiguous_evidence = True
        if el.status in ("FOUND", "PARTIAL") and el.object_match is False:
            out.issues.append({"type": "object_mismatch", "element": el.name, "evidence_object": el.evidence_object})
        out.elements.append({
            "name": el.name.strip(), "status": el.status, "evidence_refs": valid, "note": el.note.strip(),
            "requirement_quote": el.requirement_quote.strip() or None,
            "catalog_element_id": cat["id"] if cat else None,
            "supported": supported, "cited": any(r in cited_company for r in valid), "in_scope": in_scope,
            "evidence_object": el.evidence_object.strip() or None, "object_match": el.object_match,
            "evidence_kinds": sorted({k for r in valid for k in kinds_by_ref.get(r, [])}),
            "ambiguous_only": ambiguous_only,
        })
    if catalog:
        missing = [e["name"] for k, e in catalog.items() if k not in assessed]
        if missing:
            out.issues.append({"type": "catalog_element_not_assessed", "elements": missing})

    unreferenced = [e for e in out.elements if e["status"] in ("FOUND", "PARTIAL") and not e["evidence_refs"]]
    used = {r for e in out.elements for r in e["evidence_refs"]}
    free = [r for r in dict.fromkeys(e.ref for e in out.evidences if e.kind == "company") if r not in used]
    if len(unreferenced) == 1 and free:
        # one claimed element without references and verified citations used by no other element: they are its own
        el = unreferenced[0]
        el["evidence_refs"], el["supported"], el["cited"] = free, True, True
        el["evidence_kinds"] = sorted({k for r in free for k in kinds_by_ref.get(r, [])})
        el["ambiguous_only"] = all(company_by_ref[r].ambiguous for r in free)
        out.issues = [i for i in out.issues if not (i["type"] == "element_without_evidence"
                                                    and i.get("element") == el["name"])]
        out.issues.append({"type": "element_refs_recovered", "element": el["name"], "refs": free})

    quotes_by_ref: dict[str, list[str]] = {}
    for e in out.evidences:
        if e.kind == "company":
            quotes_by_ref.setdefault(e.ref, []).append(e.quote)
    for el in out.elements:
        element_text = el.get("requirement_quote") or el["name"]
        if el["status"] in ("FOUND", "PARTIAL") and el.get("object_match") is False:
            texts = [company_by_ref[r].text for r in el["evidence_refs"] if r in company_by_ref]
            ratio, _ = key_overlap(element_text, texts)
            el["mismatch_confirmed"] = ratio is not None and ratio < MISMATCH_MAX_OVERLAP
            if not el["mismatch_confirmed"]:
                out.issues.append({"type": "object_mismatch_not_confirmed", "element": el["name"],
                                   "overlap": round(ratio or 0, 2)})
        elif el["status"] == "MISSING":
            # the model says "missing" but a verified citation it made contains most of the element's key words:
            # the document does treat it (at least partially) — never declare it absent
            relevant = []
            for ref, quotes in quotes_by_ref.items():
                ratio, hits = key_overlap(element_text, quotes)
                if ratio is not None and ratio >= RELEVANT_MIN_OVERLAP and len(hits) >= 2:
                    relevant.append(ref)
            if not relevant and (value.relation in ("PRIMARIO", "SECONDARIO") or ctx.catalog_listed):
                # no citation at all: a passage the model was shown that contains most of the key words (stricter
                # threshold, the right document only) still shows the obligation is treated
                for c in company:
                    ratio, hits = key_overlap(element_text, [c.text])
                    if ratio is not None and ratio >= SHOWN_MIN_OVERLAP and len(hits) >= 3:
                        relevant.append(c.ref)
            if relevant:
                el.update(status="PARTIAL", model_status="MISSING", evidence_refs=relevant, supported=True,
                          cited=True, evidence_kinds=sorted({k for r in relevant for k in kinds_by_ref.get(r, [])}),
                          ambiguous_only=all(company_by_ref[r].ambiguous for r in relevant))
                out.issues.append({"type": "missing_element_with_pertinent_evidence", "element": el["name"],
                                   "refs": relevant})

    statuses = {e["status"] for e in out.elements}
    if value.status == "CONFORME" and ("MISSING" in statuses or "PARTIAL" in statuses):
        out.issues.append({"type": "status_inconsistent", "detail": "CONFORME con elementi mancanti o parziali"})
    if value.status in ("CONFORME", "PARZIALE") and not cited_company:
        out.issues.append({"type": "status_inconsistent",
                           "detail": f"{value.status} senza evidenze aziendali verificate"})
    if value.status == "MANCANTE" and "FOUND" in statuses:
        out.issues.append({"type": "status_inconsistent", "detail": "MANCANTE con elementi presenti"})

    if value.suggested_text:
        known = _numbers(" ".join([req.description, req.measure_description or "", regulatory.context,
                                   *(c.text for c in company)]))
        invented = sorted(_numbers(value.suggested_text) - known)
        if invented:
            out.issues.append({"type": "possible_invented_data", "values": invented})

    labels = {
        "citation_not_found": "citazioni non trovate alla lettera nelle fonti (scartate)",
        "unknown_reference": "riferimenti a fonti inesistenti (scartati)",
        "element_without_evidence": "elementi dichiarati presenti senza evidenza",
        "catalog_element_not_assessed": "elementi del catalogo non valutati dal modello",
        "status_inconsistent": "stato non coerente con gli elementi",
        "possible_invented_data": "testo suggerito con dati non presenti nel documento",
        "element_not_in_requirement": "elementi non presenti nel testo del requisito (esclusi dalla verifica)",
        "object_mismatch": "evidenze riferite a un oggetto diverso da quello richiesto",
        "object_mismatch_not_confirmed": "possibile oggetto diverso segnalato dal modello, non confermato dal testo",
        "missing_element_with_pertinent_evidence": "elemento indicato come mancante ma con evidenza pertinente "
                                                   "citata: considerato parziale",
    }
    for t in dict.fromkeys(i["type"] for i in out.issues):
        if t in labels:
            out.review_reasons.append(labels[t])
    return out


def verify(result: Assessment, req: Requirement, settings: Settings,
           context: AssessmentContext | None = None) -> EngineResult:
    """Requirements Engine on an assessment (shared by the pipeline and the evaluation)."""
    v = result.value
    assert v is not None
    ctx = context or AssessmentContext()
    return evaluate(
        llm_status=v.status, llm_confidence=v.confidence, model_elements=result.elements,
        catalog_elements=req.mandatory_elements or [], elements_source=result.elements_source,
        company_citations=sum(1 for e in result.evidences if e.kind == "company"),
        weak_evidence=result.retrieval.get("best_company_score", 1.0) < settings.analysis_evidence_min_score,
        output_issue_types=[i["type"] for i in result.issues if i["type"] not in INFORMATIONAL_ISSUES],
        relation=v.relation, catalog_listed=ctx.catalog_listed, mode=ctx.mode,
        expected_documents=ctx.expected_documents, corpus_codes=ctx.corpus_codes,
        requirement_temporal=requirement_is_temporal(req.description), temporal_problem=ctx.temporal_problem,
        temporal_reasons=ctx.temporal_reasons, approval=v.approval.model_dump(), analysis_date=ctx.analysis_date,
        ambiguous_evidence=result.ambiguous_evidence, borderline_classification=ctx.borderline_classification,
        scope_limitations=[x["text"] for x in result.limitations]
        if requirement_is_about_completeness(req.description) else [],
    )
