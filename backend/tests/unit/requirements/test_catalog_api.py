"""Requirements Catalog: import from KB sources, variants, citations, re-import rules, AI proposals, validation."""

from __future__ import annotations

import io
import json

from app.core.dependencies import get_llm_provider, get_llm_runner
from app.main import app
from app.services.jobs import InlineJobRunner
from tests.fakes import FakeLLM
from tests.unit.kb_helpers import XLSX_MIME, make_annex_pdf, make_dataset_xlsx, meta, upload

P1 = "È definita e approvata dagli organi di amministrazione l'organizzazione per la sicurezza informatica."
P2 = "I ruoli sono riesaminati almeno ogni due anni e documentati in un registro."
P3 = "Sono designati i sostituti del punto di contatto."  # essential entities only
IMP_POINTS = [("GV.RR-02", 1, P1), ("GV.RR-02", 2, P2)]
ESS_POINTS = [*IMP_POINTS, ("GV.RR-02", 3, P3)]
IS1 = "Il soggetto ha evidenza della perdita di riservatezza di dati digitali."
IS2_IMP = "Il soggetto ha evidenza della perdita di integrità di dati digitali."
IS2_ESS = "Il soggetto ha evidenza della perdita di integrità di dati."  # wording differs


def load_sources(client, imp_points=IMP_POINTS, version="1"):
    common = {"source_type": "technical_specification", "issuer": "ACN"}
    upload(client, make_dataset_xlsx(imp_points, [("IS-1", IS1), ("IS-2", IS2_IMP)]), filename="imp.xlsx",
           mime=XLSX_MIME, metadata=meta(document_id="DS-IMP", document_type="security_measures_dataset",
                                         authority_level="official", entity_types=["importante"], version=version,
                                         **common))
    upload(client, make_dataset_xlsx(ESS_POINTS, [("IS-1", IS1), ("IS-2", IS2_ESS)]), filename="ess.xlsx",
           mime=XLSX_MIME, metadata=meta(document_id="DS-ESS", document_type="security_measures_dataset",
                                         authority_level="official", entity_types=["essenziale"], **common))
    upload(client, make_annex_pdf(imp_points), filename="all1.pdf",
           metadata=meta(document_id="ALL1", document_type="security_measures", entity_types=["importante"]))
    upload(client, make_annex_pdf(ESS_POINTS), filename="all2.pdf",
           metadata=meta(document_id="ALL2", document_type="security_measures", entity_types=["essenziale"]))


def catalog(client):
    return {(r["requirement_id"], r["variant"]): r for r in client.get("/api/requirements").json()}


def test_import_builds_point_level_catalog_with_applicability(client):
    load_sources(client)
    report = client.post("/api/requirements/import").json()
    assert report["created"] == 6  # 3 points + IS-1 + IS-2 x 2 variants
    # no incident annex among the test sources: the missing citation is reported, never invented
    assert report["warnings"] and all(w.startswith("IS-") for w in report["warnings"])
    cat = catalog(client)
    assert cat[("GV.RR-02.1", "")]["entity_types"] == ["essenziale", "importante"]
    assert cat[("GV.RR-02.3", "")]["entity_types"] == ["essenziale"]
    # different wording -> one variant per entity type, never merged
    assert cat[("IS-2", "essenziale")]["entity_types"] == ["essenziale"]
    assert cat[("IS-2", "importante")]["entity_types"] == ["importante"]
    assert cat[("IS-1", "")]["kind"] == "significant_incident"


def test_citation_points_to_the_binding_annex(client):
    load_sources(client)
    client.post("/api/requirements/import")
    row = catalog(client)[("GV.RR-02.2", "")]
    detail = client.get(f"/api/requirements/{row['id']}").json()
    assert detail["source_document_id"] == "ALL2"  # annex (authoritative), not the XLSX
    assert detail["source_page"] == 1 and detail["source_citation"].startswith("pagina 1 – §1.1.1 GV.RR-02")
    assert detail["source_chunk_id"]
    assert {s["document_id"] for s in detail["structured_sources"]} == {"DS-IMP", "DS-ESS"}
    assert detail["category_code"] == "GV.RR"
    assert detail["category_name"] == "Ruoli, responsabilità e correlati poteri"
    assert detail["function_name"] == "1 GOVERNO (GOVERN)" or detail["function_name"] == "GOVERNO (GOVERN)"
    assert detail["description"] == P2 and detail["severity"] is None  # severity never inferred


def test_reimport_is_idempotent_and_flags_changed_text(client):
    load_sources(client)
    client.post("/api/requirements/import")
    assert client.post("/api/requirements/import").json()["unchanged"] == 6
    row = catalog(client)[("GV.RR-02.1", "")]
    client.patch(f"/api/requirements/{row['id']}", json={"mandatory_elements": [
        {"name": "Approvazione organi", "description": "", "evidence_quote": "approvata dagli organi"}]})
    client.post(f"/api/requirements/{row['id']}/validate", json={})
    # the official text changes in a new version of BOTH datasets
    changed = [("GV.RR-02", 1, P1 + " Aggiornata."), IMP_POINTS[1]]
    client.post("/api/kb/documents/DS-IMP/versions",
                files={"file": ("imp2.xlsx", io.BytesIO(make_dataset_xlsx(changed, [("IS-1", IS1),
                                                                                    ("IS-2", IS2_IMP)])), XLSX_MIME)},
                data={"metadata": json.dumps({"version": "2"})})
    stats = client.get("/api/requirements/stats").json()
    assert "DS-IMP" in stats["sources_changed_since_import"]
    report = client.post("/api/requirements/import").json()
    # importante text differs from essenziale now -> the common item splits into two variants
    cat = catalog(client)
    assert ("GV.RR-02.1", "importante") in cat and ("GV.RR-02.1", "essenziale") in cat
    assert report["created"] == 2 and report["deactivated"] == 1  # old common row deactivated, history kept
    inactive = client.get("/api/requirements", params={"active": False}).json()
    assert [r["requirement_id"] for r in inactive] == ["GV.RR-02.1"] and inactive[0]["elements_status"] == "validated"


def test_text_change_on_same_item_needs_revalidation(client):
    load_sources(client)
    client.post("/api/requirements/import")
    row = catalog(client)[("GV.RR-02.3", "")]
    client.patch(f"/api/requirements/{row['id']}", json={"mandatory_elements": [{"name": "Sostituti designati"}]})
    client.post(f"/api/requirements/{row['id']}/validate", json={})
    new_ess = [*IMP_POINTS, ("GV.RR-02", 3, P3 + " Nuovo testo.")]
    client.post("/api/kb/documents/DS-ESS/versions",
                files={"file": ("ess2.xlsx", io.BytesIO(make_dataset_xlsx(new_ess, [("IS-1", IS1),
                                                                                   ("IS-2", IS2_ESS)])), XLSX_MIME)},
                data={"metadata": json.dumps({"version": "2"})})
    report = client.post("/api/requirements/import").json()
    assert report["needs_revalidation"] == 1
    detail = client.get(f"/api/requirements/{row['id']}").json()
    assert detail["elements_status"] == "needs_revalidation"
    assert detail["mandatory_elements"][0]["name"] == "Sostituti designati"  # human work kept


# -------------------------------------------------------------------------- AI proposals
def proposal(*items, evidence=()):
    return json.dumps({"mandatory_elements": [dict(zip(("name", "description", "evidence_quote"), i, strict=True))
                                              for i in items],
                       "expected_evidence": [dict(zip(("name", "description", "evidence_quote"), i, strict=True))
                                             for i in evidence]})


def with_llm(client, *answers):
    llm = FakeLLM(list(answers))
    app.dependency_overrides[get_llm_provider] = lambda: llm
    app.dependency_overrides[get_llm_runner] = lambda: InlineJobRunner()
    return llm


def test_ai_proposal_is_grounded_and_marked_as_draft(client):
    load_sources(client)
    client.post("/api/requirements/import")
    row = catalog(client)[("GV.RR-02.2", "")]
    with_llm(client, proposal(
        ("Riesame biennale", "Frequenza minima del riesame", "almeno ogni due anni"),
        ("Responsabile nominato", "Chi esegue il riesame", "il CISO esegue il riesame"),  # not in the text
        evidence=[("Registro dei riesami", "Evidenza", "documentati in un registro")]))
    job = client.post("/api/requirements/propose", json={"requirement_ids": [row["id"]]}).json()
    assert client.get(f"/api/jobs/{job['id']}").json()["status"] == "COMPLETED"
    d = client.get(f"/api/requirements/{row['id']}").json()
    assert d["elements_status"] == "draft"
    assert [e["name"] for e in d["mandatory_elements"]] == ["Riesame biennale"]
    assert all(e["origin"] == "ai" and e["grounded"] for e in d["mandatory_elements"] + d["expected_evidence"])
    rejected = d["elements_proposal"]["rejected"]
    assert rejected[0]["name"] == "Responsabile nominato" and "citazione" in rejected[0]["reason"]
    assert d["elements_proposal"]["prompt"]["prompt_id"] == "requirement_extraction"
    assert d["elements_proposal"]["llm"]["model"] == "fake-llm:1"


def test_human_edits_and_validation(client):
    load_sources(client)
    client.post("/api/requirements/import")
    row = catalog(client)[("GV.RR-02.2", "")]
    with_llm(client, proposal(("Riesame biennale", "Frequenza", "almeno ogni due anni")))
    client.post("/api/requirements/propose", json={"requirement_ids": [row["id"]]})
    ai = client.get(f"/api/requirements/{row['id']}").json()["mandatory_elements"][0]
    d = client.patch(f"/api/requirements/{row['id']}", json={"severity": "high", "mandatory_elements": [
        {"id": ai["id"], "name": ai["name"], "description": ai["description"], "evidence_quote": ai["evidence_quote"]},
        {"name": "Documentazione del riesame", "description": "Registro aggiornato"},
    ]}).json()
    assert [e["origin"] for e in d["mandatory_elements"]] == ["ai", "human"]  # untouched item keeps origin
    assert d["mandatory_elements"][1]["grounded"] is False and d["severity"] == "high"
    v = client.post(f"/api/requirements/{row['id']}/validate", json={"note": "Verificato"}).json()
    assert v["elements_status"] == "validated" and v["validated_by"] == "local-user" and v["validated_at"]
    # editing after validation invalidates it
    d = client.patch(f"/api/requirements/{row['id']}", json={"mandatory_elements": [{"name": "Solo questo"}]}).json()
    assert d["elements_status"] == "draft" and "validare di nuovo" in d["status_note"]


def test_validation_requires_elements_and_protects_validated_work(client):
    load_sources(client)
    client.post("/api/requirements/import")
    row = catalog(client)[("GV.RR-02.1", "")]
    assert client.post(f"/api/requirements/{row['id']}/validate", json={}).status_code == 422
    client.patch(f"/api/requirements/{row['id']}", json={"mandatory_elements": [{"name": "Organizzazione"}]})
    client.post(f"/api/requirements/{row['id']}/validate", json={})
    llm = with_llm(client, "invalido", "ancora invalido",
                   proposal(("Organi", "Approvazione", "approvata dagli organi")))
    r = client.post("/api/requirements/propose", json={"requirement_ids": [row["id"]]})
    assert r.status_code == 409 and not llm.calls  # never overwritten silently
    # forced, but the model fails twice: the validated set must survive untouched
    r = client.post("/api/requirements/propose", json={"requirement_ids": [row["id"]], "force": True})
    assert client.get(f"/api/jobs/{r.json()['id']}").json()["status"] == "FAILED"
    assert client.get(f"/api/requirements/{row['id']}").json()["elements_status"] == "validated"
    # forced and successful: replaced by a new draft that must be validated again
    r = client.post("/api/requirements/propose", json={"requirement_ids": [row["id"]], "force": True})
    assert r.status_code == 202
    assert client.get(f"/api/requirements/{row['id']}").json()["elements_status"] == "draft"


def test_bulk_proposal_skips_validated_and_reports_failures(client):
    load_sources(client)
    client.post("/api/requirements/import")
    cat = catalog(client)
    validated = cat[("GV.RR-02.1", "")]
    client.patch(f"/api/requirements/{validated['id']}", json={"mandatory_elements": [{"name": "Organizzazione"}]})
    client.post(f"/api/requirements/{validated['id']}/validate", json={})
    ok = proposal(("Elemento", "desc", "Il soggetto ha evidenza"))
    # 5 remaining items; the 2nd answer is invalid twice -> that item fails, the batch continues
    with_llm(client, ok, "rotto", "ancora rotto", ok, ok, ok)
    job = client.post("/api/requirements/propose", json={"only_missing": True}).json()
    done = client.get(f"/api/jobs/{job['id']}").json()
    assert done["total"] == 5 and done["done"] == 5 and done["failed"] == 1 and done["status"] == "COMPLETED"
    assert done["result"]["errors"]
    assert client.get(f"/api/requirements/{validated['id']}").json()["elements_status"] == "validated"
    stats = client.get("/api/requirements/stats").json()
    assert stats["by_elements_status"].get("validated") == 1


def test_job_cancellation(client):
    load_sources(client)
    client.post("/api/requirements/import")

    class DeferredRunner:
        jobs = []

        def submit(self, name, fn, *args):
            self.jobs.append((fn, args))

    runner = DeferredRunner()
    app.dependency_overrides[get_llm_runner] = lambda: runner
    app.dependency_overrides[get_llm_provider] = lambda: FakeLLM()
    job = client.post("/api/requirements/propose", json={"only_missing": True}).json()
    assert job["status"] == "QUEUED"
    assert client.post("/api/requirements/propose", json={"only_missing": True}).status_code == 409  # one at a time
    assert client.post(f"/api/jobs/{job['id']}/cancel").json()["cancel_requested"] is True
    fn, args = runner.jobs[0]
    fn(*args)
    final = client.get(f"/api/jobs/{job['id']}").json()
    assert final["status"] == "CANCELLED" and final["done"] == 0
