"""Shared helpers + fixture for Knowledge Base API tests (temp DB/dirs, inline jobs,
fake embedder, in-memory Qdrant)."""

from __future__ import annotations

import io
import json
from pathlib import Path

import pymupdf
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker

from app.core.config import Settings, get_settings
from app.core.database import Base, create_db_engine, get_session_factory
from app.core.dependencies import get_embedding_provider, get_index_runner, get_job_runner, get_vector_store
from app.main import app
from app.services.jobs import InlineJobRunner
from app.services.rag.keyword_index import FTS_DDL
from app.services.rag.vector_store import QdrantVectorStore
from tests.fakes import FakeEmbedder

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
                        database_url=f"sqlite:///{tmp_path / 'test.db'}", max_upload_size_mb=1, debug_rag=True)
    settings.ensure_directories()
    engine = create_db_engine(settings.database_url)
    Base.metadata.create_all(engine)
    with engine.begin() as conn:
        conn.exec_driver_sql(FTS_DDL)  # keyword index (created by migration in real deployments)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides[get_session_factory] = lambda: factory
    embedder = FakeEmbedder()
    store = QdrantVectorStore(location=":memory:")
    app.dependency_overrides[get_job_runner] = lambda: InlineJobRunner()
    app.dependency_overrides[get_index_runner] = lambda: InlineJobRunner()
    app.dependency_overrides[get_embedding_provider] = lambda: embedder
    app.dependency_overrides[get_vector_store] = lambda: store
    try:
        c = TestClient(app, raise_server_exceptions=False)
        c.settings = settings  # type: ignore[attr-defined]
        c.embedder = embedder  # type: ignore[attr-defined]
        c.store = store  # type: ignore[attr-defined]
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


# ----------------------------------------------------------------- ACN-like sources for the catalog
XLSX_MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
MEASURE_HEADER = ["Funzione", "Categoria", "Codice", "Descrizione", "Punto", "Requisito", "Ambiti politiche"]


def make_dataset_xlsx(points: list[tuple[str, int, str]], incidents: list[tuple[str, str]]) -> bytes:
    """ACN 'Modalità e specifiche' layout: title row, header row 2, one row per point."""
    import openpyxl

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Misure di sicurezza"
    ws["B1"] = "Misure di sicurezza di base"
    ws.append(MEASURE_HEADER)
    for code, point, text in points:
        family = code.split("-")[0]
        ws.append([family.split(".")[0], family, code, f"Descrizione della misura {code}.", point, text,
                   "b) Ruoli e responsabilità"])
    inc = wb.create_sheet("Incidenti significativi")
    inc["B1"] = "Incidenti significativi di base"
    inc.append(["Codice", "Descrizione"])
    for code, text in incidents:
        inc.append([code, text])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def make_annex_pdf(points: list[tuple[str, int, str]]) -> bytes:
    """ACN annex layout: function > category (code) > measure heading > numbered points."""
    doc = pymupdf.open()
    page = doc.new_page()
    y = 60
    page.insert_text((56, y), "1. GOVERNO (GOVERN)", fontname="hebo", fontsize=12)
    y += 25
    page.insert_text((56, y), "1.1. Ruoli, responsabilità e correlati poteri (GV.RR): Sono stabiliti i ruoli.",
                     fontsize=11)
    current = None
    for i, (code, point, text) in enumerate(points):
        if code != current:
            y += 25
            page.insert_text((56, y), f"1.1.{i + 1}. {code}: Descrizione della misura {code}.", fontsize=11)
            current = code
        y += 20
        page.insert_text((90, y), f"{point}. {text}", fontsize=11)
    return doc.tobytes()


CATALOG_HEADER = ["Codice", "Categoria", "Nome documento (da usare)", "Tipo", "Natura", "Applicabilità",
                  "Requisiti soddisfatti – essenziali (Allegato 2)", "Requisiti soddisfatti – importanti (Allegato 1)",
                  "Approvazione CdA (App. C)", "Riesame / aggiornamento", "Contenuto minimo previsto dalla norma",
                  "Note"]


def make_document_catalog_xlsx(rows: list[tuple[str, str, str, str, str]]) -> bytes:
    """NIS2 document catalog layout: (code, title, type, requirements essenziali, requirements importanti)."""
    import openpyxl

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Catalogo documenti"
    ws.append(CATALOG_HEADER)
    for code, title, doc_type, ess, imp in rows:
        ws.append([code, "Governance", title, doc_type, "Richiesto", "Entrambi", ess, imp, "Sì", "Annuale", "", ""])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
