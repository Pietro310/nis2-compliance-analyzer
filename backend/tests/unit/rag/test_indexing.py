"""Indexing through the real API/service with a fake embedder and in-memory Qdrant."""

from __future__ import annotations

import io
import json

from app.core.dependencies import get_embedding_provider
from app.main import app
from tests.fakes import FakeEmbedder
from tests.unit.kb_helpers import PDF_MIME, make_pdf, meta, upload

ALIAS = "nis2_knowledge_base"


def points(client, **match):
    store = client.store
    res, _ = store.client.scroll(ALIAS, limit=1000, with_payload=True, with_vectors=False)
    return [p for p in res if all(p.payload.get(k) == v for k, v in match.items())]


def new_version(client, text, version):
    return client.post(
        "/api/kb/documents/ACN-TEST-ALL1/versions",
        files={"file": (f"{version}.pdf", io.BytesIO(make_pdf(text)), PDF_MIME)},
        data={"metadata": json.dumps({"version": version})},
    )


def test_first_index_creates_versioned_collection_behind_alias(client):
    upload(client, make_pdf("Primo testo."))
    status = client.get("/api/kb/index").json()
    assert status["active"]["collection_name"] == f"{ALIAS}__v1"
    assert status["active"]["embedding_model"] == "fake-embed:1"
    assert status["active"]["embedding_dimension"] == 16  # measured from the model output
    assert status["stale"] is False and status["points_count"] > 0
    assert client.store.resolve_alias(ALIAS) == f"{ALIAS}__v1"


def test_payload_carries_filterable_metadata(client):
    upload(client, make_pdf("Testo payload."))
    pts = points(client, document_id="ACN-TEST-ALL1")
    assert pts
    p = next(x.payload for x in pts if x.payload["requirement_id"] == "GV.OC-04")
    assert p["authority_level"] == "authoritative" and p["authority_rank"] == 4
    assert p["entity_types"] == ["importante"] and p["active"] is True and p["usable_as_reference"] is True
    assert p["document_version"] == "2025-12-18" and p["effective_date"] == "2026-01-15"
    assert p["embedding_model"] == "fake-embed:1" and p["index_version"] == 1
    assert p["citation"].startswith("pagina 1") and p["section_path"][-1] == "1.1.1 GV.OC-04"
    assert p["text"] and p["checksum"]


def test_chunks_endpoint_shows_how_the_document_was_split(client):
    upload(client, make_pdf("Testo chunk."))
    vid = client.get("/api/kb/documents/ACN-TEST-ALL1").json()["current_version"]["id"]
    page = client.get(f"/api/kb/versions/{vid}/chunks").json()
    assert page["total"] == len(page["chunks"]) > 0
    c = next(c for c in page["chunks"] if c["requirement_id"] == "GV.OC-04")
    assert c["context_header"].startswith("[Allegato di prova")
    assert c["citation"].startswith("pagina 1")


def test_new_version_replaces_vectors_of_previous(client):
    upload(client, make_pdf("Versione uno."))
    old_vid = client.get("/api/kb/documents/ACN-TEST-ALL1").json()["current_version"]["id"]
    new_version(client, "Versione due.", "2026-06-01")
    body = client.get("/api/kb/documents/ACN-TEST-ALL1").json()
    new_vid = body["current_version"]["id"]
    assert new_vid != old_vid
    assert points(client, version_id=old_vid) == []  # never two versions of the same source in the index
    assert points(client, version_id=new_vid)
    old = next(v for v in body["versions"] if v["id"] == old_vid)
    assert old["status"] == "PARSED" and "Sostituita" in old["status_message"]
    # old chunks remain available for traceability
    assert client.get(f"/api/kb/versions/{old_vid}/chunks").json()["total"] > 0


def test_embedding_failure_keeps_previous_version_in_use(client):
    upload(client, make_pdf("Versione buona."))
    client.embedder.fail = True
    new_version(client, "Versione nuova.", "2026-07-01")
    body = client.get("/api/kb/documents/ACN-TEST-ALL1").json()
    assert body["current_version"]["version"] == "2025-12-18"
    latest = body["latest_version"]
    assert latest["status"] == "FAILED" and latest["error_code"] == "OLLAMA_UNAVAILABLE"
    assert "Indicizzazione non riuscita" in latest["status_message"]
    # retry once Ollama is back
    client.embedder.fail = False
    r = client.post("/api/kb/documents/ACN-TEST-ALL1/index")
    assert r.status_code == 202
    assert client.get("/api/kb/documents/ACN-TEST-ALL1").json()["current_version"]["version"] == "2026-07-01"


def test_reindex_uses_embedding_cache(client):
    upload(client, make_pdf("Testo cache."))
    first = len(client.embedder.embedded_texts)
    assert first > 0
    client.post("/api/kb/documents/ACN-TEST-ALL1/index")
    assert len(client.embedder.embedded_texts) == first  # nothing re-embedded
    events = client.get("/api/kb/documents/ACN-TEST-ALL1/events").json()
    last = next(e for e in events if e["event_type"] == "KB_INDEX_COMPLETED")
    assert last["details"]["embedded"] == 0 and last["details"]["cache_hits"] > 0


def test_metadata_changes_are_synced_to_vectors(client):
    upload(client, make_pdf("Testo sync."))
    client.patch("/api/kb/documents/ACN-TEST-ALL1", json={"active": False, "entity_types": ["essenziale"]})
    pts = points(client, document_id="ACN-TEST-ALL1")
    assert pts and all(p.payload["active"] is False and p.payload["entity_types"] == ["essenziale"] for p in pts)
    vid = client.get("/api/kb/documents/ACN-TEST-ALL1").json()["current_version"]["id"]
    client.patch(f"/api/kb/versions/{vid}", json={"expiration_date": "2030-01-01"})
    assert all(p.payload["expiration_date"] == "2030-01-01" for p in points(client, version_id=vid))


def test_internal_source_not_usable_as_reference_until_validated(client):
    upload(client, make_pdf("Mapping."), metadata=meta(document_id="INT-MAP", source_type="internal_mapping",
                                                      authority_level="internal"))
    assert all(p.payload["usable_as_reference"] is False for p in points(client, document_id="INT-MAP"))
    client.patch("/api/kb/documents/INT-MAP", json={"human_validated": True})
    assert all(p.payload["usable_as_reference"] is True for p in points(client, document_id="INT-MAP"))


def test_delete_removes_vectors(client):
    upload(client, make_pdf("Da eliminare."))
    assert points(client, document_id="ACN-TEST-ALL1")
    client.delete("/api/kb/documents/ACN-TEST-ALL1")
    assert points(client, document_id="ACN-TEST-ALL1") == []


def test_model_change_makes_index_stale_and_rebuild_swaps_atomically(client):
    upload(client, make_pdf("Documento uno."))
    # The configured embedding model changes (e.g. EMBEDDING_MODEL edited in .env).
    new_embedder = FakeEmbedder(model="fake-embed:2", dim=8)
    app.dependency_overrides[get_embedding_provider] = lambda: new_embedder
    status = client.get("/api/kb/index").json()
    assert status["stale"] is True and "fake-embed:1" in status["stale_reason"]

    # New sources wait instead of being mixed into the old index.
    upload(client, make_pdf("Documento due."), metadata=meta(document_id="SECONDA-FONTE"))
    second = client.get("/api/kb/documents/SECONDA-FONTE").json()
    assert second["latest_version"]["status"] == "PARSED"
    assert "In attesa di indicizzazione" in second["latest_version"]["status_message"]
    assert client.post("/api/kb/documents/SECONDA-FONTE/index").status_code == 409

    r = client.post("/api/kb/reindex")
    assert r.status_code == 202
    status = client.get("/api/kb/index").json()
    assert status["stale"] is False
    assert status["active"]["collection_name"] == f"{ALIAS}__v2"
    assert status["active"]["embedding_model"] == "fake-embed:2" and status["active"]["embedding_dimension"] == 8
    assert client.store.resolve_alias(ALIAS) == f"{ALIAS}__v2"
    assert not client.store.client.collection_exists(f"{ALIAS}__v1")  # old vectors dropped, never mixed
    pts = points(client)
    assert {p.payload["embedding_model"] for p in pts} == {"fake-embed:2"}
    assert {p.payload["document_id"] for p in pts} == {"ACN-TEST-ALL1", "SECONDA-FONTE"}
    for doc in ("ACN-TEST-ALL1", "SECONDA-FONTE"):
        assert client.get(f"/api/kb/documents/{doc}").json()["status"] == "INDEXED"
    events = [e["event_type"] for e in client.get("/api/kb/documents/SECONDA-FONTE/events").json()]
    assert "KB_VERSION_PROMOTED" in events


def test_failed_rebuild_keeps_old_index(client):
    upload(client, make_pdf("Documento stabile."))
    broken = FakeEmbedder(model="fake-embed:3", dim=8)
    broken.fail = True
    app.dependency_overrides[get_embedding_provider] = lambda: broken
    client.post("/api/kb/reindex")
    status = client.get("/api/kb/index").json()
    assert status["active"]["collection_name"] == f"{ALIAS}__v1"  # untouched
    assert status["last_failed"]["collection_name"] == f"{ALIAS}__v2"
    assert client.store.resolve_alias(ALIAS) == f"{ALIAS}__v1"
    assert not client.store.client.collection_exists(f"{ALIAS}__v2")


def test_rebuild_is_visible_as_building_before_the_job_runs(client):
    from app.core.dependencies import get_index_runner

    upload(client, make_pdf("Documento."))

    class DeferredRunner:
        def __init__(self):
            self.jobs = []

        def submit(self, name, fn, *args):
            self.jobs.append((fn, args))

    deferred = DeferredRunner()
    app.dependency_overrides[get_index_runner] = lambda: deferred
    r = client.post("/api/kb/reindex").json()
    assert r["building"]["collection_name"] == f"{ALIAS}__v2"  # visible immediately
    assert client.post("/api/kb/reindex").status_code == 409  # no concurrent rebuilds
    fn, args = deferred.jobs[0]
    fn(*args)
    status = client.get("/api/kb/index").json()
    assert status["building"] is None and status["active"]["collection_name"] == f"{ALIAS}__v2"


def test_outdated_chunker_is_not_blocking(client, monkeypatch):
    upload(client, make_pdf("Documento."))
    import app.services.rag.indexer as indexer_module

    monkeypatch.setattr(indexer_module, "CHUNKER_VERSION", "9.9.9")
    status = client.get("/api/kb/index").json()
    assert status["stale"] is False and "9.9.9" in status["outdated_reason"]
    upload(client, make_pdf("Altro."), metadata=meta(document_id="ALTRA"))
    assert client.get("/api/kb/documents/ALTRA").json()["status"] == "INDEXED"  # indexing not blocked
