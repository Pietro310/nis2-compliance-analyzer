"""Company document upload and analysis preparation (Phase 7): parsing, structure, classification
with grounded topics, candidate requirement discovery, human selection, cancellation, deletion."""

from __future__ import annotations

import io
import json
from datetime import timedelta

import pytest

from app.core.database import get_session_factory
from app.core.dependencies import get_analysis_runner, get_embedding_provider, get_llm_provider
from app.main import app
from app.models.analysis import CompanyDocument
from app.models.audit import AuditEvent
from app.models.knowledge import utcnow
from app.services.jobs import InlineJobRunner, JobRunner
from tests.fakes import BagOfWordsEmbedder, FakeLLM
from tests.unit.kb_helpers import make_scanned_pdf
from tests.unit.requirements.test_catalog_api import P1, P2, load_sources

POLICY_MD = f"""# Politica di sicurezza delle informazioni

## Ruoli e responsabilità

{P1} La presente politica è approvata dal consiglio di amministrazione.

{P2} Il registro è conservato dal responsabile della sicurezza.

## Gestione delle password

Le password degli utenti hanno una lunghezza minima di dodici caratteri e scadono ogni novanta giorni.
"""
GROUNDED_QUOTE = "I ruoli sono riesaminati almeno ogni due anni"


def classification(*topics: tuple[str, str], doc_type: str = "politica") -> str:
    return json.dumps({"catalog_code": "NESSUNO", "catalog_confidence": "bassa", "mismatch": None,
                       "document_type": doc_type, "confidence": "alta",
                       "rationale": "Il titolo dichiara una politica di sicurezza.",
                       "topics": [{"domain": d, "evidence_quote": q} for d, q in topics]})


class ManualRunner(JobRunner):
    """Queues jobs without running them (to observe QUEUED / cancellation)."""

    def __init__(self) -> None:
        self.jobs: list[tuple] = []

    def submit(self, name, fn, *args):  # type: ignore[no-untyped-def]
        self.jobs.append((fn, args))

    def run_all(self) -> None:
        for fn, args in self.jobs:
            fn(*args)
        self.jobs.clear()


@pytest.fixture
def aclient(client):
    """KB sources indexed + catalog imported; analysis jobs run inline with a scripted LLM."""
    bow = BagOfWordsEmbedder()
    app.dependency_overrides[get_embedding_provider] = lambda: bow
    load_sources(client)
    assert client.post("/api/requirements/import").status_code == 200
    llm = FakeLLM()
    app.dependency_overrides[get_llm_provider] = lambda: llm
    app.dependency_overrides[get_analysis_runner] = lambda: InlineJobRunner()
    client.llm = llm  # type: ignore[attr-defined]
    client.settings.analysis_candidate_min_score = 0.5
    client.settings.analysis_candidate_domain_min_score = 0.3
    return client


def upload_doc(client, content: bytes | str = POLICY_MD, filename: str = "politica.md", mime: str = "text/markdown"):
    data = content.encode() if isinstance(content, str) else content
    return client.post("/api/documents/upload", files={"file": (filename, io.BytesIO(data), mime)})


def start(client, doc_ids: list[str], entity_type: str = "importante", **extra):
    body = {"entity_type": entity_type, "company_name": "ACME S.p.A.",
            "documents": [{"document_id": d} for d in doc_ids], **extra}
    return client.post("/api/analyses", json=body)


def events(client, event_type: str) -> list[AuditEvent]:
    with app.dependency_overrides[get_session_factory]()() as s:
        return list(s.query(AuditEvent).filter(AuditEvent.event_type == event_type))


# ------------------------------------------------------------------------------ upload
def test_upload_validates_content_and_stores_under_uuid(client):
    r = upload_doc(client, filename="../../etc/politica accessi.md")
    assert r.status_code == 201, r.text
    doc = r.json()
    assert doc["filename"] == "politica accessi.md" and doc["status"] == "UPLOADED"
    assert doc["file_available"] and doc["analysis_id"] is None
    stored = list(client.settings.uploads_dir.iterdir())
    assert [p.name for p in stored] == [f"{doc['id']}.md"]  # internal name, never the client's
    assert client.get(f"/api/documents/{doc['id']}").json()["checksum_sha256"] == doc["checksum_sha256"]

    fake_pdf = upload_doc(client, b"MZ\x90\x00binary", filename="politica.pdf", mime="application/pdf")
    assert fake_pdf.status_code == 415 and fake_pdf.json()["error"]["code"] == "UNSUPPORTED_FILE"
    wrong_mime = upload_doc(client, POLICY_MD, filename="p.md", mime="application/pdf")
    assert wrong_mime.status_code == 415
    too_big = upload_doc(client, "x" * (1024 * 1024 + 10), filename="big.txt", mime="text/plain")
    assert too_big.status_code == 413
    assert len(events(client, "DOC_UPLOAD_REJECTED")) == 2  # size is rejected while streaming
    assert len(list(client.settings.uploads_dir.iterdir())) == 1
    assert not list(client.settings.temp_dir.iterdir())  # temp files always removed

    assert client.delete(f"/api/documents/{doc['id']}").status_code == 204
    assert client.get(f"/api/documents/{doc['id']}").status_code == 404
    assert not list(client.settings.uploads_dir.iterdir())


def test_analysis_requires_a_ready_knowledge_base(client):
    ready = client.get("/api/analyses/readiness").json()
    assert ready["ready"] is False and ready["kb_usable_sources"] == 0 and len(ready["issues"]) == 2
    doc = upload_doc(client).json()
    r = start(client, [doc["id"]])
    assert r.status_code == 409 and r.json()["error"]["code"] == "KB_NOT_READY"


# ---------------------------------------------------------------------------- pipeline
def test_pipeline_prepares_analysis_with_grounded_topics_and_candidates(aclient):
    assert aclient.get("/api/analyses/readiness").json()["ready"] is True
    aclient.llm.answers = [classification(
        ("b", "Il documento definisce chiaramente tutti i ruoli aziendali"),  # invented quote -> rejected
        ("b", GROUNDED_QUOTE),
        ("i", "Le password degli utenti hanno una lunghezza minima di dodici caratteri"),  # not in the catalog
    )]
    doc = upload_doc(aclient).json()
    r = start(aclient, [doc["id"]])
    assert r.status_code == 202, r.text
    a = aclient.get(f"/api/analyses/{r.json()['id']}").json()
    assert a["status"] == "PREPARED", a
    assert a["title"] == "ACME S.p.A." and a["llm_model"] == "fake-llm:1" and a["embedding_model"] == "fake-bow:1"
    assert a["kb_fingerprint"] and a["prompts"][0]["prompt_id"] == "document_classification"
    assert set(a["step_durations_ms"]) == {"parsing", "chunking", "classification", "candidates"}

    d = a["documents"][0]
    assert d["document"]["status"] == "PARSED" and d["document"]["chunk_count"] >= 1
    outline = [s["title"] for s in d["document"]["structure"]["outline"]]
    assert outline == ["Politica di sicurezza delle informazioni", "Ruoli e responsabilità", "Gestione delle password"]
    c = d["classification"]
    assert d["classification_status"] == "done" and d["effective_type"] == "politica"
    assert [t["letter"] for t in c["topics"]] == ["b"]
    assert c["topics"][0]["domain"] == "b) Ruoli e responsabilità"
    assert "Ruoli e responsabilità" in c["topics"][0]["location"]["citation"]
    assert {x["reason"] for x in c["rejected_topics"]} == {"citazione non presente nel documento",
                                                         "dominio non presente nel catalogo"}
    # the classifier saw an excerpt, never an unbounded document
    user_msg = aclient.llm.calls[0][1].content
    assert "INDICE" in user_msg and "b) Ruoli e responsabilità" in user_msg

    reqs = {r["requirement_id"]: r for r in aclient.get(f"/api/analyses/{a['id']}/requirements").json()}
    # applicability: GV.RR-02.3 applies to essential entities only; IS-2 has the 'importante' variant only
    assert "GV.RR-02.3" not in reqs and reqs["IS-2"]["variant"] == "importante"
    assert reqs["GV.RR-02.1"]["candidate"] and reqs["GV.RR-02.2"]["candidate"]
    assert reqs["GV.RR-02.2"]["selected"] and reqs["GV.RR-02.2"]["selection_origin"] == "auto"
    assert reqs["GV.RR-02.2"]["domain_match"] and any("tema" in x for x in reqs["GV.RR-02.2"]["reasons"])
    best = reqs["GV.RR-02.2"]["matches"][0]
    assert best["filename"] == "politica.md" and "Ruoli e responsabilità" in best["citation"]
    assert not reqs["IS-1"]["candidate"] and not reqs["IS-1"]["selected"]
    assert a["summary"]["candidates"] == sum(r["candidate"] for r in reqs.values())
    assert [e.details["candidates"] for e in events(aclient, "ANALYSIS_CANDIDATES_DISCOVERED")] == \
        [a["summary"]["candidates"]]
    only = aclient.get(f"/api/analyses/{a['id']}/requirements?only_candidates=true").json()
    assert {r["requirement_id"] for r in only} == {k for k, v in reqs.items() if v["candidate"]}


def test_human_selection_is_recorded(aclient):
    aclient.llm.answers = [classification(("b", GROUNDED_QUOTE))]
    a = start(aclient, [upload_doc(aclient).json()["id"]]).json()
    reqs = {r["requirement_id"]: r for r in aclient.get(f"/api/analyses/{a['id']}/requirements").json()}
    changes = [{"id": reqs["IS-1"]["id"], "selected": True}, {"id": reqs["GV.RR-02.1"]["id"], "selected": False}]
    out = {r["requirement_id"]: r for r in
           aclient.patch(f"/api/analyses/{a['id']}/requirements", json={"changes": changes}).json()}
    assert out["IS-1"]["selected"] and out["IS-1"]["selection_origin"] == "human"
    assert not out["GV.RR-02.1"]["selected"] and out["GV.RR-02.1"]["selection_origin"] == "human"
    assert out["GV.RR-02.2"]["selection_origin"] == "auto"
    detail = aclient.get(f"/api/analyses/{a['id']}").json()
    assert detail["summary"]["selected"] == sum(r["selected"] for r in out.values())
    assert events(aclient, "ANALYSIS_SELECTION_UPDATED")[0].details["changes"][0]["requirement_id"] == "IS-1"
    bad = aclient.patch(f"/api/analyses/{a['id']}/requirements", json={"changes": [{"id": 999999, "selected": True}]})
    assert bad.status_code == 404


def test_classification_failure_does_not_block_discovery(aclient):
    aclient.llm.answers = ["non json", "{\"ancora\": \"sbagliato\"}"]  # one repair attempt, then failure
    a = start(aclient, [upload_doc(aclient).json()["id"]],
              ).json()
    a = aclient.get(f"/api/analyses/{a['id']}").json()
    assert a["status"] == "PREPARED"
    assert a["documents"][0]["classification_status"] == "failed"
    assert any("classificazione non riuscita" in w for w in a["summary"]["warnings"])
    assert a["summary"]["topics"] == [] and a["summary"]["applicable_requirements"] > 0
    assert len(events(aclient, "DOC_CLASSIFICATION_FAILED")) == 1


def test_declared_type_prevails_and_disagreement_is_reported(aclient):
    aclient.llm.answers = [classification(("b", GROUNDED_QUOTE), doc_type="politica")]
    doc = upload_doc(aclient).json()
    a = aclient.post("/api/analyses", json={"entity_type": "importante", "title": "Verifica procedura",
                                            "documents": [{"document_id": doc["id"],
                                                           "declared_type": "procedura"}]}).json()
    a = aclient.get(f"/api/analyses/{a['id']}").json()
    d = a["documents"][0]
    assert d["declared_type"] == "procedura" and d["effective_type"] == "procedura"
    assert d["classification"]["type_agrees_with_declared"] is False
    assert any("Prevale quella dichiarata" in w for w in a["summary"]["warnings"])
    assert "Tipologia dichiarata dall'utente: procedura" in aclient.llm.calls[0][1].content


def test_unusable_documents_fail_the_analysis_with_a_clear_message(aclient):
    doc = upload_doc(aclient, make_scanned_pdf(), filename="scansione.pdf", mime="application/pdf").json()
    a = start(aclient, [doc["id"]]).json()
    a = aclient.get(f"/api/analyses/{a['id']}").json()
    assert a["status"] == "FAILED" and "OCR" in a["error_message"]
    assert a["documents"][0]["document"]["status"] == "OCR_REQUIRED"
    assert aclient.llm.calls == []  # nothing sent to the model
    # retry is allowed (the file is still there) and fails again for the same reason
    assert aclient.post(f"/api/analyses/{a['id']}/retry").status_code == 202
    assert aclient.get(f"/api/analyses/{a['id']}").json()["status"] == "FAILED"


def test_document_can_belong_to_one_analysis_only(aclient):
    aclient.llm.answers = [classification(("b", GROUNDED_QUOTE))]
    doc = upload_doc(aclient).json()
    assert start(aclient, [doc["id"]]).status_code == 202
    again = start(aclient, [doc["id"]])
    assert again.status_code == 409 and "già associato" in again.json()["error"]["message"]
    assert aclient.delete(f"/api/documents/{doc['id']}").status_code == 409
    dup = aclient.post("/api/analyses", json={"entity_type": "importante", "documents": [
        {"document_id": doc["id"]}, {"document_id": doc["id"]}]})
    assert dup.status_code == 422


# ------------------------------------------------------------------ lifecycle / retention
def test_cancel_queued_analysis_and_retry(aclient):
    runner = ManualRunner()
    app.dependency_overrides[get_analysis_runner] = lambda: runner
    a = start(aclient, [upload_doc(aclient).json()["id"]]).json()
    assert a["status"] == "QUEUED"
    assert aclient.post(f"/api/analyses/{a['id']}/cancel").json()["status"] == "CANCELLED"
    runner.run_all()  # the queued job finds the analysis cancelled and does nothing
    assert aclient.get(f"/api/analyses/{a['id']}").json()["status"] == "CANCELLED"
    assert aclient.post(f"/api/analyses/{a['id']}/cancel").status_code == 409
    aclient.llm.answers = [classification(("b", GROUNDED_QUOTE))]
    assert aclient.post(f"/api/analyses/{a['id']}/retry").json()["status"] == "QUEUED"
    runner.run_all()
    assert aclient.get(f"/api/analyses/{a['id']}").json()["status"] == "PREPARED"
    assert aclient.post(f"/api/analyses/{a['id']}/retry").status_code == 409


def test_delete_removes_every_file_and_row_but_keeps_the_audit_trail(aclient):
    aclient.llm.answers = [classification(("b", GROUNDED_QUOTE))]
    doc = upload_doc(aclient).json()
    a = start(aclient, [doc["id"]]).json()
    assert list(aclient.settings.uploads_dir.iterdir())
    assert list(aclient.settings.processed_dir.glob("doc-*.json"))
    assert aclient.delete(f"/api/analyses/{a['id']}").status_code == 204
    assert aclient.get(f"/api/analyses/{a['id']}").status_code == 404
    assert aclient.get(f"/api/documents/{doc['id']}").status_code == 404
    assert not list(aclient.settings.uploads_dir.iterdir())
    assert not list(aclient.settings.processed_dir.glob("doc-*.json"))
    with app.dependency_overrides[get_session_factory]()() as s:
        assert s.query(CompanyDocument).count() == 0
        for table in ("document_chunks", "analysis_documents", "analysis_requirements"):
            assert s.connection().exec_driver_sql(f"SELECT COUNT(*) FROM {table}").scalar() == 0
    assert events(aclient, "ANALYSIS_DELETED")[0].details["documents"] == ["politica.md"]


def test_uploads_are_removed_after_processing_when_retention_is_off(aclient):
    aclient.settings.retain_uploaded_documents = False
    aclient.llm.answers = [classification(("b", GROUNDED_QUOTE))]
    a = start(aclient, [upload_doc(aclient).json()["id"]]).json()
    a = aclient.get(f"/api/analyses/{a['id']}").json()
    assert a["status"] == "PREPARED"
    assert not a["documents"][0]["document"]["file_available"]
    assert not list(aclient.settings.uploads_dir.iterdir())
    assert list(aclient.settings.processed_dir.glob("doc-*.json"))  # extracted content kept for evidence


def test_startup_fails_interrupted_analyses_and_removes_expired_uploads(aclient):
    from app.core.dependencies import build_analysis_service

    runner = ManualRunner()
    app.dependency_overrides[get_analysis_runner] = lambda: runner
    a = start(aclient, [upload_doc(aclient).json()["id"]]).json()
    orphan = upload_doc(aclient, "Documento mai usato in un'analisi.", filename="orfano.txt",
                        mime="text/plain").json()
    factory = app.dependency_overrides[get_session_factory]()
    with factory() as s:
        s.get(CompanyDocument, orphan["id"]).created_at = utcnow() - timedelta(hours=48)
        s.commit()
        service = build_analysis_service(s)
        service.settings = aclient.settings
        service.storage.uploads_dir = aclient.settings.uploads_dir
        service.storage.processed_dir = aclient.settings.processed_dir
        assert service.fail_interrupted() == 1
        assert service.cleanup_orphans() == 1
    detail = aclient.get(f"/api/analyses/{a['id']}").json()
    assert detail["status"] == "FAILED" and "riavvio" in detail["error_message"]
    assert aclient.get(f"/api/documents/{orphan['id']}").status_code == 404
    assert len(list(aclient.settings.uploads_dir.iterdir())) == 1  # the analysed document stays
