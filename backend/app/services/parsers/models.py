"""Normalised document model produced by every parser.

Whatever the source format, a parsed document is a `DocumentContent`:
an ordered list of `Block`s (headings, paragraphs, list items, tables,
spreadsheet rows, footnotes), the `Section` tree derived from the headings,
per-page / per-sheet information and extraction warnings.

Every block carries a `Location` precise enough to cite it later
("pagina 17", "sezione «4.2 Controllo accessi» / paragrafo 3",
'Foglio "Access Control", cella B12') and to build a preview of the
original document.
"""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field


class SourceFormat(StrEnum):
    PDF = "pdf"
    DOCX = "docx"
    XLSX = "xlsx"
    TXT = "txt"
    MD = "md"


class ExtractionStatus(StrEnum):
    OK = "OK"
    # Text extracted, but some parts could not be read (e.g. a few scanned
    # pages): see `warnings` and `pages[].needs_ocr`.
    PARTIAL = "PARTIAL"
    # No usable text layer: the document must go through OCR first. The
    # content is NOT extracted and must not be used for analysis.
    OCR_REQUIRED = "OCR_REQUIRED"


class BlockType(StrEnum):
    HEADING = "heading"
    PARAGRAPH = "paragraph"
    LIST_ITEM = "list_item"
    TABLE = "table"
    SHEET_ROW = "sheet_row"
    FOOTNOTE = "footnote"


class Location(BaseModel):
    """Provenance of an extracted element. Fields not relevant to the format stay None."""

    format: SourceFormat
    section_path: list[str] = Field(default_factory=list)
    # PDF (1-based page numbers; bbox in PDF points: x0, y0, x1, y1)
    page: int | None = None
    page_end: int | None = None
    bbox: tuple[float, float, float, float] | None = None
    # DOCX: progressive index of the body paragraph (1-based), index of the
    # paragraph inside its section, and table coordinates
    paragraph_index: int | None = None
    paragraph_in_section: int | None = None
    table_index: int | None = None
    # TXT / MD (1-based, inclusive)
    line_start: int | None = None
    line_end: int | None = None
    # XLSX (1-based rows, A1-style ranges)
    sheet: str | None = None
    row_start: int | None = None
    row_end: int | None = None
    cell_range: str | None = None

    def label(self) -> str:
        """Human-readable citation, e.g. 'pagina 12 – §1.1.1 GV.OC-04'."""
        section = f"§{self.section_path[-1]}" if self.section_path else None
        parts: list[str] = []
        if self.format is SourceFormat.PDF and self.page is not None:
            same = self.page_end in (None, self.page)
            parts.append(f"pagina {self.page}" if same else f"pagine {self.page}–{self.page_end}")
            if section:
                parts.append(section)
        elif self.format is SourceFormat.XLSX and self.sheet is not None:
            if self.cell_range:
                noun = "celle" if ":" in self.cell_range else "cella"
                parts.append(f'Foglio "{self.sheet}", {noun} {self.cell_range}')
            elif self.row_start is not None:
                rows = (
                    f"riga {self.row_start}"
                    if self.row_end in (None, self.row_start)
                    else f"righe {self.row_start}–{self.row_end}"
                )
                parts.append(f'Foglio "{self.sheet}", {rows}')
            else:
                parts.append(f'Foglio "{self.sheet}"')
        elif self.format is SourceFormat.DOCX:
            if section:
                parts.append(f"sezione «{self.section_path[-1]}»")
            if self.table_index is not None:
                parts.append(f"tabella {self.table_index}")
            elif self.paragraph_in_section is not None and section:
                parts.append(f"paragrafo {self.paragraph_in_section}")
            elif self.paragraph_index is not None:
                parts.append(f"paragrafo {self.paragraph_index}")
        else:  # TXT / MD
            if section:
                parts.append(section)
            if self.line_start is not None:
                same = self.line_end in (None, self.line_start)
                parts.append(f"riga {self.line_start}" if same else f"righe {self.line_start}–{self.line_end}")
        return " – ".join(parts) if self.format is SourceFormat.PDF else " / ".join(parts)


class TableData(BaseModel):
    header: list[str] | None = None
    rows: list[list[str]] = Field(default_factory=list)

    @property
    def n_cols(self) -> int:
        widths = [len(r) for r in self.rows] + ([len(self.header)] if self.header else [])
        return max(widths, default=0)


class Block(BaseModel):
    id: str
    type: BlockType
    text: str
    location: Location
    section_id: str | None = None
    level: int | None = None  # headings only
    number: str | None = None  # explicit numbering as printed ("1.1.1", "a)", "3.")
    table: TableData | None = None
    # Normative / catalogue identifiers found in the text (GV.OC-04, IS-1, POL-01, art. 21 …)
    identifiers: list[str] = Field(default_factory=list)
    # Format-specific extras (style name, font size, cells mapping, …)
    attrs: dict[str, Any] = Field(default_factory=dict)


class Section(BaseModel):
    id: str
    title: str
    number: str | None = None
    level: int
    parent_id: str | None = None
    path: list[str]  # breadcrumb including this section
    heading_block_id: str | None = None
    location: Location


class PageInfo(BaseModel):
    number: int
    char_count: int
    image_count: int = 0
    has_text: bool
    needs_ocr: bool = False
    is_toc: bool = False  # printed table of contents (excluded from content)


class SheetInfo(BaseModel):
    name: str
    state: str = "visible"
    header_row: int | None = None
    headers: list[str] = Field(default_factory=list)
    first_data_row: int | None = None
    last_row: int | None = None
    data_row_count: int = 0
    dimensions: str | None = None


class DocumentMetadata(BaseModel):
    filename: str
    format: SourceFormat
    size_bytes: int
    checksum_sha256: str
    parser: str
    parser_version: str
    library_version: str | None = None
    parsed_at: datetime
    parse_duration_ms: float | None = None
    title: str | None = None
    author: str | None = None
    created: str | None = None
    modified: str | None = None
    page_count: int | None = None
    sheet_names: list[str] = Field(default_factory=list)
    encoding: str | None = None  # TXT/MD
    extra: dict[str, Any] = Field(default_factory=dict)


class DocumentContent(BaseModel):
    metadata: DocumentMetadata
    status: ExtractionStatus = ExtractionStatus.OK
    warnings: list[str] = Field(default_factory=list)
    blocks: list[Block] = Field(default_factory=list)
    sections: list[Section] = Field(default_factory=list)
    pages: list[PageInfo] = Field(default_factory=list)
    sheets: list[SheetInfo] = Field(default_factory=list)

    # Convenience views matching the conceptual model of the spec -------------
    @property
    def paragraphs(self) -> list[Block]:
        return [b for b in self.blocks if b.type in (BlockType.PARAGRAPH, BlockType.LIST_ITEM)]

    @property
    def tables(self) -> list[Block]:
        return [b for b in self.blocks if b.type is BlockType.TABLE]

    @property
    def headings(self) -> list[Block]:
        return [b for b in self.blocks if b.type is BlockType.HEADING]

    @property
    def is_usable(self) -> bool:
        """False when the text could not be extracted (never analyse such a document)."""
        return self.status is not ExtractionStatus.OCR_REQUIRED and bool(self.blocks)

    def full_text(self) -> str:
        return "\n\n".join(b.text for b in self.blocks)
