"""Single entry point for parsing: detect format -> choose parser -> normalised DocumentContent."""

from __future__ import annotations

import hashlib
import logging
import time
from datetime import UTC, datetime
from pathlib import Path

from app.core.errors import AppError, ParsingError
from app.services.parsers.base import DocumentParser
from app.services.parsers.detection import detect_file
from app.services.parsers.models import DocumentContent, DocumentMetadata, ExtractionStatus, SourceFormat

logger = logging.getLogger(__name__)


def sha256_file(path: Path, chunk_size: int = 1024 * 1024) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while chunk := fh.read(chunk_size):
            h.update(chunk)
    return h.hexdigest()


def default_parsers() -> list[DocumentParser]:
    # Imported lazily so that importing the registry does not load every library.
    from app.services.parsers.docx_parser import DocxParser
    from app.services.parsers.pdf_parser import PdfParser
    from app.services.parsers.text_parser import MarkdownParser, TxtParser
    from app.services.parsers.xlsx_parser import XlsxParser

    return [PdfParser(), DocxParser(), XlsxParser(), TxtParser(), MarkdownParser()]


class ParserRegistry:
    def __init__(self, parsers: list[DocumentParser] | None = None) -> None:
        self._parsers: dict[SourceFormat, DocumentParser] = {
            p.format: p for p in (parsers if parsers is not None else default_parsers())
        }

    def parser_for(self, fmt: SourceFormat) -> DocumentParser:
        try:
            return self._parsers[fmt]
        except KeyError as exc:
            raise ParsingError(f"Nessun parser registrato per il formato {fmt.value}.") from exc

    def parse(self, path: Path, *, filename: str | None = None) -> DocumentContent:
        """Parse a file. `filename` is the original name when stored under a UUID.

        Raises UnsupportedFileError / PasswordProtectedError / ParsingError.
        An OCR_REQUIRED result is returned (not raised) so callers can record it.
        """
        path = Path(path)
        if not path.is_file():
            raise ParsingError(f"File non trovato: {path.name}")
        detected = detect_file(path, filename)
        parser = self.parser_for(detected.format)

        started = time.perf_counter()
        try:
            parts = parser.parse(path)
        except AppError:
            raise
        except Exception as exc:  # unexpected library error -> structured error, full trace in log
            logger.exception("Parser %s failed on %s", parser.name, filename or path.name)
            raise ParsingError(f"Errore durante il parsing del file ({type(exc).__name__}).") from exc
        duration_ms = (time.perf_counter() - started) * 1000

        metadata = DocumentMetadata(
            filename=filename or path.name,
            format=detected.format,
            size_bytes=path.stat().st_size,
            checksum_sha256=sha256_file(path),
            parser=parser.name,
            parser_version=parser.version,
            library_version=parser.library_version(),
            parsed_at=datetime.now(UTC),
            parse_duration_ms=round(duration_ms, 1),
            title=parts.title,
            author=parts.author,
            created=parts.created,
            modified=parts.modified,
            page_count=parts.page_count,
            sheet_names=parts.sheet_names,
            encoding=parts.encoding,
            extra=parts.extra,
        )
        content = DocumentContent(
            metadata=metadata,
            status=parts.status or ExtractionStatus.OK,
            warnings=parts.warnings,
            blocks=parts.blocks,
            sections=parts.sections,
            pages=parts.pages,
            sheets=parts.sheets,
        )
        logger.info(
            "Parsed %s with %s v%s: status=%s blocks=%d sections=%d warnings=%d in %.0f ms",
            metadata.filename, parser.name, parser.version, content.status,
            len(content.blocks), len(content.sections), len(content.warnings), duration_ms,
        )
        return content
