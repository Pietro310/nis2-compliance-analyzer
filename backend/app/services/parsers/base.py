"""DocumentParser interface and the DocumentBuilder shared by all implementations."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, ClassVar

from app.services.parsers.models import (
    Block,
    BlockType,
    Location,
    Section,
    SourceFormat,
    TableData,
)
from app.services.parsers.text_utils import extract_identifiers

MAX_PATH_TITLE = 120


@dataclass
class ParsedParts:
    """What a concrete parser returns; the registry adds file-level metadata."""

    blocks: list[Block]
    sections: list[Section]
    warnings: list[str] = field(default_factory=list)
    pages: list[Any] = field(default_factory=list)  # PageInfo
    sheets: list[Any] = field(default_factory=list)  # SheetInfo
    status: Any = None  # ExtractionStatus; None = OK
    title: str | None = None
    author: str | None = None
    created: str | None = None
    modified: str | None = None
    page_count: int | None = None
    sheet_names: list[str] = field(default_factory=list)
    encoding: str | None = None
    extra: dict[str, Any] = field(default_factory=dict)


class DocumentParser(ABC):
    """One implementation per source format.

    Parsers only READ content: they never execute macros, scripts, embedded
    objects or external links contained in the documents.
    """

    name: ClassVar[str]
    version: ClassVar[str]  # bump when the extraction logic changes
    format: ClassVar[SourceFormat]
    extensions: ClassVar[tuple[str, ...]]

    @abstractmethod
    def parse(self, path: Path) -> ParsedParts: ...

    @staticmethod
    def library_version() -> str | None:
        return None


class DocumentBuilder:
    """Accumulates blocks and derives the section tree from headings.

    Heading levels form a stack: a heading of level N closes every open
    section of level >= N. Each block is assigned the current section and
    its breadcrumb, so provenance is consistent across formats.
    """

    def __init__(self, fmt: SourceFormat) -> None:
        self.fmt = fmt
        self.blocks: list[Block] = []
        self.sections: list[Section] = []
        self._stack: list[Section] = []
        self._para_counter: dict[str | None, int] = {}

    # ---------------------------------------------------------------- state
    @property
    def current_section(self) -> Section | None:
        return self._stack[-1] if self._stack else None

    @property
    def current_level(self) -> int:
        return self._stack[-1].level if self._stack else 0

    @property
    def current_path(self) -> list[str]:
        return list(self._stack[-1].path) if self._stack else []

    def _location(self, loc: dict[str, Any]) -> Location:
        return Location(format=self.fmt, section_path=self.current_path, **loc)

    # -------------------------------------------------------------- builders
    def heading(
        self,
        title: str,
        level: int,
        *,
        number: str | None = None,
        attrs: dict[str, Any] | None = None,
        **loc: Any,
    ) -> Block:
        title = title.strip().rstrip(":").strip() or (number or "")
        level = max(0, level)
        while self._stack and self._stack[-1].level >= level:
            self._stack.pop()
        parent = self._stack[-1] if self._stack else None
        label = f"{number} {title}".strip() if number and not title.startswith(number) else title
        short = label if len(label) <= MAX_PATH_TITLE else label[: MAX_PATH_TITLE - 1].rstrip() + "…"
        section_id = f"s{len(self.sections) + 1:04d}"
        block_id = f"b{len(self.blocks) + 1:05d}"
        path = ([*parent.path] if parent else []) + [short]
        section = Section(
            id=section_id,
            title=title,
            number=number,
            level=level,
            parent_id=parent.id if parent else None,
            path=path,
            heading_block_id=block_id,
            location=Location(format=self.fmt, section_path=path, **loc),
        )
        self.sections.append(section)
        self._stack.append(section)
        block = Block(
            id=block_id,
            type=BlockType.HEADING,
            text=label,
            location=Location(format=self.fmt, section_path=path, **loc),
            section_id=section_id,
            level=level,
            number=number,
            identifiers=extract_identifiers(label),
            attrs=attrs or {},
        )
        self.blocks.append(block)
        return block

    def extend_last_heading(self, suffix: str) -> None:
        """Append text to the heading just emitted (e.g. an article's rubric on the next line)."""
        block, section = self.blocks[-1], self._stack[-1]
        assert block.type is BlockType.HEADING and block.section_id == section.id
        label = f"{block.text} {suffix.strip()}"
        short = label if len(label) <= MAX_PATH_TITLE else label[: MAX_PATH_TITLE - 1].rstrip() + "…"
        section.title = f"{section.title} {suffix.strip()}"
        section.path = [*section.path[:-1], short]
        section.location.section_path = section.path
        block.text = label
        block.location.section_path = section.path
        block.identifiers = extract_identifiers(label)

    def block(
        self,
        type_: BlockType,
        text: str,
        *,
        number: str | None = None,
        table: TableData | None = None,
        attrs: dict[str, Any] | None = None,
        **loc: Any,
    ) -> Block | None:
        text = text.strip()
        if not text:
            return None
        sid = self.current_section.id if self.current_section else None
        if type_ in (BlockType.PARAGRAPH, BlockType.LIST_ITEM, BlockType.TABLE) and "paragraph_in_section" not in loc:
            self._para_counter[sid] = self._para_counter.get(sid, 0) + 1
            loc["paragraph_in_section"] = self._para_counter[sid]
        block = Block(
            id=f"b{len(self.blocks) + 1:05d}",
            type=type_,
            text=text,
            location=self._location(loc),
            section_id=sid,
            number=number,
            table=table,
            identifiers=extract_identifiers(text),
            attrs=attrs or {},
        )
        self.blocks.append(block)
        return block


def render_table(table: TableData) -> str:
    """Textual form of a table: one line per row, 'header: value' pairs when a header exists."""
    lines = []
    if table.header and any(table.header):
        for row in table.rows:
            pairs = [
                f"{h}: {v}" if h else v
                for h, v in zip(table.header, row, strict=False)
                if v
            ]
            if pairs:
                lines.append(" | ".join(pairs))
        if not lines:
            lines.append(" | ".join(h for h in table.header if h))
    else:
        for row in table.rows:
            cells = [c for c in row if c]
            if cells:
                lines.append(" | ".join(cells))
    return "\n".join(lines)
