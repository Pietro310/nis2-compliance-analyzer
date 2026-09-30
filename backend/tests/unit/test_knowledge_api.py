"""Knowledge Base API: lifecycle, versioning, deduplication, upload security, audit.

Runs the real service, pipeline and parsers against a temporary SQLite
database and data directory; jobs run inline so results are deterministic.
"""

from __future__ import annotations

import io
import json
from datetime import date, timedelta
from pathlib import Path

import docx
import pymupdf
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker

from app.core.config import Settings, get_settings
from app.core.database import Base, create_db_engine, get_session_factory
from app.core.dependencies import get_job_runner
from app.main import app
from app.services.jobs import InlineJobRunner
from app.services.knowledge.storage import sanitize_filename

PDF_MIME = "application/pdf"
DOCX_MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


def make_pdf(text: str) -> bytes:
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((56, 100), "1. GOVERNO", fontname="hebo", fontsize=12)
    page.insert_text((56, 130), f"1.1.1. GV.OC-04: {text}", fontsize=11)
    page.insert_text((90, 155), "1. E' mantenuto un elenco aggiornato dei sistemi.", fontsize=11)
    return doc.tobytes()


def make_scanned_pdf() -> bytes:
    doc = pymupdf.open()
    pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 50, 50), False)
    pix.clear_with(180)
    doc.new_page().insert_image(pymupdf.Rect(50, 50, 500, 700), pixmap=pix)
    return doc.tobytes()


def meta(**overrides) -> str:
    base = {
        "document_id": "ACN-TEST-ALL1",
        "title": "Allegato di prova – misure di sicurezza",
        "version": "2025-12-18",
        "issuer": "ACN",
        "source_type": "technical_specification",
        "document_type": "regulatory_measures",
        "authority_level": "authoritative",
        "entity_types": ["importante"],
        "tags": ["NIS2", "NIS2", " misure "],
        "effective_date": "2026-01-15",
        "publication_date": "2025-12",
    }
    base.update(overrides)
    return json.dumps({k: v for k, v in base.items() if v is not None})


@pytest.fixture
def client(tmp_path: Path):
    settings = Settings(_env_file=None, data_dir=tmp_path / "data",
                        database_url=f"sqlite:///{tmp_path / 'test.db'}", max_upload_size_mb=1)
    settings.ensure_directories()
    engine = create_db_engine(settings.database_url)
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides[get_session_factory] = lambda: factory
    app.dependency_overrides[get_job_runner] = lambda: InlineJobRunner()
    try:
        c = TestClient(app, raise_server_exceptions=False)
        c.settings = settings  # type: ignore[attr-defined]
        yield c
    finally:
        app.dependency_overrides.clear()
        engine.dispose()


def upload(client, content: bytes, filename="allegato.pdf", mime=PDF_MIME, metadata=None):
    return client.post(
        "/api/kb/documents",
        files={"file": (filename, io.BytesIO(content), mime)},
        data={"metadata": metadata or meta()},
    )


# ------------------------------------------------------------------ lifecycle
def test_upload_parses_and_becomes_current(client):
    r = upload(client, make_pdf("Gli obiettivi sono compresi."))
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["document_id"] == "ACN-TEST-ALL1"
    assert body["status"] == "PARSED"
    cur = body["current_version"]
    assert cur["version"] == "2025-12-18" and cur["is_current"]
    assert cur["parser_name"] == "pdf-pymupdf" and cur["block_count"] > 0
    assert cur["effective_date"] == "2026-01-15" and cur["publication_date"] == "2025-12"
    assert body["tags"] == ["NIS2", "misure"]  # cleaned + deduplicated
    assert body["created_at"].endswith(("Z", "+00:00"))  # always explicit UTC
    assert body["entity_types"] == ["importante"]
    # Stored under an internal UUID name, never the client filename.
    files = list((client.settings.knowledge_base_dir).iterdir())
    assert len(files) == 1 and files[0].name != "allegato.pdf" and files[0].suffix == ".pdf"


def test_list_detail_content_and_stats(client):
    upload(client, make_pdf("Testo A"))
    lst = client.get("/api/kb/documents").json()
    assert [d["document_id"] for d in lst] == ["ACN-TEST-ALL1"]
    detail = client.get("/api/kb/documents/ACN-TEST-ALL1").json()
    assert len(detail["versions"]) == 1
    vid = detail["current_version"]["id"]
    content = client.get(f"/api/kb/versions/{vid}/content").json()
    assert content["extraction_status"] == "OK"
    assert any(s["path"][-1] == "1.1.1 GV.OC-04" for s in content["sections"])
    assert all(b["location"].startswith("pagina 1") for b in content["blocks"])
    stats = client.get("/api/kb/stats").json()
    assert stats["sources_total"] == 1 and stats["sources_by_status"] == {"PARSED": 1}
    assert stats["sources_usable"] in (0, 1)  # depends on today vs effective_date
    assert stats["total_chunks"] == 0  # indexing arrives in Phase 4


def test_audit_trail(client):
    upload(client, make_pdf("Testo audit"))
    events = client.get("/api/kb/documents/ACN-TEST-ALL1/events").json()
    types = {e["event_type"] for e in events}
    assert {"KB_SOURCE_UPLOADED", "KB_PARSE_STARTED", "KB_PARSE_COMPLETED", "KB_VERSION_PROMOTED"} <= types
    uploaded = next(e for e in events if e["event_type"] == "KB_SOURCE_UPLOADED")
    assert len(uploaded["details"]["checksum_sha256"]) == 64
    completed = next(e for e in events if e["event_type"] == "KB_PARSE_COMPLETED")
    assert completed["details"]["parser"] == "pdf-pymupdf"
    assert "duration_ms" in completed["details"]


# --------------------------------------------------------------- versioning
def test_new_version_is_promoted_and_history_kept(client):
    upload(client, make_pdf("Versione uno"))
    r = client.post(
        "/api/kb/documents/ACN-TEST-ALL1/versions",
        files={"file": ("allegato-v2.pdf", io.BytesIO(make_pdf("Versione due")), PDF_MIME)},
        data={"metadata": json.dumps({"version": "2026-06-01"})},
    )
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["current_version"]["version"] == "2026-06-01"
    assert [v["is_current"] for v in body["versions"]].count(True) == 1
    assert {v["version"] for v in body["versions"]} == {"2025-12-18", "2026-06-01"}


def test_failed_new_version_does_not_replace_current(client):
    upload(client, make_pdf("Versione buona"))
    r = client.post(
        "/api/kb/documents/ACN-TEST-ALL1/versions",
        files={"file": ("scansione.pdf", io.BytesIO(make_scanned_pdf()), PDF_MIME)},
        data={"metadata": json.dumps({"version": "2026-scan"})},
    )
    assert r.status_code == 201
    body = r.json()
    assert body["current_version"]["version"] == "2025-12-18"  # still the working one
    assert body["latest_version"]["status"] == "OCR_REQUIRED"
    assert body["status"] == "OCR_REQUIRED"
    assert any("resta in uso la versione 2025-12-18" in n for n in body["notices"])


def test_duplicate_version_label_rejected(client):
    upload(client, make_pdf("uno"))
    r = client.post(
        "/api/kb/documents/ACN-TEST-ALL1/versions",
        files={"file": ("x.pdf", io.BytesIO(make_pdf("due")), PDF_MIME)},
        data={"metadata": json.dumps({"version": "2025-12-18"})},
    )
    assert r.status_code == 409 and r.json()["error"]["code"] == "CONFLICT"


# ------------------------------------------------------------ deduplication
def test_same_file_twice_is_rejected_with_pointer(client):
    pdf = make_pdf("identico")
    upload(client, pdf)
    r = upload(client, pdf, metadata=meta(document_id="ALTRO-ID"))
    assert r.status_code == 409
    err = r.json()["error"]
    assert err["code"] == "DUPLICATE_DOCUMENT"
    assert err["details"]["document_id"] == "ACN-TEST-ALL1"
    assert len(client.get("/api/kb/documents").json()) == 1
    assert list(client.settings.temp_dir.iterdir()) == []  # temp file cleaned up


def test_existing_document_id_rejected(client):
    upload(client, make_pdf("uno"))
    r = upload(client, make_pdf("due"))
    assert r.status_code == 409 and "nuova versione" in r.json()["error"]["message"]


def test_document_id_derived_from_filename_when_missing(client):
    r = upload(client, make_pdf("x"), filename="Linee guida NIS v1.pdf", metadata=meta(document_id=None))
    assert r.status_code == 201
    assert r.json()["document_id"] == "LINEE-GUIDA-NIS-V1"


# ---------------------------------------------------------- upload security
def test_extension_content_mismatch_rejected(client):
    r = upload(client, make_pdf("x"), filename="documento.docx", mime=DOCX_MIME)
    assert r.status_code == 415 and r.json()["error"]["code"] == "UNSUPPORTED_FILE"
    assert client.get("/api/kb/documents").json() == []


def test_declared_mime_mismatch_rejected(client):
    r = upload(client, make_pdf("x"), mime="text/html")
    assert r.status_code == 415


def test_file_too_large_rejected(client):
    big = make_pdf("x") + b"0" * (1024 * 1024 + 10)
    r = upload(client, big)
    assert r.status_code == 413 and r.json()["error"]["code"] == "FILE_TOO_LARGE"
    assert list(client.settings.temp_dir.iterdir()) == []


def test_path_traversal_filename_is_neutralised(client):
    r = upload(client, make_pdf("x"), filename="../../../etc/passwd.pdf")
    assert r.status_code == 201
    assert r.json()["current_version"]["filename"] == "passwd.pdf"
    assert sanitize_filename("..\\..\\win\\evil.docx") == "evil.docx"
    assert sanitize_filename("a/b/<script>.md") == "_script_.md"


def test_password_protected_rejected(client, tmp_path):
    doc = pymupdf.open()
    doc.new_page().insert_text((50, 50), "riservato")
    path = tmp_path / "p.pdf"
    doc.save(path, encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw="a", owner_pw="b")
    r = upload(client, path.read_bytes())
    assert r.status_code == 422 and r.json()["error"]["code"] == "PASSWORD_PROTECTED_FILE"


def test_invalid_metadata_rejected(client):
    r = upload(client, make_pdf("x"), metadata=meta(authority_level="supremo", document_id="bad id"))
    assert r.status_code == 422
    fields = {e["field"] for e in r.json()["error"]["details"]["errors"]}
    assert {"authority_level", "document_id"} <= fields
    r = upload(client, make_pdf("x"), metadata=meta(effective_date="2026-01-15", expiration_date="2025-01-01"))
    assert r.status_code == 422


# -------------------------------------------------------------- OCR / docx
def test_scanned_pdf_marked_ocr_required(client):
    r = upload(client, make_scanned_pdf(), metadata=meta(document_id="SCAN-1"))
    body = r.json()
    assert body["status"] == "OCR_REQUIRED"
    assert body["current_version"] is None
    v = body["latest_version"]
    assert v["error_code"] == "OCR_REQUIRED" and "OCR" in v["status_message"]


def test_docx_source(client, tmp_path):
    d = docx.Document()
    d.add_heading("Controllo accessi", level=1)
    d.add_paragraph("Gli account privilegiati sono revisionati.")
    p = tmp_path / "linee.docx"
    d.save(p)
    r = upload(client, p.read_bytes(), filename="linee.docx", mime=DOCX_MIME,
               metadata=meta(document_id="LG-DOCX", source_type="guideline", authority_level="official"))
    assert r.status_code == 201 and r.json()["status"] == "PARSED"


# ---------------------------------------------------- update / disable / delete
def test_update_metadata_and_disable(client):
    upload(client, make_pdf("x"))
    r = client.patch("/api/kb/documents/ACN-TEST-ALL1",
                     json={"title": "Titolo aggiornato", "entity_types": ["essenziale", "importante"],
                           "active": False})
    body = r.json()
    assert body["title"] == "Titolo aggiornato"
    assert body["status"] == "DISABLED" and not body["active"]
    assert any("disattivata" in n for n in body["notices"])
    events = {e["event_type"] for e in client.get("/api/kb/documents/ACN-TEST-ALL1/events").json()}
    assert {"KB_SOURCE_UPDATED", "KB_SOURCE_DISABLED"} <= events
    assert client.get("/api/kb/stats").json()["sources_usable"] == 0
    r = client.patch("/api/kb/documents/ACN-TEST-ALL1", json={"active": True})
    assert r.json()["status"] == "PARSED"


def test_version_dates_update_and_in_force(client):
    upload(client, make_pdf("x"))
    vid = client.get("/api/kb/documents/ACN-TEST-ALL1").json()["current_version"]["id"]
    yesterday = (date.today() - timedelta(days=1)).isoformat()
    r = client.patch(f"/api/kb/versions/{vid}", json={"effective_date": "2020-01-01", "expiration_date": yesterday})
    assert r.status_code == 200 and r.json()["in_force"] is False
    src = client.get("/api/kb/documents/ACN-TEST-ALL1").json()
    assert any("scaduta" in n for n in src["notices"])
    r = client.patch(f"/api/kb/versions/{vid}", json={"expiration_date": "2019-01-01"})
    assert r.status_code == 409


def test_internal_unvalidated_source_notice(client):
    r = upload(client, make_pdf("mapping"), metadata=meta(document_id="INT-MAP", source_type="internal_mapping",
                                                         authority_level="internal"))
    assert any("non ancora validata" in n for n in r.json()["notices"])
    assert client.get("/api/kb/stats").json()["sources_usable"] == 0  # not a reference until validated
    r = client.patch("/api/kb/documents/INT-MAP", json={"human_validated": True, "effective_date": None})
    assert not any("validata" in n for n in r.json()["notices"])


def test_reparse(client):
    upload(client, make_pdf("x"))
    vid = client.get("/api/kb/documents/ACN-TEST-ALL1").json()["current_version"]["id"]
    r = client.post(f"/api/kb/versions/{vid}/parse")
    assert r.status_code == 202 and r.json()["status"] == "PARSED"


def test_delete_removes_files_but_keeps_audit(client):
    upload(client, make_pdf("x"))
    assert client.delete("/api/kb/documents/ACN-TEST-ALL1").status_code == 204
    assert client.get("/api/kb/documents/ACN-TEST-ALL1").status_code == 404
    assert list(client.settings.knowledge_base_dir.iterdir()) == []
    assert list(client.settings.processed_dir.iterdir()) == []
    from app.models.audit import AuditEvent

    factory = app.dependency_overrides[get_session_factory]()
    with factory() as s:
        deleted = s.query(AuditEvent).filter_by(event_type="KB_SOURCE_DELETED").one()
        assert deleted.entity_id == "ACN-TEST-ALL1"
        assert len(deleted.details["versions"][0]["checksum_sha256"]) == 64


def test_not_found(client):
    r = client.get("/api/kb/documents/NOPE-123")
    assert r.status_code == 404 and r.json()["error"]["code"] == "NOT_FOUND"
