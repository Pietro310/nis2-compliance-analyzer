"""Content-based file type detection and structural safety checks.

The extension is never trusted on its own: the real format is determined
from the file's bytes and must agree with the extension.

Rejected up-front:
  * encrypted / password-protected Office files (OOXML inside an OLE container)
    and password-protected or structurally broken PDFs
  * legacy binary Office formats (.doc/.xls) and macro-enabled packages
  * ZIP bombs (excessive uncompressed size or compression ratio)
  * binary content declared as .txt/.md
"""

from __future__ import annotations

import zipfile
from dataclasses import dataclass
from pathlib import Path

from app.core.errors import PasswordProtectedError, UnsupportedFileError
from app.services.parsers.models import SourceFormat

EXTENSION_FORMATS: dict[str, SourceFormat] = {
    ".pdf": SourceFormat.PDF,
    ".docx": SourceFormat.DOCX,
    ".xlsx": SourceFormat.XLSX,
    ".txt": SourceFormat.TXT,
    ".md": SourceFormat.MD,
    ".markdown": SourceFormat.MD,
}

# MIME types a browser may legitimately send for each format (checked at upload time).
ALLOWED_MIME_TYPES: dict[SourceFormat, frozenset[str]] = {
    SourceFormat.PDF: frozenset({"application/pdf", "application/x-pdf"}),
    SourceFormat.DOCX: frozenset(
        {"application/vnd.openxmlformats-officedocument.wordprocessingml.document"}
    ),
    SourceFormat.XLSX: frozenset({"application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"}),
    SourceFormat.TXT: frozenset({"text/plain"}),
    SourceFormat.MD: frozenset({"text/markdown", "text/x-markdown", "text/plain"}),
}
GENERIC_MIME_TYPES = frozenset({"application/octet-stream", ""})

_OLE_MAGIC = bytes.fromhex("D0CF11E0A1B11AE1")
_ZIP_MAGIC = b"PK\x03\x04"
_ENCRYPTED_OOXML_MARKERS = ("EncryptionInfo".encode("utf-16-le"), "EncryptedPackage".encode("utf-16-le"))

MAX_UNCOMPRESSED_BYTES = 500 * 1024 * 1024
MAX_COMPRESSION_RATIO = 150
TEXT_SNIFF_BYTES = 64 * 1024


@dataclass(frozen=True)
class DetectedFile:
    format: SourceFormat
    extension: str
    detail: str


def _sniff_zip(path: Path) -> tuple[SourceFormat, str]:
    try:
        with zipfile.ZipFile(path) as zf:
            infos = zf.infolist()
            names = {i.filename for i in infos}
            total = sum(i.file_size for i in infos)
            compressed = sum(i.compress_size for i in infos) or 1
    except zipfile.BadZipFile as exc:
        raise UnsupportedFileError("File ZIP/Office danneggiato o non valido.") from exc

    if total > MAX_UNCOMPRESSED_BYTES or total / compressed > MAX_COMPRESSION_RATIO:
        raise UnsupportedFileError(
            "Il file ha un rapporto di compressione anomalo (possibile ZIP bomb) ed è stato rifiutato."
        )
    if "[Content_Types].xml" not in names:
        raise UnsupportedFileError("Archivio ZIP non riconosciuto come documento Office.")
    if any(n.lower().endswith("vbaproject.bin") for n in names):
        raise UnsupportedFileError("I documenti con macro non sono supportati. Salvare come .docx/.xlsx senza macro.")
    if "word/document.xml" in names:
        return SourceFormat.DOCX, "OOXML WordprocessingML"
    if "xl/workbook.xml" in names:
        return SourceFormat.XLSX, "OOXML SpreadsheetML"
    raise UnsupportedFileError("Documento Office di tipo non supportato (sono ammessi DOCX e XLSX).")


def _sniff_ole(head: bytes, path: Path) -> None:
    # An encrypted DOCX/XLSX is stored as an OLE compound file containing
    # EncryptionInfo / EncryptedPackage streams (MS-OFFCRYPTO).
    data = head if len(head) >= 1024 * 1024 else path.read_bytes()[: 4 * 1024 * 1024]
    if any(marker in data for marker in _ENCRYPTED_OOXML_MARKERS):
        raise PasswordProtectedError(
            "Il documento è protetto da password o cifrato. Rimuovere la protezione e ricaricarlo."
        )
    raise UnsupportedFileError(
        "Formato Office legacy (.doc/.xls) non supportato. Convertire il file in DOCX o XLSX."
    )


def _check_pdf_structure(path: Path) -> None:
    """Minimal structural validation: the PDF opens, is not password-protected, has pages."""
    import pymupdf  # local import: detection stays cheap for non-PDF files

    try:
        doc = pymupdf.open(path)
    except Exception as exc:
        raise UnsupportedFileError("PDF danneggiato o non valido.") from exc
    try:
        if doc.needs_pass:
            raise PasswordProtectedError(
                "Il PDF è protetto da password. Rimuovere la protezione e ricaricarlo."
            )
        if doc.page_count == 0:
            raise UnsupportedFileError("Il PDF non contiene pagine.")
    finally:
        doc.close()


def _looks_like_text(sample: bytes) -> bool:
    if b"\x00" in sample:
        return False
    try:
        sample.decode("utf-8")
        return True
    except UnicodeDecodeError as exc:
        # A multibyte char may be cut at the end of the sample.
        if exc.start >= len(sample) - 4:
            return True
    # Legacy single-byte encodings: accept if control characters are rare.
    controls = sum(1 for b in sample if b < 9 or 13 < b < 32)
    return controls / max(1, len(sample)) < 0.01


def detect_file(path: Path, filename: str | None = None) -> DetectedFile:
    """Determine the real format of `path` and check it agrees with the extension.

    `filename` is the original (user-supplied) name when the file is stored
    under an internal UUID name.
    """
    ext = Path(filename or path.name).suffix.lower()
    declared = EXTENSION_FORMATS.get(ext)
    if declared is None:
        allowed = ", ".join(sorted({e for e in EXTENSION_FORMATS if e != ".markdown"}))
        raise UnsupportedFileError(f"Estensione '{ext or '(nessuna)'}' non supportata. Ammesse: {allowed}.")

    size = path.stat().st_size
    if size == 0:
        raise UnsupportedFileError("Il file è vuoto.")

    with path.open("rb") as fh:
        head = fh.read(TEXT_SNIFF_BYTES)

    if head.startswith(_OLE_MAGIC):
        _sniff_ole(head, path)
    if b"%PDF-" in head[:1024]:
        actual, detail = SourceFormat.PDF, "PDF"
        if declared is SourceFormat.PDF:
            _check_pdf_structure(path)
    elif head.startswith(_ZIP_MAGIC):
        actual, detail = _sniff_zip(path)
    elif _looks_like_text(head):
        actual = SourceFormat.MD if declared is SourceFormat.MD else SourceFormat.TXT
        detail = "text"
    else:
        raise UnsupportedFileError("Contenuto binario non riconosciuto.")

    if actual is not declared:
        raise UnsupportedFileError(
            f"Il contenuto del file ({actual.value.upper()}) non corrisponde all'estensione '{ext}'."
        )
    return DetectedFile(format=actual, extension=ext, detail=detail)


def mime_allowed(fmt: SourceFormat, mime: str | None) -> bool:
    """Check a client-declared MIME type (upload) against the detected format."""
    mime = (mime or "").split(";")[0].strip().lower()
    return mime in GENERIC_MIME_TYPES or mime in ALLOWED_MIME_TYPES[fmt]
