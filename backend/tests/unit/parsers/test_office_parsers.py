import pytest
from docx.oxml import parse_xml

from app.services.parsers.docx_parser import _para_text
from app.services.parsers.models import BlockType, ExtractionStatus
from app.services.parsers.registry import ParserRegistry


@pytest.fixture(scope="module")
def registry():
    return ParserRegistry()


# ------------------------------------------------------------------ DOCX
def test_docx_sections_and_paragraph_locations(registry, company_docx):
    c = registry.parse(company_docx)
    assert c.status is ExtractionStatus.OK
    assert c.metadata.title == "Procedura gestione accessi"
    ciso = next(b for b in c.blocks if "CISO." in b.text)
    assert ciso.location.section_path == [
        "Procedura gestione accessi", "Controllo accessi", "Account privilegiati"
    ]
    assert ciso.location.paragraph_in_section == 1
    second = next(b for b in c.blocks if "registro GV.RR-02" in b.text)
    assert second.location.paragraph_in_section == 2
    assert second.location.paragraph_index > ciso.location.paragraph_index
    assert second.location.label() == "sezione «Account privilegiati» / paragrafo 2"
    assert "GV.RR-02" in second.identifiers


def test_docx_list_and_table(registry, company_docx):
    c = registry.parse(company_docx)
    item = next(b for b in c.blocks if b.text.startswith("Verifica trimestrale"))
    assert item.type is BlockType.LIST_ITEM
    table = c.tables[0]
    assert table.table.header == ["Ruolo", "Responsabilita'", "Frequenza"]
    assert table.table.rows[0] == ["CISO", "Revisione account", "Da definire"]
    assert "Ruolo: CISO | Responsabilita': Revisione account" in table.text
    assert table.location.table_index == 1
    assert table.location.section_path[-1] == "Account privilegiati"


def test_docx_section_closes_on_same_level_heading(registry, company_docx):
    c = registry.parse(company_docx)
    last = next(b for b in c.blocks if "riesaminato annualmente" in b.text)
    assert last.location.section_path == ["Procedura gestione accessi", "Riesame"]


def test_docx_tracked_changes_text():
    xml = (
        '<w:p xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        "<w:r><w:t>Revisione </w:t></w:r>"
        '<w:del w:id="1" w:author="a"><w:r><w:delText>mensile</w:delText></w:r></w:del>'
        '<w:ins w:id="2" w:author="a"><w:r><w:t>trimestrale</w:t></w:r></w:ins>'
        "</w:p>"
    )
    assert _para_text(parse_xml(xml)) == "Revisione trimestrale"


# ------------------------------------------------------------------ XLSX
def test_xlsx_header_detection_below_title_row(registry, requirements_xlsx):
    c = registry.parse(requirements_xlsx)
    sheet = next(s for s in c.sheets if s.name == "Access Control")
    assert sheet.header_row == 2
    assert sheet.headers == ["Categoria", "Codice", "Punto", "Requisito"]
    assert sheet.data_row_count == 3  # empty row skipped


def test_xlsx_rows_are_separate_blocks_with_cell_coordinates(registry, requirements_xlsx):
    c = registry.parse(requirements_xlsx)
    rows = [b for b in c.blocks if b.type is BlockType.SHEET_ROW and b.location.sheet == "Access Control"]
    first = rows[0]
    assert first.location.row_start == 3
    assert first.location.cell_range == "A3:D3"
    assert first.attrs["cells"]["Codice"] == "PR.AA-05"
    assert first.attrs["cell_refs"]["Requisito"] == "D3"
    assert first.location.label() == 'Foglio "Access Control", celle A3:D3'
    assert first.text.startswith("Categoria: PR.AA | Codice: PR.AA-05 | Punto: 1")


def test_xlsx_merged_cells_are_expanded(registry, requirements_xlsx):
    c = registry.parse(requirements_xlsx)
    row4 = next(b for b in c.blocks if b.type is BlockType.SHEET_ROW and b.location.row_start == 4
                and b.location.sheet == "Access Control")
    assert row4.attrs["cells"]["Categoria"] == "PR.AA"


def test_xlsx_title_row_error_cells_hidden_and_empty_sheets(registry, requirements_xlsx):
    c = registry.parse(requirements_xlsx)
    assert any(b.type is BlockType.PARAGRAPH and b.text == "Requisiti di controllo accessi" for b in c.blocks)
    assert "#VALUE!" not in c.full_text()
    assert any("errore di formula" in w for w in c.warnings)
    assert any("nascosto" in w for w in c.warnings)
    assert [s.name for s in c.sheets] == ["Access Control", "Note"]  # empty sheet skipped
    assert c.metadata.sheet_names == ["Access Control", "Note", "Vuoto"]


# ------------------------------------------------------------------ TXT / MD
def test_txt_parser(registry, tmp_path):
    p = tmp_path / "nota.txt"
    p.write_text(
        "PROCEDURA BACKUP\n\n1.1 Ambito\nIl backup riguarda i sistemi\nrilevanti.\n\n"
        "- copia giornaliera\n- copia settimanale\n",
        encoding="utf-8",
    )
    c = registry.parse(p)
    assert [s.path[-1] for s in c.sections] == ["PROCEDURA BACKUP", "1.1 Ambito"]
    para = next(b for b in c.blocks if b.text.startswith("Il backup"))
    assert para.text == "Il backup riguarda i sistemi rilevanti."
    assert (para.location.line_start, para.location.line_end) == (4, 5)
    items = [b for b in c.blocks if b.type is BlockType.LIST_ITEM]
    assert [i.text for i in items] == ["- copia giornaliera", "- copia settimanale"]
    assert c.metadata.encoding == "utf-8"


def test_txt_legacy_encoding_warns(registry, tmp_path):
    p = tmp_path / "vecchio.txt"
    p.write_bytes("Periodicità della revisione: annuale.".encode("cp1252"))
    c = registry.parse(p)
    assert "Periodicità" in c.full_text()
    assert c.metadata.encoding == "cp1252" and c.warnings


def test_markdown_parser(registry, tmp_path):
    p = tmp_path / "policy.md"
    p.write_text(
        "---\ntitle: Policy accessi\n---\n"
        "# Policy accessi\n\nTesto **introduttivo** con [link](http://example.org).\n\n"
        "## 4.2 Account privilegiati\n\n- revisione trimestrale\n- responsabile: [DA DEFINIRE]\n\n"
        "| Ruolo | Compito |\n|---|---|\n| CISO | Approva |\n\n"
        "```\ncodice non interpretato\n```\n",
        encoding="utf-8",
    )
    c = registry.parse(p)
    assert c.metadata.title == "Policy accessi"
    assert [s.path for s in c.sections] == [["Policy accessi"], ["Policy accessi", "4.2 Account privilegiati"]]
    intro = next(b for b in c.blocks if b.text.startswith("Testo"))
    assert intro.text == "Testo introduttivo con link (http://example.org)."
    items = [b for b in c.blocks if b.type is BlockType.LIST_ITEM]
    assert len(items) == 2 and items[0].location.section_path[-1] == "4.2 Account privilegiati"
    assert c.tables[0].table.rows == [["CISO", "Approva"]]
    code = next(b for b in c.blocks if b.attrs.get("code"))
    assert code.text == "codice non interpretato"
    assert code.location.label().startswith("§4.2 Account privilegiati / righe")
