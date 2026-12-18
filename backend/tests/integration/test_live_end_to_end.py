"""End-to-end analysis with the REAL services (spec §60 workflow, steps 14–27).

Runs on a COPY of the application database (the real one is never modified) with the real
Ollama models and the real Qdrant index (read only). Takes ~2–3 minutes on the Mac mini.

Run with:  pytest -m integration tests/integration/test_live_end_to_end.py
"""

from __future__ import annotations

import io
import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker

from app.core.config import get_settings
from app.core.database import create_db_engine, get_session_factory
from app.core.dependencies import get_analysis_runner
from app.main import app
from app.services.jobs import InlineJobRunner

pytestmark = pytest.mark.integration
DOCUMENT = Path(__file__).resolve().parents[1] / "evaluation" / "documents" / "procedura_incidenti.md"
REQUIREMENTS = {"RC.RP-01.1", "RS.CO-02.1"}
STATUSES = {"CONFORME", "PARZIALE", "MANCANTE", "NON_APPLICABILE", "NON_DETERMINABILE"}


@pytest.fixture
def live(tmp_path):
    real = get_settings()
    source = Path(real.database_url.removeprefix("sqlite:///"))
    if not source.is_file():
        pytest.skip("Database applicativo non presente")
    copy = tmp_path / "app.db"
    with sqlite3.connect(source) as src, sqlite3.connect(copy) as dst:
        src.backup(dst)  # consistent snapshot, WAL included
    settings = real.model_copy(update={"database_url": f"sqlite:///{copy}", "data_dir": tmp_path / "data"})
    settings.ensure_directories()
    engine = create_db_engine(settings.database_url)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides[get_session_factory] = lambda: factory
    app.dependency_overrides[get_analysis_runner] = lambda: InlineJobRunner()
    try:
        yield TestClient(app, raise_server_exceptions=False)
    finally:
        app.dependency_overrides.clear()
        engine.dispose()


def test_full_analysis_workflow(live):
    ready = live.get("/api/analyses/readiness").json()
    if not ready["ready"]:
        pytest.skip(f"Knowledge Base non pronta: {ready['issues']}")

    # 15-16: upload + parsing
    up = live.post("/api/documents/upload",
                   files={"file": (DOCUMENT.name, io.BytesIO(DOCUMENT.read_bytes()), "text/markdown")})
    assert up.status_code == 201, up.text
    # 17: pertinent requirements (preparation runs inline: parsing, classification, discovery)
    a = live.post("/api/analyses", json={"entity_type": "importante", "title": "E2E",
                                         "documents": [{"document_id": up.json()["id"]}]}).json()
    a = live.get(f"/api/analyses/{a['id']}").json()
    assert a["status"] == "PREPARED", a
    assert a["documents"][0]["classification"]["document_type"] == "procedura"
    reqs = live.get(f"/api/analyses/{a['id']}/requirements").json()
    candidates = {r["requirement_id"] for r in reqs if r["candidate"]}
    assert REQUIREMENTS <= candidates, candidates
    live.patch(f"/api/analyses/{a['id']}/requirements", json={"changes": [
        {"id": r["id"], "selected": r["requirement_id"] in REQUIREMENTS} for r in reqs]})

    # 18-20: retrieval, requirement-by-requirement analysis, Requirements Engine
    assert live.post(f"/api/analyses/{a['id']}/run").status_code == 202
    a = live.get(f"/api/analyses/{a['id']}").json()
    assert a["status"] == "COMPLETED", a
    findings = live.get(f"/api/analyses/{a['id']}/findings").json()
    assert {f["requirement_id"] for f in findings} == REQUIREMENTS
    for f in findings:
        assert f["outcome"] == "ok" and f["status"] in STATUSES and f["engine"]
        assert f["regulatory_evidence"], f"{f['requirement_id']}: nessuna fonte normativa (23)"
        if f["status"] in ("CONFORME", "PARZIALE"):
            assert f["company_evidence"], f"{f['requirement_id']}: nessuna evidenza aziendale (22)"
        if f["status"] in ("PARZIALE", "MANCANTE"):
            assert f["missing_elements"] and f["corrective_actions"]  # 24-25
    # communication to users/public is not in the procedure: never compliant
    assert next(f for f in findings if f["requirement_id"] == "RS.CO-02.1")["status"] != "CONFORME"

    # 21, 27: report and history
    report = live.get(f"/api/analyses/{a['id']}/report").json()
    assert report["content"]["executive_summary"]["requirements_analyzed"] == 2
    html = live.get(report["html_url"]).text
    assert "Matrice dei requisiti" in html and "Non costituisce una certificazione" in html
    assert any(x["id"] == a["id"] and x["status"] == "COMPLETED" for x in live.get("/api/analyses").json())
