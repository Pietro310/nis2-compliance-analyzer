"""Fixture documents generated on the fly (no dependency on the real Knowledge Base)."""

from __future__ import annotations

from pathlib import Path

import docx
import openpyxl
import pymupdf
import pytest

A4 = (595, 842)


def _pdf_text(page: pymupdf.Page, y: float, text: str, *, x: float = 56, size: float = 11, bold: bool = False):
    page.insert_text((x, y), text, fontsize=size, fontname="hebo" if bold else "helv")


@pytest.fixture
def regulatory_pdf(tmp_path: Path) -> Path:
    """Two pages in the style of the ACN annexes."""
    doc = pymupdf.open()
    for pno in (1, 2):
        page = doc.new_page(width=A4[0], height=A4[1])
        _pdf_text(page, 30, "Allegato X - Misure di sicurezza di prova", x=200, size=9)  # running header
        _pdf_text(page, 815, f"{pno} di 2", x=500, size=9)  # page number
        if pno == 1:
            _pdf_text(page, 90, "ALLEGATO X", x=250, size=14, bold=True)
            _pdf_text(page, 130, "1. GOVERNO (GOVERN)", bold=True)
            _pdf_text(page, 160, "1.1. Contesto organizzativo (GV.OC): Il contesto e' compreso.")
            _pdf_text(page, 190, "1.1.1. GV.OC-04: Gli obiettivi e i servizi critici sono compresi e comunicati.")
            _pdf_text(page, 215, "1. E' mantenuto un elenco aggiornato dei sistemi informativi", x=90)
            _pdf_text(page, 229, "e di rete rilevanti.", x=108)
            _pdf_text(page, 250, "2. Il responsabile della revisione e' individuato.", x=90)
            _pdf_text(page, 760, "1 Nota di prova a pie' di pagina.", size=8)
        else:
            _pdf_text(page, 90, "1.2. Politica (GV.PO): La politica di cybersecurity e' stabilita e applicata.")
            _pdf_text(page, 105, "1.3. Gestione del rischio di cybersecurity della catena di approvvigionamento "
                      "(GV.SC): I processi sono gestiti.", size=8)
            _pdf_text(page, 120, "1.2.1. ID.RA-01. Le vulnerabilita' negli asset sono identificate e registrate.")
            _pdf_text(page, 145, "1. Le politiche sono riesaminate almeno con cadenza annuale.", x=90)
            _pdf_text(page, 165, "a) gestione del rischio;", x=108)
            _pdf_text(page, 180, "b) ruoli e responsabilita';", x=108)
    path = tmp_path / "allegato.pdf"
    doc.save(path)
    return path


@pytest.fixture
def scanned_pdf(tmp_path: Path) -> Path:
    """Image-only pages: no text layer."""
    doc = pymupdf.open()
    pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 200, 200), False)
    pix.clear_with(200)
    for _ in range(3):
        page = doc.new_page(width=A4[0], height=A4[1])
        page.insert_image(pymupdf.Rect(50, 50, 545, 792), pixmap=pix)
    path = tmp_path / "scansione.pdf"
    doc.save(path)
    return path


@pytest.fixture
def partially_scanned_pdf(tmp_path: Path) -> Path:
    doc = pymupdf.open()
    pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 100, 100), False)
    pix.clear_with(220)
    for pno in range(1, 5):
        page = doc.new_page(width=A4[0], height=A4[1])
        if pno == 3:
            page.insert_image(pymupdf.Rect(50, 50, 545, 792), pixmap=pix)
        else:
            _pdf_text(page, 100, f"Pagina di testo numero {pno} con contenuto sufficiente per l'estrazione.")
    path = tmp_path / "misto.pdf"
    doc.save(path)
    return path


@pytest.fixture
def encrypted_pdf(tmp_path: Path) -> Path:
    doc = pymupdf.open()
    _pdf_text(doc.new_page(), 100, "Contenuto riservato")
    path = tmp_path / "cifrato.pdf"
    doc.save(path, encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw="segreto", owner_pw="owner")
    return path


@pytest.fixture
def company_docx(tmp_path: Path) -> Path:
    d = docx.Document()
    d.core_properties.title = "Procedura gestione accessi"
    d.add_paragraph("Procedura gestione accessi", style="Title")
    d.add_heading("Scopo", level=1)
    d.add_paragraph("La presente procedura disciplina la gestione degli accessi.")
    d.add_heading("Controllo accessi", level=1)
    d.add_heading("Account privilegiati", level=2)
    d.add_paragraph("Il responsabile della revisione e' il CISO.")
    d.add_paragraph("Le evidenze della revisione sono archiviate nel registro GV.RR-02.")
    d.add_paragraph("Verifica trimestrale degli account", style="List Bullet")
    table = d.add_table(rows=3, cols=3)
    for r, row in enumerate([["Ruolo", "Responsabilita'", "Frequenza"],
                             ["CISO", "Revisione account", "Da definire"],
                             ["IT", "Disattivazione", "Immediata"]]):
        for c, val in enumerate(row):
            table.cell(r, c).text = val
    d.add_heading("Riesame", level=1)
    d.add_paragraph("Il documento e' riesaminato annualmente.")
    path = tmp_path / "procedura.docx"
    d.save(path)
    return path


@pytest.fixture
def requirements_xlsx(tmp_path: Path) -> Path:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Access Control"
    ws["A1"] = "#VALUE!"  # cached formula error, as in real ACN workbooks
    ws["B1"] = "Requisiti di controllo accessi"
    ws.append(["Categoria", "Codice", "Punto", "Requisito"])
    ws.append(["PR.AA", "PR.AA-05", 1, "Gli account privilegiati sono revisionati periodicamente."])
    ws.append([None, "PR.AA-05", 2, "La revisione e' documentata."])
    ws.append([None, None, None, None])  # empty row: skipped
    ws.append(["DE.CM", "DE.CM-01", 1, "Le reti sono monitorate."])
    ws.merge_cells("A3:A4")  # category spans two rows
    hidden = wb.create_sheet("Note")
    hidden.sheet_state = "hidden"
    hidden.append(["Voce", "Indicazione"])
    hidden.append(["Fonte", "Documento di prova"])
    wb.create_sheet("Vuoto")
    path = tmp_path / "requisiti.xlsx"
    wb.save(path)
    return path
