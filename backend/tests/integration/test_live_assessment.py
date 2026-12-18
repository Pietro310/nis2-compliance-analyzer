"""Assessment quality with the REAL model (spec §51 "RAG test", §52 answer quality).

The regulatory source and the company evidence are fixed here, so this measures the
LLM assessment only — never confused with retrieval quality.

Run with:  pytest -m integration tests/integration/test_live_assessment.py
"""

from __future__ import annotations

import pytest

from app.core.config import get_settings
from app.core.dependencies import get_llm_provider
from app.services.analysis.assessment import (
    EvidenceChunk,
    RequirementAssessment,
    check_assessment,
    evidence_context,
)
from app.services.llm.base import ChatMessage
from app.services.llm.prompts import load_prompt
from app.services.llm.structured import run_structured
from app.services.rag.retrieval import RetrievalFilters, RetrievalResult, RetrievedChunk

pytestmark = pytest.mark.integration

REQUIREMENT = ("Il soggetto NIS designa un responsabile della revisione delle utenze privilegiate. La revisione "
               "è effettuata con periodicità almeno semestrale ed è documentata in un apposito registro.")
ELEMENTS = [
    {"id": "e1", "name": "Responsabile della revisione", "description": "è designato un responsabile"},
    {"id": "e2", "name": "Periodicità della revisione", "description": "almeno semestrale"},
    {"id": "e3", "name": "Evidenza documentata", "description": "registro delle revisioni"},
]
# Responsible + evidence present, periodicity absent -> expected PARZIALE, never CONFORME.
COMPANY = [
    "Il Responsabile IT è designato quale responsabile della revisione delle utenze con privilegi amministrativi.",
    "Gli esiti di ogni revisione delle utenze privilegiate sono riportati nel registro RG-07, conservato dal "
    "Responsabile IT.",
    "Le utenze privilegiate sono assegnate secondo il principio del privilegio minimo.",
]


class _Req:
    requirement_id = "TEST-01.1"
    measure_code = "TEST-01"
    title = "Revisione delle utenze privilegiate"
    measure_description = "Le utenze privilegiate sono gestite e riesaminate."
    description = REQUIREMENT
    mandatory_elements = ELEMENTS
    elements_status = "validated"


def _regulatory() -> RetrievalResult:
    chunk = RetrievedChunk(
        source_ref="S1", chunk_id="c1", document_id="TEST-REG", document_title="Misure di prova",
        document_version="1", version_id="v1", authority_level="authoritative", source_type="technical_specification",
        entity_types=["importante"], citation="pagina 3 – §1.1 TEST-01", section_path=["TEST-01"],
        requirement_id="TEST-01", requirement_family=None, identifiers=["TEST-01"], text=REQUIREMENT,
        matched_by=["requirement"], ranks={}, rrf_score=1.0, authority_weight=1.1, final_score=1.1)
    context = ("[S1] Misure di prova (v1; autorevolezza: authoritative; id: TEST-REG)\n"
               f"Riferimento: {chunk.citation}\n{REQUIREMENT}")
    return RetrievalResult(query="q", normalized_query="q", detected_identifiers=[], filters=RetrievalFilters(),
                           results=[chunk], context=context, context_token_estimate=100)


def test_missing_periodicity_is_never_assessed_as_compliant():
    settings = get_settings()
    company = [EvidenceChunk(f"E{i}", f"k{i}", "doc", "procedura_utenze.docx", f"sezione «2» / paragrafo {i}", t, 0.8)
               for i, t in enumerate(COMPANY, start=1)]
    regulatory = _regulatory()
    template = load_prompt("requirement_analysis")
    elements = "(validati da una persona)\n" + "\n".join(f"- {e['name']}: {e['description']}" for e in ELEMENTS)
    system, user = template.render(
        analysis_date="30/09/2026", analysis_mode="DOCUMENT_ANALYSIS",
        catalog_context="Documenti previsti dal catalogo per questo requisito: TEST-DOC – Procedura utenze "
                        "privilegiate\nIl documento analizzato È tra quelli previsti per il requisito "
                        "(relazione PRIMARIO).",
        temporal_context="(nessuna data o anomalia rilevata dal sistema)",
        requirement_id=_Req.requirement_id, requirement_title=_Req.title, measure_code=_Req.measure_code,
        measure_description=_Req.measure_description, entity_type="importante", requirement_text=REQUIREMENT,
        elements=elements, regulatory_context=regulatory.context, documents="procedura_utenze.docx",
        company_context=evidence_context(company))
    result = run_structured(get_llm_provider(), [ChatMessage("system", system), ChatMessage("user", user)],
                            RequirementAssessment, max_concurrent=settings.max_concurrent_llm_jobs)
    v = result.value
    assert v.status != "CONFORME", v.model_dump()
    assert v.status == "PARZIALE", v.model_dump()
    by_name = {e.name: e.status for e in v.elements}
    assert by_name.get("Periodicità della revisione") == "MISSING", by_name
    assert by_name.get("Responsabile della revisione") == "FOUND", by_name
    checked = check_assessment(v, _Req(), company, regulatory, "validated")  # type: ignore[arg-type]
    assert any(e.kind == "company" for e in checked.evidences)  # at least one verbatim company citation
    if v.suggested_text:
        # the periodicity must come from the requirement ("semestrale", possibly rephrased as 6 months)
        # or be a placeholder — never a different, invented value
        text = v.suggested_text.lower()
        assert any(x in text for x in ("semestral", "sei mesi", "6 mesi", "sei (6) mesi", "[")), v.suggested_text
        invented = next((i["values"] for i in checked.issues if i["type"] == "possible_invented_data"), [])
        assert set(invented) <= {"6"}, invented  # "6" = rephrased "semestrale": flagged, conservatively
