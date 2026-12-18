"""Report and human review (Phase 10, spec §30, §31)."""

from __future__ import annotations

import csv
import io

from app.core.database import get_session_factory
from app.main import app
from app.models.analysis import Analysis
from app.services.analysis.report import DISCLAIMER
from tests.unit.analysis.test_requirement_analysis import assessment, prepare, run, select_only


def completed(aclient, *answers):
    a = prepare(aclient)
    select_only(aclient, a, {"GV.RR-02.1", "GV.RR-02.2"})
    aclient.llm.answers = list(answers) or [assessment(), assessment("MANCANTE", company=lambda e: [],
                                                                      elements=lambda e: [])]
    return run(aclient, a)


def test_completed_analysis_has_a_report_with_all_sections(aclient):
    a, findings = completed(aclient)
    assert a["status"] == "COMPLETED" and a["finished_at"]
    r = aclient.get(f"/api/analyses/{a['id']}/report").json()
    assert r["version"] == 1 and r["reason"] == "analysis_completed"
    c = r["content"]
    assert c["disclaimer"] == DISCLAIMER
    info = c["analysis"]
    assert info["id"] == a["id"] and info["llm_model"] == "fake-llm:1" and info["embedding_model"] == "fake-bow:1"
    assert info["kb_fingerprint"] and info["documents"][0]["filename"] == "politica.md"
    assert info["regulatory_sources_cited"] and info["engine_version"]
    s = c["executive_summary"]
    assert s["requirements_analyzed"] == 2 and s["parziale"] + s["mancante"] + s["non_determinabile"] == 2
    f = next(x for x in c["findings"] if x["company_evidence"])  # the requirement assessed with evidence
    assert f["company_evidence"][0]["citation"] and f["corrective_actions"] and f["human_review"]["status"] == "pending"

    html = aclient.get(r["html_url"])
    assert html.status_code == 200 and html.headers["content-type"].startswith("text/html")
    body = html.text
    for section in ("Informazioni analisi", "Executive summary", "Matrice dei requisiti", "Dettaglio dei requisiti",
                    "GV.RR-02.1", "GV.RR-02.2", "Non costituisce una certificazione"):
        assert section in body
    rows = list(csv.reader(io.StringIO(aclient.get(r["csv_url"]).text.lstrip("﻿")), delimiter=";"))
    assert rows[0][:3] == ["Requisito", "Titolo", "Stato"] and len(rows) == 3
    assert aclient.get(f"/api/analyses/{a['id']}/report.html?download=true").headers[
        "content-disposition"].startswith("attachment")


def test_model_text_is_escaped_in_the_html_report(aclient):
    evil = assessment()

    def answer(messages):
        import json
        d = json.loads(evil(messages))
        d["summary"] = "<script>alert(1)</script> sintesi"
        return json.dumps(d)

    a, _ = completed(aclient, answer, assessment("MANCANTE"))
    body = aclient.get(f"/api/analyses/{a['id']}/report.html").text
    assert "<script>alert(1)</script>" not in body and "&lt;script&gt;" in body


def test_human_review_overrides_status_and_regenerates_the_report(aclient):
    a, findings = completed(aclient)
    f = next(x for x in findings if x["requirement_id"] == "GV.RR-02.2")
    url = f"/api/analyses/{a['id']}/findings/{f['id']}"
    bad = aclient.patch(url, json={"decision": "override", "status": "CONFORME"})
    assert bad.status_code == 422  # a note is mandatory to override
    out = aclient.patch(url, json={"decision": "override", "status": "CONFORME",
                                   "note": "Registro verificato in sede di audit."}).json()
    assert out["review_status"] == "overridden" and out["effective_status"] == "CONFORME"
    assert out["status"] == f["status"]  # the engine decision is kept for traceability
    detail = aclient.get(f"/api/analyses/{a['id']}").json()
    assert detail["summary"]["findings"].get("CONFORME") == 1 and detail["summary"]["human_reviewed"] == 1
    reports = aclient.get(f"/api/analyses/{a['id']}/reports").json()
    assert [r["version"] for r in reports] == [2, 1] and reports[0]["reason"] == "human_review"
    latest = aclient.get(f"/api/analyses/{a['id']}/report").json()["content"]
    rf = next(x for x in latest["findings"] if x["requirement_id"] == "GV.RR-02.2")
    assert rf["status"] == "CONFORME" and rf["engine_status"] == f["status"]
    assert rf["human_review"]["note"] == "Registro verificato in sede di audit."
    assert latest["executive_summary"]["human_reviewed"] == 1
    old = aclient.get(f"/api/analyses/{a['id']}/report?version=1").json()["content"]
    assert next(x for x in old["findings"] if x["requirement_id"] == "GV.RR-02.2")["status"] == f["status"]

    other = next(x for x in findings if x["id"] != f["id"])
    confirmed = aclient.patch(f"/api/analyses/{a['id']}/findings/{other['id']}", json={"decision": "confirm"}).json()
    assert confirmed["review_status"] == "confirmed" and confirmed["effective_status"] == other["status"]
    reset = aclient.patch(url, json={"decision": "reset"}).json()
    assert reset["review_status"] == "pending" and reset["effective_status"] == f["status"]


def test_review_and_report_rules(aclient):
    a = prepare(aclient)
    assert aclient.post(f"/api/analyses/{a['id']}/report").status_code == 409  # no findings yet
    assert aclient.get(f"/api/analyses/{a['id']}/report").status_code == 404
    a, findings = completed(aclient)
    assert aclient.patch(f"/api/analyses/{a['id']}/findings/nope", json={"decision": "confirm"}).status_code == 404
    assert aclient.post(f"/api/analyses/{a['id']}/report").json()["version"] == 2
    files = list(aclient.settings.reports_dir.iterdir())
    assert len(files) == 4  # html + csv per version
    assert aclient.delete(f"/api/analyses/{a['id']}").status_code == 204
    assert not list(aclient.settings.reports_dir.iterdir())


def test_analyzed_without_report_can_generate_it(aclient):
    a, _ = completed(aclient)
    with app.dependency_overrides[get_session_factory]()() as s:  # e.g. analyses made before Phase 10
        row = s.get(Analysis, a["id"])
        row.status = "ANALYZED"
        s.commit()
    r = aclient.post(f"/api/analyses/{a['id']}/report")
    assert r.status_code == 201 and r.json()["reason"] == "manual"
    assert aclient.get(f"/api/analyses/{a['id']}").json()["status"] == "COMPLETED"
