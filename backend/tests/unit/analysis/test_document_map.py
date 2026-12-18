"""Document catalog as document map: import, code forms, catalog-driven classification and discovery,
relation / scope rules in single-document analysis."""

from __future__ import annotations

import json

from tests.unit.analysis.test_analysis_api import GROUNDED_QUOTE, start, upload_doc
from tests.unit.analysis.test_requirement_analysis import assessment, run, select_only
from tests.unit.kb_helpers import XLSX_MIME, make_document_catalog_xlsx, meta, upload

CATALOG = [("POL-02", "Politica di ruoli e responsabilità", "Politica", "GV.RR-02/1", "GV.RR-02/1"),
           ("HR-02", "Nomine e registro dei ruoli", "Registro", "GV.RR-02/2", "GV.RR-02/2")]
POLICY = """# Politica di ruoli e responsabilità

Documento POL-02 della società Alfa.

## Ruoli e responsabilità

È definita, approvata dagli organi di amministrazione l'organizzazione per la sicurezza informatica.
I ruoli sono riesaminati almeno ogni due anni e documentati in un registro.
"""


def load_catalog(aclient):
    r = upload(aclient, make_document_catalog_xlsx(CATALOG), filename="catalogo.xlsx", mime=XLSX_MIME,
               metadata=meta(document_id="INT-CATALOGO", document_type="document_catalog",
                             source_type="internal_mapping", authority_level="internal", entity_types=[]))
    assert r.status_code == 201, r.text
    report = aclient.post("/api/requirements/import").json()
    return report["document_catalog"]


def classification(code="POL-02"):
    return json.dumps({"catalog_code": code, "catalog_confidence": "alta", "mismatch": None,
                       "document_type": "politica", "confidence": "alta", "rationale": "Titolo esplicito.",
                       "topics": [{"domain": "b", "evidence_quote": GROUNDED_QUOTE}]})


def test_catalog_import_codes_and_requirement_links(aclient):
    report = load_catalog(aclient)
    assert report["created"] == 2 and not report["unknown_requirements"]
    docs = {d["code"]: d for d in aclient.get("/api/analyses/catalog-documents").json()}
    assert docs["POL-02"]["requirements_importante"] == ["GV.RR-02.1"]  # "GV.RR-02/1" converted
    found = aclient.get("/api/requirements", params={"q": "GV.RR-02/1"}).json()
    assert [r["requirement_id"] for r in found] == ["GV.RR-02.1"]
    detail = aclient.get(f"/api/requirements/{found[0]['id']}").json()
    assert [d["code"] for d in detail["catalog_documents"]] == ["POL-02"]


def test_catalog_classification_preselection_and_scope_rules(aclient):
    load_catalog(aclient)
    aclient.llm.answers = [classification()]
    doc = upload_doc(aclient, POLICY, filename="pol02.md").json()
    a = start(aclient, [doc["id"]]).json()
    a = aclient.get(f"/api/analyses/{a['id']}").json()
    d = a["documents"][0]
    assert d["catalog_code"] == "POL-02" and d["effective_type"] == "politica"
    assert d["classification"]["catalog"]["mentioned"] is True
    reqs = {r["requirement_id"]: r for r in aclient.get(f"/api/analyses/{a['id']}/requirements").json()}
    assert reqs["GV.RR-02.1"]["catalog_primary"] and reqs["GV.RR-02.1"]["selected"]
    assert "previsto dal catalogo documenti per POL-02" in reqs["GV.RR-02.1"]["reasons"][0]
    assert [x["code"] for x in reqs["GV.RR-02.2"]["catalog_documents"]] == ["HR-02"]
    assert a["analysis_mode"] == "DOCUMENT_ANALYSIS" and a["analysis_date"]

    select_only(aclient, a, {"GV.RR-02.1", "GV.RR-02.2"})
    aclient.llm.answers = [
        assessment("PARZIALE", relation="FUORI_AMBITO"),  # the catalog assigns it to POL-02: becomes PRIMARIO
        assessment("MANCANTE", relation="FUORI_AMBITO", suggested="Testo da aggiungere [DA DEFINIRE]."),
    ]
    _, findings = run(aclient, a)
    f1 = next(f for f in findings if f["requirement_id"] == "GV.RR-02.1")
    f2 = next(f for f in findings if f["requirement_id"] == "GV.RR-02.2")
    assert f1["relation"] == "PRIMARIO" and f1["status"] == "PARZIALE"
    assert f2["relation"] == "FUORI_AMBITO" and f2["status"] == "NON_DETERMINABILE"  # never MANCANTE here
    assert f2["corrective_actions"][0] == ("Verificare/creare/aggiornare il documento previsto dal catalogo: "
                                           "HR-02 – Nomine e registro dei ruoli.")
    assert f2["suggested_text"] is None  # do not edit the analysed document for another document's requirement
    assert f2["checks"]["cause"] and f2["confidence_label"] in ("media", "bassa")
    assert f2["checks"]["expected_documents"][0]["code"] == "HR-02"


def test_user_declared_catalog_document_prevails(aclient):
    load_catalog(aclient)
    aclient.llm.answers = [classification("NESSUNO")]
    doc = upload_doc(aclient, POLICY, filename="pol02.md").json()
    a = aclient.post("/api/analyses", json={"entity_type": "importante", "documents": [
        {"document_id": doc["id"], "catalog_code": "HR-02"}]}).json()
    a = aclient.get(f"/api/analyses/{a['id']}").json()
    d = a["documents"][0]
    assert d["declared_catalog_code"] == "HR-02" and d["catalog_code"] == "HR-02" and d["effective_type"] == "registro"
    assert "POL-02" in (d["classification"]["mismatch"] or "")  # cited code vs chosen document
    bad = aclient.post("/api/analyses", json={"entity_type": "importante", "documents": [
        {"document_id": upload_doc(aclient, POLICY, filename="x.md").json()["id"], "catalog_code": "ZZZ-99"}]})
    assert bad.status_code == 404
