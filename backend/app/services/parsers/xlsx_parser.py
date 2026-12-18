"""XLSX parser based on openpyxl (cached values only: formulas are never evaluated,
macros and external links are never loaded).

A spreadsheet is NOT flattened into one text block. For every sheet:

* the header row is detected among the first rows (row with the most text
  cells; a title row above it — common in regulatory sheets — is kept as a
  paragraph);
* every data row becomes a SHEET_ROW block: "Header: value | Header: value",
  with sheet name, row number, cell range and a header -> cell coordinate map,
  so a citation can point to 'Foglio "Misure di sicurezza", cella F12';
* merged cells are expanded (their value is repeated in each covered cell) so
  that each row is self-contained;
* formula error values (#VALUE!, #REF!, …) are dropped and reported.
"""

from __future__ import annotations

from importlib.metadata import version as pkg_version
from pathlib import Path

import openpyxl
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.worksheet import Worksheet

from app.core.errors import ParsingError
from app.services.parsers.base import DocumentBuilder, DocumentParser, ParsedParts
from app.services.parsers.models import BlockType, SheetInfo, SourceFormat
from app.services.parsers.text_utils import cell_to_str, normalize_inline

HEADER_SCAN_ROWS = 15
MAX_ROWS_PER_SHEET = 100_000
MAX_COLS = 200


class XlsxParser(DocumentParser):
    name = "xlsx-openpyxl"
    version = "1.0.0"
    format = SourceFormat.XLSX
    extensions = (".xlsx",)

    @staticmethod
    def library_version() -> str | None:
        return pkg_version("openpyxl")

    def parse(self, path: Path) -> ParsedParts:
        try:
            wb = openpyxl.load_workbook(path, data_only=True, keep_vba=False, keep_links=False)
        except Exception as exc:
            raise ParsingError(f"XLSX non leggibile o danneggiato: {exc}") from exc

        builder = DocumentBuilder(SourceFormat.XLSX)
        warnings: list[str] = []
        sheets: list[SheetInfo] = []
        try:
            for ws in wb.worksheets:
                info = self._parse_sheet(ws, builder, warnings)
                if info is not None:
                    sheets.append(info)
            props = wb.properties
            return ParsedParts(
                blocks=builder.blocks,
                sections=builder.sections,
                warnings=warnings,
                sheets=sheets,
                sheet_names=list(wb.sheetnames),
                title=(props.title or "").strip() or None,
                author=(props.creator or "").strip() or None,
                created=props.created.isoformat() if props.created else None,
                modified=props.modified.isoformat() if props.modified else None,
            )
        finally:
            wb.close()

    # ------------------------------------------------------------------ sheet
    def _parse_sheet(self, ws: Worksheet, builder: DocumentBuilder, warnings: list[str]) -> SheetInfo | None:
        name = ws.title
        max_row, max_col = ws.max_row or 0, min(ws.max_column or 0, MAX_COLS)
        if (ws.max_column or 0) > MAX_COLS:
            warnings.append(f'Foglio "{name}": oltre {MAX_COLS} colonne, colonne successive ignorate.')
        if max_row > MAX_ROWS_PER_SHEET:
            warnings.append(
                f'Foglio "{name}": {max_row} righe, elaborate solo le prime {MAX_ROWS_PER_SHEET}.'
            )
            max_row = MAX_ROWS_PER_SHEET

        grid, errors = self._read_grid(ws, max_row, max_col)
        if errors:
            warnings.append(
                f'Foglio "{name}": {len(errors)} celle con errore di formula ignorate '
                f"({', '.join(errors[:5])}{'…' if len(errors) > 5 else ''})."
            )
        nonempty_rows = [r for r in range(1, max_row + 1) if any(grid.get((r, c)) for c in range(1, max_col + 1))]
        if not nonempty_rows:
            return None
        if ws.sheet_state != "visible":
            warnings.append(f'Il foglio "{name}" è nascosto ({ws.sheet_state}): contenuto comunque estratto.')

        builder.heading(name, 1, sheet=name)
        header_row = self._detect_header(grid, nonempty_rows, max_col)
        headers = self._headers(grid, header_row, max_col)

        # Title / preamble rows above the header.
        for r in [r for r in nonempty_rows if header_row and r < header_row]:
            text = " ".join(grid[(r, c)] for c in range(1, max_col + 1) if grid.get((r, c)))
            builder.block(BlockType.PARAGRAPH, text, sheet=name, row_start=r, row_end=r,
                          cell_range=self._range(grid, r, max_col))

        data_rows = [r for r in nonempty_rows if not header_row or r > header_row]
        count = 0
        for r in data_rows:
            cells: dict[str, str] = {}
            refs: dict[str, str] = {}
            for c in range(1, max_col + 1):
                value = grid.get((r, c))
                if not value:
                    continue
                key = headers[c - 1]
                cells[key] = value
                refs[key] = f"{get_column_letter(c)}{r}"
            text = " | ".join(f"{k}: {v}" for k, v in cells.items())
            block = builder.block(
                BlockType.SHEET_ROW,
                text,
                attrs={"cells": cells, "cell_refs": refs},
                sheet=name,
                row_start=r,
                row_end=r,
                cell_range=self._range(grid, r, max_col),
            )
            if block:
                count += 1

        return SheetInfo(
            name=name,
            state=ws.sheet_state,
            header_row=header_row,
            headers=headers if header_row else [],
            first_data_row=data_rows[0] if data_rows else None,
            last_row=data_rows[-1] if data_rows else None,
            data_row_count=count,
            dimensions=ws.dimensions,
        )

    @staticmethod
    def _read_grid(ws: Worksheet, max_row: int, max_col: int) -> tuple[dict[tuple[int, int], str], list[str]]:
        grid: dict[tuple[int, int], str] = {}
        errors: list[str] = []
        for row in ws.iter_rows(min_row=1, max_row=max_row, max_col=max_col):
            for cell in row:
                if cell.value is None:
                    continue
                if cell.data_type == "e" or (isinstance(cell.value, str) and cell.value.startswith("#")
                                             and cell.value.rstrip("!?/0").upper() in
                                             {"#VALUE", "#REF", "#N/A", "#DIV", "#NAME", "#NULL", "#NUM"}):
                    errors.append(cell.coordinate)
                    continue
                text = cell_to_str(cell.value)
                if text:
                    grid[(cell.row, cell.column)] = text
        # Expand merged ranges so every covered cell carries the value.
        for rng in ws.merged_cells.ranges:
            value = grid.get((rng.min_row, rng.min_col))
            if not value:
                continue
            for r in range(rng.min_row, min(rng.max_row, max_row) + 1):
                for c in range(rng.min_col, min(rng.max_col, max_col) + 1):
                    grid[(r, c)] = value
        return grid, errors

    @staticmethod
    def _detect_header(grid: dict[tuple[int, int], str], rows: list[int], max_col: int) -> int | None:
        """Row (among the first ones) with the most non-numeric text cells; needs >= 2."""
        best, best_score = None, 1
        for r in rows[:HEADER_SCAN_ROWS]:
            values = [grid.get((r, c), "") for c in range(1, max_col + 1)]
            texts = [v for v in values if v and not v.replace(".", "", 1).replace(",", "", 1).isdigit()]
            if len(texts) > best_score and all(len(v) <= 80 for v in texts):
                best, best_score = r, len(texts)
        return best

    @staticmethod
    def _headers(grid: dict[tuple[int, int], str], header_row: int | None, max_col: int) -> list[str]:
        headers: list[str] = []
        seen: dict[str, int] = {}
        for c in range(1, max_col + 1):
            raw = normalize_inline(grid.get((header_row, c), "")) if header_row else ""
            name = raw or f"Colonna {get_column_letter(c)}"
            if name in seen:
                seen[name] += 1
                name = f"{name} ({seen[name]})"
            else:
                seen[name] = 1
            headers.append(name)
        return headers

    @staticmethod
    def _range(grid: dict[tuple[int, int], str], r: int, max_col: int) -> str | None:
        cols = [c for c in range(1, max_col + 1) if grid.get((r, c))]
        if not cols:
            return None
        first, last = f"{get_column_letter(cols[0])}{r}", f"{get_column_letter(cols[-1])}{r}"
        return first if first == last else f"{first}:{last}"
