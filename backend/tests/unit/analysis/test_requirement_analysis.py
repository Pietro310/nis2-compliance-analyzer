"""Requirement-by-requirement analysis (Phase 8): retrieval + evidence + structured LLM assessment,
output checks (grounding, references, invented data, consistency), failures, rerun, deletion."""

from __future__ import annotations

import json
import re

from app.core.database import get_session_factory
from app.core.errors import OllamaUnavailableError
from app.main import app
from app.models.retrieval import RetrievalTrace
from tests.unit.analysis.test_analysis_api import (
    GROUNDED_QUOTE,
    classification,
    start,
    upload_doc,
)

_BLOCK = re.compile(r"\[(E\d+|S\d+)\][^\n]*\n(?:Riferimento: [^\n]*\n)?(.*?)(?=\n\n---\n\n|\n\nEVIDENZE|\Z)", re.S)


def blocks(messages) -> dict[str, str]:
    return {ref: text.strip() for ref, text in _BLOCK.findall(messages[-1].content)}


def ref_with(messages, needle: str, prefix: str = "E") -> str | None:
    return next((r for r, t in blocks(messages).items() if r.startswith(prefix) and needle in t), None)


def assessment(status="PARZIALE", *, company=None, regulatory=None, elements=None, suggested=None, confidence=0.8,
               review=False):
    """Scripted LLM answer: callables of the prompt messages so that references match what was shown."""

    def answer(messages):
        e = ref_with(messages, "riesaminati") or "E1"
        s = next((r for r in blocks(messages) if r.startswith("S")), "S1")
        s_text = blocks(messages).get(s, "")
        return json.dumps({
            "company_evidence": company(e) if company else [{"ref": e, "quote": GROUNDED_QUOTE}],
            "elements": elements(e) if elements else [
                {"name": "Riesame dei ruoli", "status": "FOUND", "evidence_refs": [e], "note": "",
                 "requirement_quote": "I ruoli sono riesaminati almeno ogni due anni"},
                {"name": "Registro dei ruoli", "status": "MISSING", "evidence_refs": [], "note": "",
                 "requirement_quote": "documentati in un registro"}],
            "regulatory_evidence": regulatory(s) if regulatory else [{"ref": s, "quote": " ".join(s_text.split()[:8])}],
            "status": status, "confidence": confidence, "summary": "Requisito coperto in parte.",
            "reason": "Il riesame è previsto, manca il registro.", "corrective_actions": ["Istituire il registro."],
            "suggested_text": suggested, "needs_human_review": review,
        })

    return answer


def prepare(aclient, *answers):
    aclient.llm.answers = [classification(("b", GROUNDED_QUOTE)), *answers]
    a = start(aclient, [upload_doc(aclient).json()["id"]]).json()
    return aclient.get(f"/api/analyses/{a['id']}").json()


def select_only(aclient, a, ids: set[str]):
    reqs = aclient.get(f"/api/analyses/{a['id']}/requirements").json()
    changes = [{"id": r["id"], "selected": r["requirement_id"] in ids} for r in reqs]
    aclient.patch(f"/api/analyses/{a['id']}/requirements", json={"changes": changes})


def run(aclient, a):
    r = aclient.post(f"/api/analyses/{a['id']}/run")
    assert r.status_code == 202, r.text
    return aclient.get(f"/api/analyses/{a['id']}").json(), aclient.get(f"/api/analyses/{a['id']}/findings").json()


def test_requirement_analysis_produces_grounded_findings(aclient):
    a = prepare(aclient)
    assert a["status"] == "PREPARED" and a["can_run_requirements"]
    select_only(aclient, a, {"GV.RR-02.2"})
    aclient.llm.answers = [assessment(
        company=lambda e: [{"ref": e, "quote": GROUNDED_QUOTE},
                           {"ref": e, "quote": "Il registro è approvato dal consiglio ogni mese"},  # invented
                           {"ref": "E9", "quote": "qualcosa"}],  # unknown reference
        suggested="Il registro dei ruoli è tenuto da [RESPONSABILE DA DEFINIRE] e aggiornato ogni 30 giorni.",
    )]
    a, findings = run(aclient, a)
    assert a["status"] == "COMPLETED" and a["analyzed_at"]
    assert a["summary"]["findings"] == {"PARZIALE": 1} and a["summary"]["failed"] == 0
    assert any(p["prompt_id"] == "requirement_analysis" for p in a["prompts"])
    f = findings[0]
    assert f["requirement_id"] == "GV.RR-02.2" and f["status"] == "PARZIALE" and f["llm_status"] == "PARZIALE"
    assert f["covered_elements"] == ["Riesame dei ruoli"] and f["missing_elements"] == ["Registro dei ruoli"]
    # only the verbatim quote survives; the locator comes from the chunk, not from the model
    assert [e["quote"] for e in f["company_evidence"]] == [GROUNDED_QUOTE]
    ev = f["company_evidence"][0]
    assert ev["document_title"] == "politica.md" and "Ruoli e responsabilità" in ev["citation"]
    assert f["regulatory_evidence"]
    assert f["regulatory_evidence"][0]["document_id"] in {"ALL1", "ALL2", "DS-IMP", "DS-ESS"}
    issues = {i["type"] for i in f["validation_issues"]}
    assert {"citation_not_found", "unknown_reference", "possible_invented_data"} <= issues
    assert next(i for i in f["validation_issues"] if i["type"] == "possible_invented_data")["values"] == ["30"]
    assert f["needs_human_review"]
    reasons = " ".join(f["review_reasons"])
    assert "citazioni non trovate" in reasons and "dati non presenti" in reasons
    assert "elementi obbligatori non definiti" in reasons  # catalog without elements for this requirement
    # the retrieval behind the finding is traceable (debug RAG)
    with app.dependency_overrides[get_session_factory]()() as s:
        trace = s.get(RetrievalTrace, f["retrieval_trace_id"])
        assert trace.analysis_id == a["id"] and trace.purpose == "analysis"
    # the prompt gave the model the requirement, sources and evidence — never the whole document unbounded
    prompt = aclient.llm.calls[-1][1].content
    assert "GV.RR-02.2" in prompt and "[S1]" in prompt and "[E1]" in prompt


def test_catalog_elements_are_used_and_inconsistent_status_is_flagged(aclient):
    a = prepare(aclient)
    reqs = {r["requirement_id"]: r for r in aclient.get("/api/requirements").json()}
    aclient.patch(f"/api/requirements/{reqs['GV.RR-02.2']['id']}", json={"mandatory_elements": [
        {"name": "Riesame dei ruoli", "description": "almeno ogni due anni", "evidence_quote": "riesaminati"},
        {"name": "Registro dei ruoli", "description": "", "evidence_quote": "registro"}]})
    aclient.post(f"/api/requirements/{reqs['GV.RR-02.2']['id']}/validate", json={})
    select_only(aclient, a, {"GV.RR-02.2"})
    aclient.llm.answers = [assessment("CONFORME", elements=lambda e: [
        {"name": "Riesame dei ruoli", "status": "FOUND", "evidence_refs": [e], "note": ""}])]
    _, findings = run(aclient, a)
    f = findings[0]
    assert f["elements_source"] == "validated"
    assert "(validati da una persona)" in aclient.llm.calls[-1][1].content
    issues = {i["type"]: i for i in f["validation_issues"]}
    assert issues["catalog_element_not_assessed"]["elements"] == ["Registro dei ruoli"]
    # the model said CONFORME, but a catalog element was not assessed: the engine counts it as missing
    assert f["llm_status"] == "CONFORME" and f["status"] == "PARZIALE" and f["needs_human_review"]
    assert f["engine"]["engine_status"] == "PARZIALE" and f["engine"]["coverage"] == {"COVERED": 1, "NOT_ASSESSED": 1}
    assert any("CONFORME → PARZIALE" in r for r in f["review_reasons"])
    assert f["confidence"] <= 0.5 < f["llm_confidence"]


def test_element_claimed_present_without_evidence_is_flagged(aclient):
    a = prepare(aclient)
    select_only(aclient, a, {"GV.RR-02.1"})
    aclient.llm.answers = [assessment("CONFORME", company=lambda e: [], elements=lambda e: [
        {"name": "Approvazione organi", "status": "FOUND", "evidence_refs": [], "note": ""}])]
    _, findings = run(aclient, a)
    types = {i["type"] for i in findings[0]["validation_issues"]}
    assert {"element_without_evidence", "status_inconsistent"} <= types
    assert findings[0]["elements"][0]["supported"] is False


def test_invalid_model_output_fails_only_that_requirement(aclient):
    a = prepare(aclient)
    select_only(aclient, a, {"GV.RR-02.1", "GV.RR-02.2"})
    aclient.llm.answers = ["non json", "{}", assessment()]  # 1st requirement: output + repair invalid
    a, findings = run(aclient, a)
    assert a["status"] == "COMPLETED" and a["summary"]["failed"] == 1
    failed = next(f for f in findings if f["outcome"] == "failed")
    assert failed["status"] == "NON_DETERMINABILE" and failed["error_code"] == "ANALYSIS_FAILED"
    assert failed["needs_human_review"]
    assert sum(f["outcome"] == "ok" for f in findings) == 1


def test_model_unavailable_fails_the_analysis_and_retry_repeats_only_the_requirements(aclient):
    a = prepare(aclient)
    select_only(aclient, a, {"GV.RR-02.2"})

    def down(_messages):
        raise OllamaUnavailableError("Ollama non raggiungibile (test)")

    aclient.llm.answers = [down]
    a, findings = run(aclient, a)
    assert a["status"] == "FAILED" and "Ollama" in a["error_message"] and findings == []
    calls = len(aclient.llm.calls)
    aclient.llm.answers = [assessment()]
    assert aclient.post(f"/api/analyses/{a['id']}/retry").status_code == 202
    a = aclient.get(f"/api/analyses/{a['id']}").json()
    assert a["status"] == "COMPLETED"
    assert len(aclient.llm.calls) == calls + 1  # no new classification: the preparation is kept


def test_run_rules_rerun_and_deletion(aclient):
    runner_free = aclient.post("/api/analyses/00000000-0000-0000-0000-000000000000/run")
    assert runner_free.status_code == 404
    a = prepare(aclient)
    select_only(aclient, a, set())
    r = aclient.post(f"/api/analyses/{a['id']}/run")
    assert r.status_code == 409 and "almeno un requisito" in r.json()["error"]["message"]
    select_only(aclient, a, {"GV.RR-02.1", "GV.RR-02.2"})
    aclient.llm.answers = [assessment(), assessment("MANCANTE")]
    a, findings = run(aclient, a)
    assert len(findings) == 2
    # after ANALYZED the selection can change and the analysis can be repeated: findings are replaced
    select_only(aclient, a, {"GV.RR-02.2"})
    aclient.llm.answers = [assessment("CONFORME", elements=lambda e: [
        {"name": "Riesame dei ruoli", "status": "FOUND", "evidence_refs": [e], "note": "",
         "requirement_quote": "I ruoli sono riesaminati almeno ogni due anni e documentati in un registro"}])]
    a, findings = run(aclient, a)
    assert [f["requirement_id"] for f in findings] == ["GV.RR-02.2"] and findings[0]["status"] == "CONFORME"
    assert aclient.delete(f"/api/analyses/{a['id']}").status_code == 204
    with app.dependency_overrides[get_session_factory]()() as s:
        for table in ("findings", "evidences"):
            assert s.connection().exec_driver_sql(f"SELECT COUNT(*) FROM {table}").scalar() == 0
        assert s.query(RetrievalTrace).filter(RetrievalTrace.analysis_id == a["id"]).count() == 0


def test_elements_not_in_the_requirement_text_are_out_of_scope(aclient):
    a = prepare(aclient)
    select_only(aclient, a, {"GV.RR-02.2"})
    aclient.llm.answers = [assessment("PARZIALE", elements=lambda e: [
        {"name": "Riesame dei ruoli", "status": "FOUND", "evidence_refs": [e], "note": "",
         "requirement_quote": "I ruoli sono riesaminati almeno ogni due anni e documentati in un registro"},
        {"name": "Verifica di conformità normativa", "status": "MISSING", "evidence_refs": [], "note": "",
         "requirement_quote": "è verificata la conformità alla normativa"}])]  # imported from elsewhere
    _, findings = run(aclient, a)
    f = findings[0]
    out = next(e for e in f["elements"] if e["name"] == "Verifica di conformità normativa")
    assert out["in_scope"] is False
    assert any(i["type"] == "element_not_in_requirement" for i in f["validation_issues"])
    assert f["engine"]["engine_status"] == "CONFORME"  # the in-scope element is covered
    assert f["status"] == "PARZIALE" and f["needs_human_review"]  # never promoted: a person decides


def test_every_finding_shows_a_regulatory_source(aclient):
    a = prepare(aclient)
    select_only(aclient, a, {"GV.RR-02.2"})
    aclient.llm.answers = [assessment(regulatory=lambda s: [])]  # the model cites no normative source
    _, findings = run(aclient, a)
    f = findings[0]
    assert len(f["regulatory_evidence"]) == 1  # added by the system (spec §60.23)
    src = f["regulatory_evidence"][0]
    assert src["quote"] == f["requirement_text"] and "GV.RR-02" in src["citation"]
    assert [i["type"] for i in f["validation_issues"]] == ["regulatory_source_added"]
    assert "output_issues" not in f["engine"]["confidence_caps"]  # not treated as a model error
