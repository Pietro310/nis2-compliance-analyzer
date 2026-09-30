import io
import zipfile

import pytest

from app.core.errors import ParsingError, PasswordProtectedError, UnsupportedFileError
from app.services.parsers.detection import detect_file, mime_allowed
from app.services.parsers.models import Location, SourceFormat
from app.services.parsers.ocr import NoOCRProvider, OCRUnavailableError
from app.services.parsers.registry import ParserRegistry, sha256_file
from app.services.parsers.text_utils import (
    extract_identifiers,
    is_page_number,
    is_toc_line,
    join_lines,
    split_numbering,
)

OLE = bytes.fromhex("D0CF11E0A1B11AE1")


def _zip(path, names):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for n in names:
            zf.writestr(n, "<x/>")
    path.write_bytes(buf.getvalue())
    return path


# ---------------------------------------------------------------- detection
def test_real_formats_detected(regulatory_pdf, company_docx, requirements_xlsx):
    assert detect_file(regulatory_pdf).format is SourceFormat.PDF
    assert detect_file(company_docx).format is SourceFormat.DOCX
    assert detect_file(requirements_xlsx).format is SourceFormat.XLSX


def test_extension_is_not_trusted(regulatory_pdf, tmp_path):
    fake = tmp_path / "documento.docx"
    fake.write_bytes(regulatory_pdf.read_bytes())
    with pytest.raises(UnsupportedFileError, match="non corrisponde"):
        detect_file(fake)


def test_original_filename_used_for_uuid_storage(regulatory_pdf, tmp_path):
    stored = tmp_path / "3f2c9a"  # stored under a UUID without extension
    stored.write_bytes(regulatory_pdf.read_bytes())
    assert detect_file(stored, filename="Allegato 1.pdf").format is SourceFormat.PDF


def test_unsupported_extension_and_empty_file(tmp_path):
    exe = tmp_path / "setup.exe"
    exe.write_bytes(b"MZ\x90\x00")
    with pytest.raises(UnsupportedFileError, match="non supportata"):
        detect_file(exe)
    empty = tmp_path / "vuoto.txt"
    empty.write_bytes(b"")
    with pytest.raises(UnsupportedFileError, match="vuoto"):
        detect_file(empty)


def test_encrypted_office_file_rejected(tmp_path):
    p = tmp_path / "protetto.docx"
    p.write_bytes(OLE + b"\x00" * 512 + "EncryptionInfo".encode("utf-16-le") + b"\x00" * 64)
    with pytest.raises(PasswordProtectedError):
        detect_file(p)


def test_legacy_office_rejected(tmp_path):
    p = tmp_path / "vecchio.xlsx"
    p.write_bytes(OLE + b"\x00" * 2048)
    with pytest.raises(UnsupportedFileError, match="legacy"):
        detect_file(p)


def test_macro_enabled_package_rejected(tmp_path):
    p = _zip(tmp_path / "macro.docx", ["[Content_Types].xml", "word/document.xml", "word/vbaProject.bin"])
    with pytest.raises(UnsupportedFileError, match="macro"):
        detect_file(p)


def test_zip_bomb_rejected(tmp_path):
    p = tmp_path / "bomba.xlsx"
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", "<x/>")
        zf.writestr("xl/workbook.xml", "0" * (20 * 1024 * 1024))  # compresses ~1000:1
    p.write_bytes(buf.getvalue())
    with pytest.raises(UnsupportedFileError, match="compressione"):
        detect_file(p)


def test_binary_disguised_as_text_rejected(tmp_path):
    p = tmp_path / "note.txt"
    p.write_bytes(b"\x7fELF\x02\x01\x01\x00\x00\x00binary")
    with pytest.raises(UnsupportedFileError):
        detect_file(p)


def test_mime_check():
    assert mime_allowed(SourceFormat.PDF, "application/pdf")
    assert mime_allowed(SourceFormat.PDF, "application/octet-stream")
    assert not mime_allowed(SourceFormat.PDF, "text/html")


def test_registry_rejects_missing_file(tmp_path):
    with pytest.raises(ParsingError):
        ParserRegistry().parse(tmp_path / "manca.pdf")


def test_checksum_is_stable(regulatory_pdf):
    assert sha256_file(regulatory_pdf) == sha256_file(regulatory_pdf)


def test_ocr_interface_default_is_unavailable(tmp_path):
    ocr = NoOCRProvider()
    assert not ocr.is_available()
    with pytest.raises(OCRUnavailableError):
        ocr.ocr_pdf_page(tmp_path / "x.pdf", 1)


# ---------------------------------------------------------------- text utils
@pytest.mark.parametrize(
    "text,expected",
    [
        ("1.1.1. GV.OC-04: testo", ("1.1.1", 3, "GV.OC-04: testo")),
        ("1.2 Titolo", ("1.2", 2, "Titolo")),
        ("1. GOVERNO", ("1", 1, "GOVERNO")),
        ("3) punto", ("3", 1, "punto")),
        ("2024 fu un anno", (None, None, "2024 fu un anno")),
        ("12 mesi", (None, None, "12 mesi")),
    ],
)
def test_split_numbering(text, expected):
    assert split_numbering(text) == expected


def test_identifiers():
    text = "Ai sensi dell'articolo 24 e della misura GV.RR-02 (IS-1, POL-01), vedi art. 21."
    assert extract_identifiers(text) == ["art. 24", "GV.RR-02", "IS-1", "POL-01", "art. 21"]


def test_join_lines_dehyphenates():
    assert join_lines(["la gestio-", "ne degli accessi"]) == "la gestione degli accessi"
    assert join_lines(["ISO-", "27001"]) == "ISO- 27001"


def test_toc_and_page_number_patterns():
    assert is_toc_line("1.1. Premessa ........................ 4")
    assert not is_toc_line("Il backup è giornaliero.")
    for t in ("3", "12 di 40", "Pagina 3 di 10", "ii"):
        assert is_page_number(t)
    assert not is_page_number("Articolo 3")


def test_location_labels():
    pdf = Location(format=SourceFormat.PDF, page=17, section_path=["4.3 Account"])
    assert pdf.label() == "pagina 17 – §4.3 Account"
    xl = Location(format=SourceFormat.XLSX, sheet="Access Control", cell_range="B12")
    assert xl.label() == 'Foglio "Access Control", cella B12'
    dx = Location(format=SourceFormat.DOCX, section_path=["4.2 Accessi"], paragraph_in_section=3)
    assert dx.label() == "sezione «4.2 Accessi» / paragrafo 3"


def test_password_protected_pdf_rejected_at_detection(encrypted_pdf):
    with pytest.raises(PasswordProtectedError):
        detect_file(encrypted_pdf)


def test_broken_pdf_rejected(tmp_path):
    p = tmp_path / "rotto.pdf"
    p.write_bytes(b"%PDF-1.7\n garbage without objects")
    with pytest.raises(UnsupportedFileError):
        detect_file(p)
