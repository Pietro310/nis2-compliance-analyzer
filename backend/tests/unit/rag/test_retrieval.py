"""Hybrid retrieval through the API (fake embedder, in-memory Qdrant, real FTS5 keyword index)."""

from __future__ import annotations

from datetime import date, timedelta

import pytest

from app.core.config import get_settings
from app.main import app
from app.models.enums import AuthorityLevel, EntityType
from app.services.rag.keyword_index import build_fts_query, light_stem
from app.services.rag.retrieval import RetrievalFilters, payload_matches, qdrant_filter
from tests.unit.kb_helpers import make_pdf, meta, upload


def search(client, query, **filters):
    r = client.post("/api/rag/search", json={"query": query, "filters": filters})
    assert r.status_code == 200, r.text
    return r.json()


def setup_two_sources(client):
    upload(client, make_pdf("Gli obiettivi sono compresi."))  # ACN-TEST-ALL1: importante, authoritative
    upload(client, make_pdf("Gli obiettivi dei servizi critici."), filename="b.pdf",
           metadata=meta(document_id="ACN-TEST-ALL2", entity_types=["essenziale"]))


# ------------------------------------------------------------------ unit
def test_light_stem_and_query_building():
    assert light_stem("politiche") == "politic*" and light_stem("revisioni") == "revision*"
    assert light_stem("log") == "log"
    q, ids, terms = build_fts_query("Chi approva la misura GV.RR-02 e l'art. 21?")
    assert ids == ["GV.RR-02", "art. 21"]
    assert q.startswith("{ids req}:gvrr02 OR {ids req}:art21")
    assert "approv*" in terms and "chi" not in terms


@pytest.mark.parametrize("payload,filters,expected", [
    ({"active": True, "usable_as_reference": True, "entity_types": ["importante"]}, {}, True),
    ({"active": False, "usable_as_reference": True}, {}, False),
    ({"active": False, "usable_as_reference": True}, {"include_inactive": True}, True),
    ({"active": True, "usable_as_reference": False}, {}, False),
    ({"active": True, "usable_as_reference": True, "entity_types": ["essenziale"]},
     {"entity_type": EntityType.IMPORTANTE}, False),
    ({"active": True, "usable_as_reference": True, "sectors": []}, {"sectors": ["energia"]}, True),
    ({"active": True, "usable_as_reference": True, "sectors": ["sanità"]}, {"sectors": ["energia"]}, False),
    ({"active": True, "usable_as_reference": True, "authority_level": "official"},
     {"authority_levels": [AuthorityLevel.AUTHORITATIVE]}, False),
    ({"active": True, "usable_as_reference": True, "expiration_date": "2000-01-01"}, {}, False),
    ({"active": True, "usable_as_reference": True, "effective_date": "2999-01-01"}, {}, False),
])
def test_payload_filter_rules(payload, filters, expected):
    assert payload_matches(payload, RetrievalFilters(**filters)) is expected


def test_qdrant_filter_mirrors_python_rules():
    f = qdrant_filter(RetrievalFilters(entity_type=EntityType.ESSENZIALE, requirement_families=["GV.OC"]))
    keys = {c.key for c in f.must if hasattr(c, "key")}
    assert {"active", "usable_as_reference", "entity_types", "requirement_family"} <= keys


# ------------------------------------------------------------------ API
def test_hybrid_search_returns_cited_numbered_sources(client):
    upload(client, make_pdf("Gli obiettivi e i servizi critici sono compresi."))
    res = search(client, "obiettivi e servizi critici")
    assert res["results"]
    first = res["results"][0]
    assert first["source_ref"] == "S1"
    assert first["citation"].startswith("pagina 1")
    assert res["context"].startswith("[S1] Allegato di prova")
    assert "Riferimento: pagina 1" in res["context"]
    assert res["trace_id"] is not None
    debug = res["debug"]
    assert set(debug["channels"]) >= {"semantic", "keyword"}
    assert debug["fts_query"] and debug["timings_ms"]["total_ms"] > 0


def test_identifier_query_uses_requirement_channel(client):
    upload(client, make_pdf("Testo della misura."))
    res = search(client, "GV.OC-04")
    assert res["detected_identifiers"] == ["GV.OC-04"]
    assert res["results"][0]["requirement_id"] == "GV.OC-04"
    assert "requirement" in res["results"][0]["matched_by"]


def test_entity_filter_applies_to_every_channel(client):
    setup_two_sources(client)
    res = search(client, "GV.OC-04 obiettivi", entity_type="essenziale")
    assert res["results"] and {r["document_id"] for r in res["results"]} == {"ACN-TEST-ALL2"}
    for channel in res["debug"]["channels"].values():
        assert all(h["document_id"] == "ACN-TEST-ALL2" for h in channel)


def test_same_requirement_across_sources_is_deduplicated(client):
    upload(client, make_pdf("Stesso requisito."))
    upload(client, make_pdf("Stesso requisito, copia."), filename="xlsx-like.pdf",
           metadata=meta(document_id="ACN-TEST-XLSX", authority_level="official",
                         source_type="technical_specification"))
    res = search(client, "GV.OC-04")
    docs = [r["document_id"] for r in res["results"] if r["requirement_id"] == "GV.OC-04"]
    assert docs == ["ACN-TEST-ALL1"]  # the authoritative source wins
    removed = res["debug"]["removed"]
    assert any(r["document_id"] == "ACN-TEST-XLSX" and "ACN-TEST-ALL1" in r["reason"] for r in removed)


def test_disabled_unvalidated_and_expired_sources_are_excluded(client):
    upload(client, make_pdf("Fonte da disattivare."))
    client.patch("/api/kb/documents/ACN-TEST-ALL1", json={"active": False})
    assert search(client, "GV.OC-04")["results"] == []
    assert search(client, "GV.OC-04", include_inactive=True)["results"]

    upload(client, make_pdf("Mapping interno."), filename="m.pdf",
           metadata=meta(document_id="INT-MAP", authority_level="internal", source_type="internal_mapping"))
    assert search(client, "GV.OC-04")["results"] == []  # not validated
    client.patch("/api/kb/documents/INT-MAP", json={"human_validated": True})
    assert [r["document_id"] for r in search(client, "GV.OC-04")["results"]] == ["INT-MAP"]

    vid = client.get("/api/kb/documents/INT-MAP").json()["current_version"]["id"]
    client.patch(f"/api/kb/versions/{vid}", json={"expiration_date": (date.today() - timedelta(days=1)).isoformat(),
                                                   "effective_date": "2020-01-01"})
    assert search(client, "GV.OC-04")["results"] == []  # expired


def test_keyword_index_follows_versions_and_deletions(client):
    upload(client, make_pdf("parolaunivocaalfa presente."))
    assert search(client, "parolaunivocaalfa")["debug"]["channels"]["keyword"]
    client.post("/api/kb/documents/ACN-TEST-ALL1/versions",
                files={"file": ("v2.pdf", make_pdf("parolaunivocabeta presente."), "application/pdf")},
                data={"metadata": '{"version": "2"}'})
    assert search(client, "parolaunivocaalfa")["debug"]["channels"].get("keyword", []) == []  # old version gone
    assert search(client, "parolaunivocabeta")["debug"]["channels"]["keyword"]
    client.delete("/api/kb/documents/ACN-TEST-ALL1")
    assert client.post("/api/rag/search", json={"query": "parolaunivocabeta"}).status_code == 409  # KB empty


def test_context_respects_token_budget(client, monkeypatch):
    setup_two_sources(client)  # different applicability: two results survive dedup
    assert len(search(client, "GV.OC-04 obiettivi")["results"]) == 2
    settings = app.dependency_overrides[get_settings]()
    monkeypatch.setattr(settings, "rag_context_max_tokens", 1)
    res = search(client, "GV.OC-04 obiettivi")
    assert len(res["results"]) == 1  # the first source is always kept, the others exceed the budget
    assert res["debug"]["dropped_by_budget"]


def test_traces_are_persisted_and_listed(client):
    upload(client, make_pdf("Traccia."))
    res = search(client, "GV.OC-04")
    listed = client.get("/api/rag/traces").json()
    assert listed[0]["id"] == res["trace_id"] and listed[0]["query"] == "GV.OC-04"
    detail = client.get(f"/api/rag/traces/{res['trace_id']}").json()
    assert detail["result_chunk_ids"] == [r["chunk_id"] for r in res["results"]]
    assert detail["trace"]["context"] == res["context"]


def test_debug_api_disabled_by_default(client, monkeypatch):
    settings = app.dependency_overrides[get_settings]()
    monkeypatch.setattr(settings, "debug_rag", False)
    assert client.post("/api/rag/search", json={"query": "x"}).status_code == 404
    assert client.get("/api/system/features").json() == {"debug_rag": False}
