import pytest

from app.core.errors import PasswordProtectedError
from app.services.parsers.models import BlockType, ExtractionStatus
from app.services.parsers.registry import ParserRegistry


@pytest.fixture(scope="module")
def registry():
    return ParserRegistry()


def test_structure_hierarchy_and_breadcrumb(registry, regulatory_pdf):
    c = registry.parse(regulatory_pdf)
    assert c.status is ExtractionStatus.OK
    paths = [s.path for s in c.sections]
    assert ["ALLEGATO X"] in paths
    assert ["ALLEGATO X", "1 GOVERNO (GOVERN)", "1.1 Contesto organizzativo (GV.OC)", "1.1.1 GV.OC-04"] in paths
    # A long category name: split at the colon even beyond 60 characters.
    assert any(p[-1] == "1.3 Gestione del rischio di cybersecurity della catena di approvvigionamento (GV.SC)"
               for p in paths)
    # Heading "ID.RA-01. <descrizione>" (period instead of colon) is split too.
    assert any(p[-1] == "1.2.1 ID.RA-01" for p in paths)


def test_heading_description_becomes_paragraph(registry, regulatory_pdf):
    c = registry.parse(regulatory_pdf)
    desc = next(b for b in c.blocks if b.text.startswith("Gli obiettivi e i servizi critici"))
    assert desc.type is BlockType.PARAGRAPH
    assert desc.location.section_path[-1] == "1.1.1 GV.OC-04"


def test_list_items_keep_numbering_and_wrapped_lines(registry, regulatory_pdf):
    c = registry.parse(regulatory_pdf)
    item = next(b for b in c.blocks if b.text.startswith("1. E' mantenuto"))
    assert item.type is BlockType.LIST_ITEM
    assert item.number == "1."
    assert item.text.endswith("e di rete rilevanti.")  # continuation line merged
    letters = [b.number for b in c.blocks if b.number in ("a)", "b)")]
    assert letters == ["a)", "b)"]


def test_page_provenance_and_label(registry, regulatory_pdf):
    c = registry.parse(regulatory_pdf)
    item = next(b for b in c.blocks if "cadenza annuale" in b.text)
    assert item.location.page == 2
    assert item.location.bbox is not None
    assert item.location.label().startswith("pagina 2 – §1.2.1 ID.RA-01")


def test_headers_footers_and_page_numbers_removed(registry, regulatory_pdf):
    c = registry.parse(regulatory_pdf)
    text = c.full_text()
    assert "Allegato X - Misure di sicurezza di prova" not in text
    assert "1 di 2" not in text and "2 di 2" not in text
    assert c.metadata.extra["removed_furniture_lines"] >= 4


def test_footnote_detected(registry, regulatory_pdf):
    c = registry.parse(regulatory_pdf)
    notes = [b for b in c.blocks if b.type is BlockType.FOOTNOTE]
    assert len(notes) == 1 and "Nota di prova" in notes[0].text


def test_identifiers_extracted(registry, regulatory_pdf):
    c = registry.parse(regulatory_pdf)
    ids = {i for b in c.blocks for i in b.identifiers}
    assert {"GV.OC-04", "ID.RA-01"} <= ids
    assert "OC-04" not in ids  # nested match discarded


def test_scanned_pdf_is_ocr_required_and_not_read(registry, scanned_pdf):
    c = registry.parse(scanned_pdf)
    assert c.status is ExtractionStatus.OCR_REQUIRED
    assert c.blocks == []  # never pretend to have read it
    assert not c.is_usable
    assert all(p.needs_ocr for p in c.pages)
    assert any("OCR" in w for w in c.warnings)


def test_partially_scanned_pdf_is_partial(registry, partially_scanned_pdf):
    c = registry.parse(partially_scanned_pdf)
    assert c.status is ExtractionStatus.PARTIAL
    assert [p.number for p in c.pages if p.needs_ocr] == [3]
    assert any("3" in w for w in c.warnings)
    assert all(b.location.page != 3 for b in c.blocks)


def test_password_protected_pdf_rejected(registry, encrypted_pdf):
    with pytest.raises(PasswordProtectedError):
        registry.parse(encrypted_pdf)


def test_metadata(registry, regulatory_pdf):
    c = registry.parse(regulatory_pdf)
    m = c.metadata
    assert m.page_count == 2 and len(c.pages) == 2
    assert len(m.checksum_sha256) == 64
    assert m.parser == "pdf-pymupdf" and m.parser_version
