"""Structure-aware chunking (spec §11, §12).

Input: the normalised `DocumentContent` of a parsed version. Output: ordered
`Chunk`s whose boundaries follow the document structure:

1. Units. Blocks are grouped by section (PDF/DOCX/TXT/MD). For spreadsheets,
   rows of a sheet are grouped by their leading identifier (all the points of
   measure GV.OC-04 form one unit); rows without identifier are packed by size.
   Heading blocks are not repeated in the text: they form the breadcrumb.
2. A unit that fits in CHUNK_MAX_TOKENS is ONE chunk, never split.
3. A larger unit is packed into windows of ~CHUNK_TARGET_TOKENS at block
   boundaries, each window starting with ~CHUNK_OVERLAP_TOKENS of trailing
   blocks from the previous one. A single oversized block is split at
   sentence boundaries (text) or between rows (tables) — never mid-row.
4. Every chunk carries a context header (source, version, breadcrumb) that is
   embedded together with the text, plus its citation and provenance
   (block ids, pages / rows / cells).

`requirement_id` is taken ONLY from structure (a section titled with a
measure code, or the code column of a spreadsheet row group), never guessed
from free text. Token counts are estimates (characters / CHARS_PER_TOKEN).
"""

from __future__ import annotations

import hashlib
import math
import re
import uuid
from dataclasses import dataclass, field

from pydantic import BaseModel, Field

from app.services.parsers.models import Block, BlockType, DocumentContent, Location, Section, SourceFormat

# 1.1.0: spreadsheet row groups state the cells shared by all rows once
# 1.2.0: a chunk's own requirement_id is always among its identifiers (it lives in the heading,
#        which is not part of the chunk text) so keyword search by code finds it
CHUNKER_VERSION = "1.2.0"
CHUNK_NAMESPACE = uuid.UUID("5b0c1f6e-8f5a-4c1e-9d0c-6a3f8e2b7c41")

MEASURE_RE = re.compile(r"^[A-Z]{2}\.[A-Z]{2,3}-\d{2}$")  # GV.OC-04
INCIDENT_RE = re.compile(r"^IS-\d{1,2}$")  # IS-1
CODE_RE = re.compile(r"^[A-Z]{2,4}-\d{2,3}$|^[A-Z]{2}\.[A-Z]{2,3}-\d{2}$|^IS-\d{1,2}$")
FAMILY_IN_TITLE_RE = re.compile(r"\(([A-Z]{2}\.[A-Z]{2,3})\)")  # "Politica (GV.PO)"
_SENTENCE_END = re.compile(r"(?<=[.;:!?])\s+(?=\S)")


class Chunk(BaseModel):
    chunk_id: str
    chunk_index: int
    text: str
    context_header: str
    token_estimate: int
    text_sha256: str  # of embed_text: identifies the exact embedded input
    block_ids: list[str]
    citation: str
    section_path: list[str]
    page_start: int | None = None
    page_end: int | None = None
    sheet: str | None = None
    row_start: int | None = None
    row_end: int | None = None
    cell_range: str | None = None
    requirement_id: str | None = None
    requirement_family: str | None = None
    identifiers: list[str] = Field(default_factory=list)
    overlap_blocks: int = 0  # leading blocks repeated from the previous chunk

    @property
    def embed_text(self) -> str:
        return f"{self.context_header}\n\n{self.text}"


@dataclass
class ChunkerConfig:
    target_tokens: int = 750
    overlap_tokens: int = 100
    max_tokens: int = 900
    chars_per_token: float = 3.0


@dataclass
class _Piece:
    text: str
    block: Block
    tokens: int


@dataclass
class _Unit:
    blocks: list[Block] = field(default_factory=list)
    key: str | None = None  # spreadsheet group key


class Chunker:
    def __init__(self, config: ChunkerConfig) -> None:
        if not 0 <= config.overlap_tokens < config.target_tokens <= config.max_tokens:
            raise ValueError("Require 0 <= overlap < target <= max tokens")
        self.cfg = config

    def tokens(self, text: str) -> int:
        return max(1, math.ceil(len(text) / self.cfg.chars_per_token))

    # ------------------------------------------------------------------ API
    def chunk(
        self,
        content: DocumentContent,
        *,
        version_id: str,
        source_title: str,
        source_version: str,
        exclusions: list[str] | None = None,
    ) -> list[Chunk]:
        excluded = {e.casefold() for e in (exclusions or [])}
        sections = {s.id: s for s in content.sections}
        blocks = [b for b in content.blocks if not self._is_excluded(b, excluded)]
        is_sheet = content.metadata.format is SourceFormat.XLSX
        units = self._sheet_units(blocks) if is_sheet else self._section_units(blocks)

        chunks: list[Chunk] = []
        for unit in units:
            body = [b for b in unit.blocks if b.type is not BlockType.HEADING]
            if not body:
                continue  # heading-only unit: its title lives in the children's breadcrumb
            # The context header is embedded with the text: reserve its tokens in the budget.
            reserve = self.tokens(self._header(source_title, source_version, body[0].location.section_path)) + 2
            for window, overlap in self._pack(body, reserve):
                chunks.append(self._make_chunk(
                    window, overlap, len(chunks), unit, sections, content.metadata.format,
                    version_id=version_id, source_title=source_title, source_version=source_version,
                ))
        return chunks

    # ------------------------------------------------------------- grouping
    @staticmethod
    def _is_excluded(block: Block, excluded: set[str]) -> bool:
        if not excluded:
            return False
        loc = block.location
        top = loc.section_path[0].casefold() if loc.section_path else None
        return (loc.sheet is not None and loc.sheet.casefold() in excluded) or (top is not None and top in excluded)

    @staticmethod
    def _section_units(blocks: list[Block]) -> list[_Unit]:
        units: list[_Unit] = []
        current: _Unit | None = None
        for b in blocks:
            if current is None or b.type is BlockType.HEADING or b.section_id != current.blocks[-1].section_id:
                current = _Unit()
                units.append(current)
            current.blocks.append(b)
        return units

    @staticmethod
    def _sheet_units(blocks: list[Block]) -> list[_Unit]:
        units: list[_Unit] = []
        current: _Unit | None = None
        for b in blocks:
            key = None
            if b.type is BlockType.SHEET_ROW and b.identifiers and CODE_RE.match(b.identifiers[0]):
                key = b.identifiers[0]
            same_sheet = current is not None and current.blocks[-1].location.sheet == b.location.sheet
            if (
                current is None
                or b.type is BlockType.HEADING
                or not same_sheet
                or key != current.key
                or current.blocks[-1].type is not b.type
            ):
                current = _Unit(key=key)
                units.append(current)
            current.blocks.append(b)
        return units

    # -------------------------------------------------------------- packing
    def _pieces(self, block: Block, max_body: int, target_body: int) -> list[_Piece]:
        """A block as one piece, or several if it exceeds the body budget."""
        t = self.tokens(block.text)
        if t <= max_body:
            return [_Piece(block.text, block, t)]
        if block.type in (BlockType.TABLE, BlockType.SHEET_ROW):
            parts = block.text.split("\n")  # one line per table row: never split inside a row
        else:
            parts = _SENTENCE_END.split(block.text)
        pieces: list[_Piece] = []
        buf = ""
        for part in parts:
            for sub in self._hard_split(part, max_body, target_body):
                cand = f"{buf}\n{sub}" if buf and block.type is BlockType.TABLE else f"{buf} {sub}".strip()
                if buf and self.tokens(cand) > target_body:
                    pieces.append(_Piece(buf, block, self.tokens(buf)))
                    buf = sub
                else:
                    buf = cand
        if buf:
            pieces.append(_Piece(buf, block, self.tokens(buf)))
        return pieces

    def _hard_split(self, text: str, max_body: int, target_body: int) -> list[str]:
        """Last resort for a single sentence/row longer than the budget: split by words."""
        if self.tokens(text) <= max_body:
            return [text]
        words, out, buf = text.split(" "), [], ""
        for w in words:
            cand = f"{buf} {w}".strip()
            if buf and self.tokens(cand) > target_body:
                out.append(buf)
                buf = w
            else:
                buf = cand
        if buf:
            out.append(buf)
        return out

    def _pack(self, blocks: list[Block], reserve: int = 0) -> list[tuple[list[_Piece], int]]:
        max_body = max(1, self.cfg.max_tokens - reserve)
        target_body = max(1, min(self.cfg.target_tokens, max_body))
        pieces = [p for b in blocks for p in self._pieces(b, max_body, target_body)]
        if sum(p.tokens for p in pieces) <= max_body:
            return [(pieces, 0)]  # the whole unit fits: never split it
        windows: list[tuple[list[_Piece], int]] = []
        current: list[_Piece] = []
        overlap = 0
        for piece in pieces:
            size = sum(p.tokens for p in current)
            if current and size + piece.tokens > target_body and len(current) > overlap:
                windows.append((current, overlap))
                tail: list[_Piece] = []
                budget = self.cfg.overlap_tokens
                for p in reversed(current):
                    if p.tokens > budget:
                        break
                    tail.insert(0, p)
                    budget -= p.tokens
                if len(tail) == len(current):  # never repeat a whole window
                    tail = []
                current, overlap = list(tail), len(tail)
            current.append(piece)
        if current and len(current) > overlap:
            windows.append((current, overlap))
        return windows

    # ------------------------------------------------------------ assembly
    def _make_chunk(
        self,
        pieces: list[_Piece],
        overlap: int,
        index: int,
        unit: _Unit,
        sections: dict[str, Section],
        fmt: SourceFormat,
        *,
        version_id: str,
        source_title: str,
        source_version: str,
    ) -> Chunk:
        blocks = [p.block for p in pieces]
        first = blocks[0].location
        path = list(first.section_path)
        if all(b.type is BlockType.SHEET_ROW for b in blocks):
            text = self._sheet_text(pieces)
        else:
            text = "\n\n".join(p.text for p in pieces)
        header = self._header(source_title, source_version, path)
        embed = f"{header}\n\n{text}"

        pages = [b.location.page for b in blocks if b.location.page is not None]
        pages_end = [b.location.page_end or b.location.page for b in blocks if b.location.page is not None]
        rows = [(b.location.row_start, b.location.row_end) for b in blocks if b.location.row_start is not None]
        row_start = min(r[0] for r in rows) if rows else None
        row_end = max((r[1] or r[0]) for r in rows) if rows else None
        cell_range = self._merge_ranges([b.location.cell_range for b in blocks if b.location.cell_range])
        citation_loc = Location(
            format=fmt,
            section_path=path,
            page=min(pages) if pages else None,
            page_end=max(pages_end) if pages_end else None,
            sheet=first.sheet,
            row_start=row_start,
            row_end=row_end,
            cell_range=cell_range,
            line_start=min((b.location.line_start for b in blocks if b.location.line_start), default=None),
            line_end=max((b.location.line_end or 0 for b in blocks if b.location.line_start), default=None),
            paragraph_in_section=first.paragraph_in_section if len(blocks) == 1 else None,
            table_index=first.table_index if len(blocks) == 1 else None,
        )
        identifiers: list[str] = []
        for b in blocks:
            identifiers.extend(i for i in b.identifiers if i not in identifiers)
        requirement_id, family = self._requirement(blocks[0], unit, sections, path)
        if requirement_id and requirement_id not in identifiers:
            identifiers.insert(0, requirement_id)

        return Chunk(
            chunk_id=str(uuid.uuid5(CHUNK_NAMESPACE, f"{version_id}:{index}")),
            chunk_index=index,
            text=text,
            context_header=header,
            token_estimate=self.tokens(embed),
            text_sha256=hashlib.sha256(embed.encode("utf-8")).hexdigest(),
            block_ids=list(dict.fromkeys(b.id for b in blocks)),
            citation=citation_loc.label(),
            section_path=path,
            page_start=citation_loc.page,
            page_end=citation_loc.page_end,
            sheet=first.sheet,
            row_start=row_start,
            row_end=row_end,
            cell_range=cell_range,
            requirement_id=requirement_id,
            requirement_family=family,
            identifiers=identifiers,
            overlap_blocks=overlap,
        )

    @staticmethod
    def _sheet_text(pieces: list[_Piece]) -> str:
        """Rows of a group: cells identical in every row are written once, then each row's own cells.

        'Codice: GV.RR-02 | Descrizione: …' followed by 'Punto: 1 | Requisito: …' lines, instead of
        repeating code and description on every row (same content, fewer tokens, sharper embedding).
        """
        rows = [p.block.attrs.get("cells") for p in pieces]
        if len(pieces) < 2 or not all(rows) or any(p.text != p.block.text for p in pieces):
            return "\n".join(p.text for p in pieces)
        first = rows[0]
        common = [k for k in first if all(r.get(k) == first[k] for r in rows[1:])]  # type: ignore[union-attr]
        if not common:
            return "\n".join(p.text for p in pieces)
        lines = [" | ".join(f"{k}: {first[k]}" for k in common)]
        for r in rows:
            own = [f"{k}: {v}" for k, v in r.items() if k not in common]  # type: ignore[union-attr]
            if own:
                lines.append("- " + " | ".join(own))
        return "\n".join(lines)

    @staticmethod
    def _header(source_title: str, source_version: str, path: list[str]) -> str:
        header = f"[{source_title} · v{source_version}]"
        return header + ("\n" + " > ".join(path) if path else "")

    @staticmethod
    def _requirement(
        block: Block, unit: _Unit, sections: dict[str, Section], path: list[str]
    ) -> tuple[str | None, str | None]:
        req: str | None = None
        if unit.key and (MEASURE_RE.match(unit.key) or INCIDENT_RE.match(unit.key)):
            req = unit.key
        else:
            sid = block.section_id
            while sid:  # deepest ancestor section titled with a requirement code
                sec = sections.get(sid)
                if sec is None:
                    break
                if MEASURE_RE.match(sec.title) or INCIDENT_RE.match(sec.title):
                    req = sec.title
                    break
                sid = sec.parent_id
        if req:
            return req, req.rsplit("-", 1)[0]
        for title in reversed(path):
            m = FAMILY_IN_TITLE_RE.search(title)
            if m:
                return None, m.group(1)
        return None, None

    @staticmethod
    def _merge_ranges(ranges: list[str]) -> str | None:
        """'A3:G3' + 'A4:F4' -> 'A3:G4' (same sheet, contiguous rows)."""
        if not ranges:
            return None
        cells = [c for r in ranges for c in r.split(":")]
        parsed = [re.match(r"^([A-Z]+)(\d+)$", c) for c in cells]
        if not all(parsed):
            return ranges[0]
        cols = sorted({m.group(1) for m in parsed if m}, key=lambda c: (len(c), c))
        rows = sorted(int(m.group(2)) for m in parsed if m)
        start, end = f"{cols[0]}{rows[0]}", f"{cols[-1]}{rows[-1]}"
        return start if start == end else f"{start}:{end}"
