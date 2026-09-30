"""Plain-text and Markdown parsers (native, no external dependency).

Locations are 1-based line ranges plus the section breadcrumb.

TXT: paragraphs are separated by blank lines; list items start a new block;
a short line with multi-level numbering ("4.2 Controllo accessi") or a short
all-uppercase line is treated as a heading.

Markdown: ATX (#) and setext (===, ---) headings, lists, block quotes,
fenced code blocks (kept verbatim), pipe tables (-> table blocks) and YAML
front matter (-> metadata, not content).
"""

from __future__ import annotations

import re
from pathlib import Path

from app.core.errors import ParsingError
from app.services.parsers.base import DocumentBuilder, DocumentParser, ParsedParts, render_table
from app.services.parsers.models import BlockType, SourceFormat, TableData
from app.services.parsers.text_utils import join_lines, list_marker, normalize_inline, split_numbering

MAX_TEXT_BYTES = 50 * 1024 * 1024


def read_text(path: Path) -> tuple[str, str, list[str]]:
    """Decode a text file. Returns (text, encoding, warnings)."""
    raw = path.read_bytes()
    if len(raw) > MAX_TEXT_BYTES:
        raise ParsingError("File di testo troppo grande.")
    if b"\x00" in raw:
        # UTF-16 files contain NULs; anything else with NULs is binary.
        if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
            return raw.decode("utf-16"), "utf-16", []
        raise ParsingError("Il file contiene dati binari e non è un file di testo.")
    for enc in ("utf-8-sig",):
        try:
            return raw.decode(enc), "utf-8", []
        except UnicodeDecodeError:
            pass
    return (
        raw.decode("cp1252", errors="replace"),
        "cp1252",
        ["Il file non è in UTF-8: decodificato come Windows-1252; verificare i caratteri accentati."],
    )


def _is_txt_heading(line: str, next_blank: bool) -> tuple[bool, str | None, int]:
    text = line.strip()
    if not text or len(text) > 100 or text.endswith((".", ";", ",", ":")):
        return False, None, 0
    number, depth, rest = split_numbering(text)
    if number and depth and depth >= 2 and rest:
        return True, number, depth
    letters = [c for c in text if c.isalpha()]
    if len(letters) >= 3 and text.upper() == text and next_blank:
        return True, None, 0
    return False, None, 0


class TxtParser(DocumentParser):
    name = "txt-native"
    version = "1.0.0"
    format = SourceFormat.TXT
    extensions = (".txt",)

    def parse(self, path: Path) -> ParsedParts:
        text, encoding, warnings = read_text(path)
        lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
        builder = DocumentBuilder(SourceFormat.TXT)

        buf: list[str] = []
        start = 0

        def flush(end: int) -> None:
            nonlocal buf
            if buf:
                content = join_lines(buf)
                marker = list_marker(content)
                builder.block(
                    BlockType.LIST_ITEM if marker else BlockType.PARAGRAPH,
                    content,
                    number=marker,
                    line_start=start,
                    line_end=end,
                )
            buf = []

        for i, line in enumerate(lines, start=1):
            stripped = line.strip()
            if not stripped:
                flush(i - 1)
                continue
            next_blank = i >= len(lines) or not lines[i].strip()
            is_heading, number, depth = _is_txt_heading(stripped, next_blank)
            if is_heading and not buf:
                level = depth or (builder.current_level + 1 if builder.current_level else 1)
                title = split_numbering(stripped)[2] if number else stripped
                builder.heading(normalize_inline(title), level, number=number, line_start=i, line_end=i)
                continue
            if buf and list_marker(stripped):
                flush(i - 1)
            if not buf:
                start = i
            buf.append(stripped)
        flush(len(lines))
        return ParsedParts(blocks=builder.blocks, sections=builder.sections, warnings=warnings, encoding=encoding)


_ATX = re.compile(r"^(#{1,6})\s+(.*?)\s*#*\s*$")
_SETEXT = re.compile(r"^(=+|-+)\s*$")
_FENCE = re.compile(r"^(```|~~~)")
_TABLE_SEP = re.compile(r"^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*$")
_MD_LIST = re.compile(r"^\s*(?:[-*+]|\d{1,3}[.)])\s+")
_LINK = re.compile(r"!\[([^\]]*)\]\([^)]*\)|\[([^\]]+)\]\(([^)]*)\)")
_EMPHASIS = re.compile(r"(\*\*|__|\*|_|`)(?=\S)(.+?)(?<=\S)\1")


def _inline_md(text: str) -> str:
    """Strip inline markup, keep the words (links -> 'text (url)', images -> alt text)."""
    text = _LINK.sub(lambda m: m.group(1) if m.group(1) is not None else f"{m.group(2)} ({m.group(3)})", text)
    for _ in range(2):
        text = _EMPHASIS.sub(r"\2", text)
    return text


def _split_row(line: str) -> list[str]:
    s = line.strip()
    if s.startswith("|"):
        s = s[1:]
    if s.endswith("|"):
        s = s[:-1]
    return [normalize_inline(_inline_md(c)) for c in re.split(r"(?<!\\)\|", s)]


class MarkdownParser(DocumentParser):
    name = "markdown-native"
    version = "1.0.0"
    format = SourceFormat.MD
    extensions = (".md", ".markdown")

    def parse(self, path: Path) -> ParsedParts:
        text, encoding, warnings = read_text(path)
        lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
        builder = DocumentBuilder(SourceFormat.MD)
        front: dict[str, str] = {}

        i = 0
        n = len(lines)
        # YAML front matter (simple key: value pairs only).
        if n and lines[0].strip() == "---":
            for j in range(1, n):
                if lines[j].strip() in ("---", "..."):
                    for fm in lines[1:j]:
                        if ":" in fm:
                            k, v = fm.split(":", 1)
                            front[k.strip()] = v.strip().strip("\"'")
                    i = j + 1
                    break

        buf: list[str] = []
        buf_start = 0
        buf_is_list = False

        def flush(end: int) -> None:
            nonlocal buf, buf_is_list
            if buf:
                content = _inline_md(join_lines(buf))
                marker = list_marker(content) if buf_is_list else None
                builder.block(
                    BlockType.LIST_ITEM if buf_is_list else BlockType.PARAGRAPH,
                    content,
                    number=marker,
                    line_start=buf_start,
                    line_end=end,
                )
            buf, buf_is_list = [], False

        while i < n:
            ln = i + 1  # 1-based line number
            line = lines[i]
            stripped = line.strip()

            if not stripped:
                flush(ln - 1)
                i += 1
                continue

            if _FENCE.match(stripped):
                flush(ln - 1)
                fence = stripped[:3]
                j = i + 1
                while j < n and not lines[j].strip().startswith(fence):
                    j += 1
                code = "\n".join(lines[i + 1 : j])
                builder.block(BlockType.PARAGRAPH, code, attrs={"code": True, "lang": stripped[3:].strip()},
                              line_start=ln, line_end=min(j + 1, n))
                i = j + 1
                continue

            m = _ATX.match(stripped)
            if m:
                flush(ln - 1)
                self._heading(builder, m.group(2), len(m.group(1)), ln, ln)
                i += 1
                continue

            if buf and not buf_is_list and len(buf) == 1 and _SETEXT.match(stripped):
                level = 1 if stripped.startswith("=") else 2
                title = buf[0]
                buf = []
                self._heading(builder, title, level, buf_start, ln)
                i += 1
                continue

            if "|" in stripped and i + 1 < n and _TABLE_SEP.match(lines[i + 1]) and not buf:
                header = _split_row(stripped)
                rows: list[list[str]] = []
                j = i + 2
                while j < n and "|" in lines[j] and lines[j].strip():
                    rows.append(_split_row(lines[j]))
                    j += 1
                data = TableData(header=header, rows=rows)
                builder.block(BlockType.TABLE, render_table(data), table=data, line_start=ln, line_end=j)
                i = j
                continue

            if stripped.startswith(">"):
                stripped = stripped.lstrip("> ").strip()

            if _MD_LIST.match(line):
                flush(ln - 1)
                buf, buf_start, buf_is_list = [stripped], ln, True
                i += 1
                continue

            if not buf:
                buf_start = ln
            buf.append(stripped)
            i += 1
        flush(n)

        return ParsedParts(
            blocks=builder.blocks,
            sections=builder.sections,
            warnings=warnings,
            encoding=encoding,
            title=front.get("title"),
            author=front.get("author"),
            extra={"front_matter": front} if front else {},
        )

    @staticmethod
    def _heading(builder: DocumentBuilder, raw: str, level: int, start: int, end: int) -> None:
        text = normalize_inline(_inline_md(raw))
        number, _, rest = split_numbering(text)
        builder.heading(rest if number and rest else text, level, number=number if rest else None,
                        line_start=start, line_end=end)
