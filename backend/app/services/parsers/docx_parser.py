"""DOCX parser based on python-docx (read-only XML access; nothing is executed).

* Body elements are walked in document order, so paragraphs and tables keep
  their relative position.
* Headings come from paragraph styles ("Heading N", "Titolo N", localised
  names) or from the paragraph outline level. If the document uses no heading
  styles at all, short fully-bold paragraphs are used as a fallback.
* Text is read from the runs XML so that text inside tracked insertions and
  hyperlinks is kept, while tracked deletions are excluded.
* Automatic list/heading numbering is not rendered by Word into the text and
  is NOT reconstructed (it would be a guess); numbering typed in the text is kept.
* Locations: section breadcrumb, progressive paragraph index (1-based, over
  all body paragraphs), paragraph index within the section, table index.
"""

from __future__ import annotations

import re
from importlib.metadata import version as pkg_version
from pathlib import Path

import docx
from docx.document import Document as DocxDocument
from docx.oxml.ns import qn
from docx.table import Table
from docx.text.paragraph import Paragraph

from app.core.errors import ParsingError
from app.services.parsers.base import DocumentBuilder, DocumentParser, ParsedParts, render_table
from app.services.parsers.models import BlockType, SourceFormat, TableData
from app.services.parsers.text_utils import list_marker, normalize_inline, normalize_text, split_numbering

_HEADING_STYLE = re.compile(r"^(?:heading|titolo|intestazione|überschrift|titre)\s*(\d)$", re.I)
_TITLE_STYLE = re.compile(r"^(?:title|titolo documento|titolo)$", re.I)
_TOC_STYLE = re.compile(r"^(?:toc|sommario|indice)\s*\d*", re.I)
_LIST_STYLE = re.compile(r"list|elenco", re.I)
_TEXT_TAGS = {qn("w:t"): None, qn("w:tab"): "\t", qn("w:br"): "\n", qn("w:cr"): "\n"}


def _para_text(p_el) -> str:  # type: ignore[no-untyped-def]
    """Text of a <w:p>, including insertions/hyperlinks, excluding deletions."""
    out: list[str] = []
    for r in p_el.iter(qn("w:r")):
        if any(anc.tag == qn("w:del") for anc in r.iterancestors()):
            continue
        for child in r:
            if child.tag in _TEXT_TAGS:
                rep = _TEXT_TAGS[child.tag]
                out.append(child.text or "" if rep is None else rep)
    return "".join(out)


def _style_name(p: Paragraph) -> str:
    try:
        return p.style.name if p.style is not None else ""
    except (KeyError, ValueError):
        return ""


def _outline_level(p: Paragraph) -> int | None:
    ppr = p._p.pPr
    if ppr is None:
        return None
    lvl = ppr.find(qn("w:outlineLvl"))
    if lvl is None:
        return None
    try:
        val = int(lvl.get(qn("w:val")))
    except (TypeError, ValueError):
        return None
    return val + 1 if val < 9 else None  # 9 = body text


def _is_numbered(p: Paragraph) -> bool:
    ppr = p._p.pPr
    return ppr is not None and ppr.find(qn("w:numPr")) is not None


def _all_bold(p: Paragraph) -> bool:
    runs = [r for r in p.runs if r.text.strip()]
    if not runs:
        return False
    style_bold = bool(p.style is not None and p.style.font is not None and p.style.font.bold)
    return all(r.bold or (r.bold is None and style_bold) for r in runs)


class DocxParser(DocumentParser):
    name = "docx-python-docx"
    version = "1.0.0"
    format = SourceFormat.DOCX
    extensions = (".docx",)

    @staticmethod
    def library_version() -> str | None:
        return pkg_version("python-docx")

    def parse(self, path: Path) -> ParsedParts:
        try:
            document = docx.Document(str(path))
        except Exception as exc:
            raise ParsingError(f"DOCX non leggibile o danneggiato: {exc}") from exc

        warnings: list[str] = []
        body = document.element.body
        if body.find(".//" + qn("w:ins")) is not None or body.find(".//" + qn("w:del")) is not None:
            warnings.append(
                "Il documento contiene revisioni non accettate: incluso il testo inserito, escluso quello eliminato."
            )

        elements = list(self._iter_body(document))
        uses_styles = any(
            isinstance(el, Paragraph) and self._heading_level(el) is not None for el in elements
        )
        if not uses_styles:
            warnings.append(
                "Nessuno stile di titolo nel documento: sezioni dedotte da paragrafi brevi in grassetto."
            )

        builder = DocumentBuilder(SourceFormat.DOCX)
        paragraph_index = 0
        table_index = 0
        toc_skipped = 0
        for el in elements:
            if isinstance(el, Table):
                table_index += 1
                data = self._table_data(el)
                if data.rows or data.header:
                    builder.block(
                        BlockType.TABLE,
                        render_table(data),
                        table=data,
                        table_index=table_index,
                    )
                continue

            text = normalize_text(_para_text(el._p))
            if not text:
                continue
            style = _style_name(el)
            if _TOC_STYLE.match(style):
                toc_skipped += 1
                continue
            paragraph_index += 1
            attrs = {"style": style} if style else {}
            level = self._heading_level(el)
            if level is None and not uses_styles and self._looks_like_heading(el, text):
                num, depth, _ = split_numbering(text)
                level = depth or (builder.current_level + 1 if builder.current_level else 1)
            if level is not None:
                number, _, rest = split_numbering(text)
                builder.heading(
                    normalize_inline(rest if number else text),
                    level,
                    number=number,
                    attrs=attrs,
                    paragraph_index=paragraph_index,
                )
                continue

            marker = list_marker(text)
            is_list = bool(marker) or _is_numbered(el) or bool(_LIST_STYLE.search(style))
            builder.block(
                BlockType.LIST_ITEM if is_list else BlockType.PARAGRAPH,
                text,
                number=marker,
                attrs={**attrs, **({"auto_numbered": True} if _is_numbered(el) else {})},
                paragraph_index=paragraph_index,
            )

        if toc_skipped:
            warnings.append(f"Sommario automatico escluso dal contenuto ({toc_skipped} voci).")

        props = document.core_properties
        return ParsedParts(
            blocks=builder.blocks,
            sections=builder.sections,
            warnings=warnings,
            title=(props.title or "").strip() or None,
            author=(props.author or "").strip() or None,
            created=props.created.isoformat() if props.created else None,
            modified=props.modified.isoformat() if props.modified else None,
            extra={"paragraph_count": paragraph_index, "table_count": table_index},
        )

    # ----------------------------------------------------------------- helpers
    @staticmethod
    def _iter_body(document: DocxDocument):  # type: ignore[no-untyped-def]
        """Yield Paragraph / Table objects in document order (incl. content controls)."""

        def walk(parent_el):  # type: ignore[no-untyped-def]
            for child in parent_el.iterchildren():
                if child.tag == qn("w:p"):
                    yield Paragraph(child, document)
                elif child.tag == qn("w:tbl"):
                    yield Table(child, document)
                elif child.tag == qn("w:sdt"):
                    content = child.find(qn("w:sdtContent"))
                    if content is not None:
                        yield from walk(content)

        yield from walk(document.element.body)

    @staticmethod
    def _heading_level(p: Paragraph) -> int | None:
        style = _style_name(p)
        m = _HEADING_STYLE.match(style.strip())
        if m:
            return int(m.group(1))
        if _TITLE_STYLE.match(style.strip()):
            return 0
        return _outline_level(p)

    @staticmethod
    def _looks_like_heading(p: Paragraph, text: str) -> bool:
        return len(text) <= 120 and "\n" not in text and not text.endswith((".", ";", ",", ":")) and _all_bold(p)

    @staticmethod
    def _table_data(table: Table) -> TableData:
        rows: list[list[str]] = []
        for row in table.rows:
            cells: list[str] = []
            seen: set[int] = set()
            for cell in row.cells:
                key = id(cell._tc)
                if key in seen:  # horizontally merged cell repeated by python-docx
                    continue
                seen.add(key)
                text = " ".join(normalize_inline(_para_text(p._p)) for p in cell.paragraphs).strip()
                nested = [normalize_inline(render_table(DocxParser._table_data(t))) for t in cell.tables]
                cells.append(" ".join([text, *nested]).strip())
            rows.append(cells)
        rows = [r for r in rows if any(r)]
        if len(rows) >= 2:
            return TableData(header=rows[0], rows=rows[1:])
        return TableData(header=None, rows=rows)
