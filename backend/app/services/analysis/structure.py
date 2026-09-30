"""Document structure analysis and section detection for company documents (spec §20).

Works on the normalised `DocumentContent` produced by the parsers:

* `analyse_structure` builds the outline (sections with level, size and citation) and
  structure-quality indicators. A document without recognised headings is flagged:
  its evidence will be cited by page / paragraph / line only.
* `build_excerpt` selects what the classifier sees: the outline plus the opening of
  every section, within a token budget. The whole document is never sent to the model.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any

from app.services.parsers.models import Block, BlockType, DocumentContent, SourceFormat

STRUCTURE_VERSION = "1.0.0"
MIN_SECTION_TOKENS = 60  # smallest opening shown per section in the excerpt
MAX_OUTLINE_SHARE = 0.3  # the outline takes at most this share of the excerpt budget


def _tokens(text: str, chars_per_token: float) -> int:
    return max(1, math.ceil(len(text) / chars_per_token)) if text else 0


def analyse_structure(content: DocumentContent, *, chars_per_token: float) -> dict[str, Any]:
    body = [b for b in content.blocks if b.type is not BlockType.HEADING]
    per_section: dict[str | None, list[Block]] = {}
    for b in body:
        per_section.setdefault(b.section_id, []).append(b)
    outline = []
    for s in content.sections:
        blocks = per_section.get(s.id, [])
        outline.append({
            "id": s.id, "title": s.title, "number": s.number, "level": s.level, "path": s.path,
            "blocks": len(blocks), "tokens": sum(_tokens(b.text, chars_per_token) for b in blocks),
            "citation": s.location.label(),
        })
    unsectioned = per_section.get(None, [])
    total_tokens = sum(_tokens(b.text, chars_per_token) for b in body)
    heading_count = len(content.sections)
    warnings: list[str] = []
    if content.metadata.format is not SourceFormat.XLSX and heading_count == 0:
        warnings.append("Nessuna intestazione riconosciuta: le evidenze saranno citate per pagina/paragrafo/riga.")
    elif heading_count and total_tokens and sum(_tokens(b.text, chars_per_token) for b in unsectioned) \
            > 0.5 * total_tokens:
        warnings.append("Più di metà del testo precede la prima intestazione riconosciuta.")
    return {
        "version": STRUCTURE_VERSION,
        "format": content.metadata.format.value,
        "extraction_status": content.status.value,
        "heading_count": heading_count,
        "max_depth": max((s.level for s in content.sections), default=0),
        "body_blocks": len(body),
        "unsectioned_blocks": len(unsectioned),
        "table_count": len(content.tables),
        "sheet_count": len(content.sheets),
        "page_count": content.metadata.page_count,
        "token_estimate": total_tokens,
        "has_structure": heading_count >= 2 or content.metadata.format is SourceFormat.XLSX,
        "outline": outline,
        "warnings": warnings,
    }


@dataclass
class Excerpt:
    outline: str
    text: str
    block_ids: list[str] = field(default_factory=list)
    truncated: bool = False

    @property
    def full(self) -> str:
        return f"{self.outline}\n\n{self.text}".strip()


def build_excerpt(content: DocumentContent, *, budget_tokens: int, chars_per_token: float) -> Excerpt:
    """Outline + opening of each section (in document order) within `budget_tokens`."""
    outline_budget = int(budget_tokens * MAX_OUTLINE_SHARE)
    lines: list[str] = []
    used = 0
    outline_cut = False
    for s in content.sections:
        line = f"{'  ' * (max(s.level, 1) - 1)}- {(s.number + ' ') if s.number else ''}{s.title}"
        t = _tokens(line, chars_per_token)
        if used + t > outline_budget:
            outline_cut = True
            break
        lines.append(line)
        used += t
    outline = ("INDICE (intestazioni rilevate):\n" + "\n".join(lines)) if lines \
        else "INDICE: nessuna intestazione rilevata."
    if outline_cut:
        outline += "\n  […]"

    remaining = budget_tokens - _tokens(outline, chars_per_token)
    groups: list[tuple[str | None, list[Block]]] = []
    titles = {s.id: s.title for s in content.sections}
    for b in content.blocks:
        if b.type is BlockType.HEADING:
            continue
        if not groups or groups[-1][0] != b.section_id:
            groups.append((b.section_id, []))
        groups[-1][1].append(b)
    per_group = max(MIN_SECTION_TOKENS, remaining // max(1, len(groups)))

    parts: list[str] = []
    block_ids: list[str] = []
    truncated = outline_cut
    for section_id, blocks in groups:
        if remaining <= 0:
            truncated = True
            break
        header = f"[{titles.get(section_id, 'Inizio documento')}]"
        allowance = min(per_group, remaining)
        taken: list[str] = []
        spent = _tokens(header, chars_per_token)
        for b in blocks:
            t = _tokens(b.text, chars_per_token)
            if spent + t > allowance:
                if not taken:  # at least the opening of the first block
                    cut = int((allowance - spent) * chars_per_token)
                    if cut > 40:
                        taken.append(b.text[:cut].rsplit(" ", 1)[0] + " […]")
                        block_ids.append(b.id)
                truncated = True
                break
            taken.append(b.text)
            block_ids.append(b.id)
            spent += t
        if taken:
            parts.append(header + "\n" + "\n".join(taken))
            remaining -= spent
    return Excerpt(outline=outline, text="\n\n".join(parts), block_ids=block_ids, truncated=truncated)
