"""PDF parser based on PyMuPDF.

Pipeline (per document):

1. Read every text line with its font size, bold flag and position.
   Superscript footnote markers and rotated text are dropped.
2. Detect the text layer quality per page. Pages with no text but images
   are "needs OCR". If the document is (almost) entirely without text, or
   the text is garbled (broken font encoding), the result is OCR_REQUIRED
   and NO content is returned: we never pretend to have read it.
3. Remove page furniture: page numbers and headers/footers repeated in the
   top/bottom margins; printed table-of-contents lines (dot leaders).
4. Extract tables (PyMuPDF `find_tables`); text inside a table is emitted
   once, as a table block, never also as loose lines.
5. Order lines top-to-bottom, merge a numbering token with the text on the
   same row ("1.1." + "Contesto organizzativo …"), and group lines into
   paragraphs (vertical gap, font change, numbering/list markers, dedent).
6. Classify paragraphs:
   * multi-level numbering ("1.1", "2.1.3.")            -> heading, level = depth
   * single-level numbering + bold / larger / UPPERCASE -> heading, level 1
   * ALLEGATO / APPENDICE / CAPO … in bold or larger    -> heading, level 0
   * larger font, or short fully-bold line              -> heading, level = last numbered level + 1
   * small font in the lower part of the page           -> footnote
   * numbering / list marker otherwise                  -> list item
   Long numbered headings "1.1.1. GV.OC-04: <descrizione>" are split into
   heading ("1.1.1 GV.OC-04") + paragraph (the description).

Known limits (documented, not hidden): multi-column layouts are read row by
row; heading detection is heuristic when the PDF has no logical structure.
"""

from __future__ import annotations

import logging
import math
import re
import statistics
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path

import pymupdf

from app.core.errors import ParsingError, PasswordProtectedError
from app.services.parsers.base import DocumentBuilder, DocumentParser, ParsedParts, render_table
from app.services.parsers.models import BlockType, ExtractionStatus, PageInfo, SourceFormat, TableData
from app.services.parsers.ocr import NoOCRProvider, OCRProvider
from app.services.parsers.text_utils import (
    furniture_key,
    is_article_heading,
    is_page_number,
    is_structural_heading,
    is_toc_line,
    join_lines,
    list_marker,
    normalize_inline,
    split_numbering,
)

logger = logging.getLogger(__name__)

MIN_PAGE_CHARS = 25  # below this a page is considered to have no text layer
OCR_PAGE_RATIO = 0.5  # >= this share of image-only pages -> whole document OCR_REQUIRED
GARBLED_RATIO = 0.15  # share of replacement/private-use chars -> broken text layer
MARGIN_RATIO = 0.085  # top/bottom band where page numbers / running headers live
FURNITURE_MIN_SHARE = 0.4  # a margin line repeated on >= 40% of pages is furniture
# Letterheads can sit lower (large logos): in this wider band only lines repeated
# VERBATIM on >= 60% of pages are removed (digits not masked, so "Articolo 3" survives).
LETTERHEAD_RATIO = 0.2
LETTERHEAD_MIN_SHARE = 0.6
HEADING_SIZE_RATIO = 1.12
FOOTNOTE_SIZE_RATIO = 0.87
_BOLD_FONT_HINTS = ("bold", "black", "heavy", "semib", "demi")
# "Politica (GV.PO)" - a category name ending with its code in parentheses.
_CATEGORY_TAIL = re.compile(r"\([A-Z]{2}\.[A-Z]{2,3}\)$")
# A heading that starts with a normative identifier followed by ':' '.' or a dash.
_ID_LEAD = re.compile(r"^(?P<id>[A-Z]{2}\.[A-Z]{2,3}-\d{2}|[A-Z]{2,4}-\d{1,3})\s*[:.–-]\s+(?P<body>\S.*)$", re.S)


@dataclass
class _Span:
    text: str
    size: float
    bold: bool


@dataclass
class _Line:
    page: int
    x0: float
    y0: float
    x1: float
    y1: float
    spans: list[_Span]

    @property
    def text(self) -> str:
        return normalize_inline("".join(s.text for s in self.spans))

    @property
    def size(self) -> float:
        weights: Counter[float] = Counter()
        for s in self.spans:
            weights[round(s.size * 2) / 2] += len(s.text.strip())
        return weights.most_common(1)[0][0] if weights else 0.0

    @property
    def bold_all(self) -> bool:
        spans = [s for s in self.spans if s.text.strip()]
        return bool(spans) and all(s.bold for s in spans)

    @property
    def cy(self) -> float:
        return (self.y0 + self.y1) / 2


@dataclass
class _Table:
    page: int
    bbox: tuple[float, float, float, float]
    data: TableData

    @property
    def y0(self) -> float:
        return self.bbox[1]


@dataclass
class _Para:
    lines: list[_Line] = field(default_factory=list)

    @property
    def text(self) -> str:
        return join_lines([ln.text for ln in self.lines])

    @property
    def size(self) -> float:
        weights: Counter[float] = Counter()
        for ln in self.lines:
            weights[ln.size] += len(ln.text)
        return weights.most_common(1)[0][0]

    @property
    def bold_all(self) -> bool:
        return all(ln.bold_all for ln in self.lines)

    @property
    def bbox(self) -> tuple[float, float, float, float]:
        return (
            round(min(ln.x0 for ln in self.lines), 1),
            round(min(ln.y0 for ln in self.lines), 1),
            round(max(ln.x1 for ln in self.lines), 1),
            round(max(ln.y1 for ln in self.lines), 1),
        )


def _is_bold(span: dict) -> bool:
    return bool(span["flags"] & 16) or any(h in span["font"].lower() for h in _BOLD_FONT_HINTS)


def _garbled_ratio(text: str) -> float:
    chars = [c for c in text if not c.isspace()]
    if not chars:
        return 0.0
    bad = sum(1 for c in chars if c == "�" or "" <= c <= "" or ord(c) < 32)
    return bad / len(chars)


class PdfParser(DocumentParser):
    name = "pdf-pymupdf"
    # 1.0.1: bare "Appendice"/"Allegato" titles recognised as structural headings
    # 1.0.2: "<long category name> (XX.YY): <text>" split at the colon wherever it falls
    version = "1.0.2"
    format = SourceFormat.PDF
    extensions = (".pdf",)

    def __init__(self, ocr: OCRProvider | None = None, detect_tables: bool = True) -> None:
        self.ocr = ocr or NoOCRProvider()
        self.detect_tables = detect_tables

    @staticmethod
    def library_version() -> str | None:
        return pymupdf.VersionBind

    # ------------------------------------------------------------------ parse
    def parse(self, path: Path) -> ParsedParts:
        try:
            doc = pymupdf.open(path)
        except Exception as exc:
            raise ParsingError(f"PDF non leggibile o danneggiato: {exc}") from exc
        try:
            return self._parse_doc(doc)
        finally:
            doc.close()

    def _parse_doc(self, doc: pymupdf.Document) -> ParsedParts:
        if doc.needs_pass:
            raise PasswordProtectedError(
                "Il PDF è protetto da password. Rimuovere la protezione e ricaricarlo."
            )
        warnings: list[str] = []
        meta = doc.metadata or {}
        parts = ParsedParts(
            blocks=[],
            sections=[],
            page_count=doc.page_count,
            title=(meta.get("title") or "").strip() or None,
            author=(meta.get("author") or "").strip() or None,
            created=meta.get("creationDate") or None,
            modified=meta.get("modDate") or None,
        )
        if doc.is_encrypted:
            warnings.append("PDF con restrizioni d'uso (senza password di apertura): testo estratto in lettura.")
        if doc.page_count == 0:
            raise ParsingError("Il PDF non contiene pagine.")

        # 1-2. Lines + text-layer quality --------------------------------------
        pages: list[PageInfo] = []
        page_lines: list[list[_Line]] = []
        page_heights: list[float] = []
        all_text: list[str] = []
        for pno, page in enumerate(doc, start=1):
            raw = page.get_text("text")
            all_text.append(raw)
            chars = len(raw.strip())
            images = len(page.get_images(full=False))
            has_text = chars >= MIN_PAGE_CHARS
            pages.append(
                PageInfo(
                    number=pno,
                    char_count=chars,
                    image_count=images,
                    has_text=has_text,
                    needs_ocr=not has_text and images > 0,
                )
            )
            page_lines.append(self._read_lines(page, pno))
            page_heights.append(page.rect.height)
        parts.pages = pages

        status = self._text_layer_status(pages, "".join(all_text), warnings)
        if status is ExtractionStatus.OCR_REQUIRED:
            parts.status = status
            parts.warnings = warnings
            return parts
        parts.status = status

        # 3. Furniture + TOC ------------------------------------------------------
        furniture = self._furniture_keys(page_lines, page_heights)
        removed_furniture = removed_toc = 0
        for idx, lines in enumerate(page_lines):
            h = page_heights[idx]
            kept: list[_Line] = []
            toc_count = 0
            for ln in lines:
                txt = ln.text
                in_margin = ln.y1 < h * MARGIN_RATIO or ln.y0 > h * (1 - MARGIN_RATIO)
                in_band = ln.y1 < h * LETTERHEAD_RATIO or ln.y0 > h * (1 - LETTERHEAD_RATIO)
                if (in_margin and (is_page_number(txt) or furniture_key(txt) in furniture)) or (
                    in_band and ("=" + txt.casefold()) in furniture
                ):
                    removed_furniture += 1
                    continue
                if sum(ch.isalnum() for ch in txt) == 0:  # decorative glyphs (bullets, rules, ⬤)
                    continue
                if is_toc_line(txt):
                    toc_count += 1
                    continue
                kept.append(ln)
            if toc_count >= 4:
                pages[idx].is_toc = True
                # Drop the TOC title too ("INDICE", "Sommario").
                kept = [ln for ln in kept if ln.text.casefold() not in {"indice", "sommario", "contents"}]
            removed_toc += toc_count
            page_lines[idx] = kept
        if removed_toc:
            toc_pages = [p.number for p in pages if p.is_toc]
            warnings.append(f"Indice stampato escluso dal contenuto (pagine {', '.join(map(str, toc_pages))}).")
        parts.extra["removed_furniture_lines"] = removed_furniture
        parts.extra["removed_toc_lines"] = removed_toc

        body_size = self._body_size(page_lines)
        line_gap = self._line_gaps(page_lines)
        parts.extra["body_font_size"] = body_size

        # 4-6. Tables, paragraphs, classification -----------------------------------
        builder = DocumentBuilder(SourceFormat.PDF)
        last_numbered_depth = 0
        n_tables = 0
        cover_title: tuple[float, str] | None = None

        for idx, page in enumerate(doc):
            pno = idx + 1
            if pages[idx].needs_ocr:
                continue
            tables = self._find_tables(page, pno, warnings) if self.detect_tables else []
            lines = [ln for ln in page_lines[idx] if not any(self._inside(ln, t.bbox) for t in tables)]
            items: list[_Line | _Table] = [*self._merge_rows(lines), *tables]
            items.sort(key=lambda it: (round(it.y0, 0), it.bbox[0] if isinstance(it, _Table) else it.x0))

            para: _Para | None = None
            paras_and_tables: list[_Para | _Table] = []
            for it in items:
                if isinstance(it, _Table):
                    if para:
                        paras_and_tables.append(para)
                        para = None
                    paras_and_tables.append(it)
                    continue
                if para and self._continues(para, it, line_gap):
                    para.lines.append(it)
                else:
                    if para:
                        paras_and_tables.append(para)
                    para = _Para([it])
            if para:
                paras_and_tables.append(para)

            h = page_heights[idx]
            for item in paras_and_tables:
                if isinstance(item, _Table):
                    n_tables += 1
                    builder.block(
                        BlockType.TABLE,
                        render_table(item.data),
                        table=item.data,
                        attrs={"table_number": n_tables},
                        page=pno,
                        bbox=item.bbox,
                        table_index=n_tables,
                    )
                    continue
                last_numbered_depth, title = self._emit_paragraph(
                    builder, item, pno, h, body_size, last_numbered_depth
                )
                if title and pno == 1 and (cover_title is None or title[0] > cover_title[0]):
                    cover_title = title

        if not parts.title and cover_title:
            parts.title = cover_title[1]
        parts.blocks, parts.sections = builder.blocks, builder.sections
        parts.warnings = warnings
        if not parts.blocks:
            parts.warnings.append("Nessun contenuto testuale estratto dal PDF.")
        return parts

    # ------------------------------------------------------------ extraction
    @staticmethod
    def _read_lines(page: pymupdf.Page, pno: int) -> list[_Line]:
        lines: list[_Line] = []
        data = page.get_text("dict", sort=True)
        for block in data.get("blocks", []):
            if block.get("type") != 0:
                continue
            for line in block.get("lines", []):
                dx, dy = line.get("dir", (1.0, 0.0))
                if abs(dy) > 0.1 or dx < 0:  # rotated / vertical text (margins, stamps)
                    continue
                spans: list[_Span] = []
                sizes = [s["size"] for s in line["spans"] if s["text"].strip()]
                max_size = max(sizes, default=0)
                for s in line["spans"]:
                    t = s["text"]
                    if not t:
                        continue
                    # Superscript footnote markers ("compreso¹") are dropped.
                    if (s["flags"] & 1 or s["size"] < max_size * 0.75) and t.strip().isdigit() and len(t.strip()) <= 3:
                        continue
                    spans.append(_Span(t, s["size"], _is_bold(s)))
                if not "".join(s.text for s in spans).strip():
                    continue
                x0, y0, x1, y1 = line["bbox"]
                lines.append(_Line(pno, x0, y0, x1, y1, spans))
        return lines

    @staticmethod
    def _text_layer_status(pages: list[PageInfo], text: str, warnings: list[str]) -> ExtractionStatus:
        n = len(pages)
        text_pages = [p for p in pages if p.has_text]
        ocr_pages = [p.number for p in pages if p.needs_ocr]
        if not text_pages:
            warnings.append(
                "Il PDF non contiene testo estraibile (probabilmente scansionato): è necessario l'OCR."
            )
            return ExtractionStatus.OCR_REQUIRED
        if _garbled_ratio(text) > GARBLED_RATIO:
            warnings.append(
                "Il testo del PDF non è decodificabile (codifica dei font non standard): è necessario l'OCR."
            )
            return ExtractionStatus.OCR_REQUIRED
        if len(ocr_pages) / n >= OCR_PAGE_RATIO:
            warnings.append(
                f"{len(ocr_pages)} pagine su {n} sono prive di testo (scansioni): è necessario l'OCR."
            )
            return ExtractionStatus.OCR_REQUIRED
        if ocr_pages:
            warnings.append(
                "Pagine prive di testo (probabilmente scansionate), NON analizzate: "
                + ", ".join(map(str, ocr_pages))
            )
            return ExtractionStatus.PARTIAL
        return ExtractionStatus.OK

    @staticmethod
    def _furniture_keys(page_lines: list[list[_Line]], heights: list[float]) -> set[str]:
        n = len(page_lines)
        if n < 2:
            return set()
        masked: dict[str, set[int]] = defaultdict(set)
        verbatim: dict[str, set[int]] = defaultdict(set)
        for idx, lines in enumerate(page_lines):
            h = heights[idx]
            for ln in lines:
                if ln.y1 < h * MARGIN_RATIO or ln.y0 > h * (1 - MARGIN_RATIO):
                    masked[furniture_key(ln.text)].add(idx)
                if ln.y1 < h * LETTERHEAD_RATIO or ln.y0 > h * (1 - LETTERHEAD_RATIO):
                    verbatim["=" + ln.text.casefold()].add(idx)
        keys = {k for k, p in masked.items() if len(p) >= max(2, math.ceil(n * FURNITURE_MIN_SHARE))}
        if n >= 3:
            keys |= {k for k, p in verbatim.items() if len(p) >= math.ceil(n * LETTERHEAD_MIN_SHARE)}
        return keys

    @staticmethod
    def _body_size(page_lines: list[list[_Line]]) -> float:
        weights: Counter[float] = Counter()
        for lines in page_lines:
            for ln in lines:
                weights[ln.size] += len(ln.text)
        return weights.most_common(1)[0][0] if weights else 10.0

    @staticmethod
    def _line_gaps(page_lines: list[list[_Line]]) -> dict[float, float]:
        """Typical baseline-to-baseline distance for each font size."""
        gaps: dict[float, list[float]] = defaultdict(list)
        for lines in page_lines:
            ordered = sorted(lines, key=lambda ln: ln.y0)
            for a, b in zip(ordered, ordered[1:], strict=False):
                dy = b.y0 - a.y0
                if a.size == b.size and 0.5 < dy < a.size * 3:
                    gaps[a.size].append(dy)
        return {size: statistics.median(v) for size, v in gaps.items() if v}

    def _find_tables(self, page: pymupdf.Page, pno: int, warnings: list[str]) -> list[_Table]:
        try:
            found = page.find_tables()
        except Exception as exc:  # table detection is best-effort
            logger.warning("Table detection failed on page %d: %s", pno, exc)
            warnings.append(f"Rilevamento tabelle non riuscito a pagina {pno}: testo estratto come paragrafi.")
            return []
        tables: list[_Table] = []
        for t in found.tables:
            rows = [[normalize_inline(c or "") for c in row] for row in t.extract()]
            rows = [r for r in rows if any(r)]
            if len(rows) < 2 or max(len(r) for r in rows) < 2:
                continue
            # Layout boxes detected as tables: every row has a single non-empty cell.
            if all(sum(1 for c in r if c) <= 1 for r in rows):
                continue
            header, body = rows[0], rows[1:]
            tables.append(_Table(pno, tuple(round(v, 1) for v in t.bbox), TableData(header=header, rows=body)))
        return tables

    @staticmethod
    def _inside(ln: _Line, bbox: tuple[float, float, float, float]) -> bool:
        x0, y0, x1, y1 = bbox
        cx = (ln.x0 + ln.x1) / 2
        return x0 - 2 <= cx <= x1 + 2 and y0 - 2 <= ln.cy <= y1 + 2

    @staticmethod
    def _merge_rows(lines: list[_Line]) -> list[_Line]:
        """Merge a numbering/list token with the text printed on the same row."""
        ordered = sorted(lines, key=lambda ln: (ln.y0, ln.x0))
        out: list[_Line] = []
        for ln in ordered:
            prev = out[-1] if out else None
            if (
                prev
                and abs(prev.cy - ln.cy) < min(prev.y1 - prev.y0, ln.y1 - ln.y0) * 0.5
                and ln.x0 >= prev.x1 - 1
                and len(prev.text) <= 8
                and (split_numbering(prev.text)[0] or list_marker(prev.text + " x"))
            ):
                out[-1] = _Line(
                    prev.page, prev.x0, min(prev.y0, ln.y0), ln.x1, max(prev.y1, ln.y1),
                    [*prev.spans, _Span(" ", ln.size, False), *ln.spans],
                )
            else:
                out.append(ln)
        return out

    @staticmethod
    def _continues(para: _Para, ln: _Line, gaps: dict[float, float]) -> bool:
        prev = para.lines[-1]
        dy = ln.y0 - prev.y0
        if dy <= 0.5:  # same row, different column
            return False
        if abs(ln.size - prev.size) > 0.6:
            return False
        typical = gaps.get(prev.size, prev.size * 1.25)
        if dy > max(typical * 1.28, prev.size * 1.05):
            return False
        text = ln.text
        if split_numbering(text)[0] or list_marker(text):
            return False
        if prev.bold_all != ln.bold_all and (prev.bold_all or len(text) < 120):
            return False
        return ln.x0 >= min(x.x0 for x in para.lines) - 8

    # ---------------------------------------------------------- classification
    def _emit_paragraph(
        self,
        builder: DocumentBuilder,
        para: _Para,
        pno: int,
        page_height: float,
        body: float,
        last_depth: int,
    ) -> tuple[int, tuple[float, str] | None]:
        text = para.text
        size = para.size
        bold = para.bold_all
        first_bold = para.lines[0].spans and next(
            (s.bold for s in para.lines[0].spans if s.text.strip() and not split_numbering(s.text)[0]),
            False,
        )
        big = size >= body * HEADING_SIZE_RATIO
        loc = {"page": pno, "bbox": para.bbox}
        attrs = {"font_size": size, "bold": bold}
        title_candidate = (size, text) if (big or bold) and len(text) < 200 else None

        if size <= body * FOOTNOTE_SIZE_RATIO and para.lines[0].y0 > page_height * 0.55:
            builder.block(BlockType.FOOTNOTE, text, attrs=attrs, **loc)
            return last_depth, None

        if sum(ch.isalnum() for ch in text) < 2:  # stray numbers / glyphs from graphic layouts
            return last_depth, None
        last = builder.blocks[-1] if builder.blocks else None
        if (
            text.startswith("(") and text.endswith(")") and len(text) < 160
            and last is not None and last.type is BlockType.HEADING and is_article_heading(last.text)
            and last.location.page == pno
        ):
            builder.extend_last_heading(text)  # "Articolo 2" + "(Adozione delle specifiche di base)"
            return last_depth, None

        number, depth, rest = split_numbering(text)
        heading_level: int | None = None
        if number and depth and depth >= 2 and rest and (big or first_bold or len(text) <= 300):
            heading_level = depth
        elif number and depth == 1 and rest and (big or first_bold or rest.isupper()) and len(text) <= 200:
            heading_level = 1
        elif not number and is_structural_heading(text) and (big or bold):
            heading_level = 0
        elif not number and (
            (big and len(text) <= 200) or (bold and len(text) <= 150 and not text.endswith((".", ";", ",")))
        ):
            heading_level = last_depth + 1
        elif not number and is_article_heading(text) and bold:
            heading_level = last_depth + 1

        if heading_level is None:
            marker = number if number else list_marker(text)
            if number and depth == 1:
                marker = f"{number}."
            btype = BlockType.LIST_ITEM if marker else BlockType.PARAGRAPH
            builder.block(btype, text, number=marker, attrs=attrs, **loc)
            return last_depth, title_candidate

        title, body_text = (rest if number else text), None
        m = _ID_LEAD.match(title)
        colon = title.find(": ")
        if m:  # "GV.OC-04: <descrizione>" or "ID.RA-01. <descrizione>" (both occur in ACN texts)
            title, body_text = m.group("id"), m.group("body")
        elif 0 < colon and (_CATEGORY_TAIL.search(title[:colon]) or (colon <= 60 and len(title) > 80)):
            # "Contesto organizzativo (GV.OC): <testo>" 
            title, body_text = title[:colon], title[colon + 2 :]
        builder.heading(title, heading_level, number=number, attrs=attrs, **loc)
        if body_text:
            builder.block(BlockType.PARAGRAPH, body_text, attrs={**attrs, "heading_body": True}, **loc)
        if number:
            last_depth = heading_level
        elif heading_level == 0:
            last_depth = 0  # a new Allegato/Appendice restarts the hierarchy
        return last_depth, title_candidate
