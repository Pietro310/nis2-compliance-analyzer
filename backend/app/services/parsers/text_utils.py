"""Text normalisation and pattern helpers shared by all parsers."""

from __future__ import annotations

import re
import unicodedata
from datetime import date, datetime, time

_ZERO_WIDTH = dict.fromkeys(map(ord, "​‌‍⁠﻿\xad"), None)
_SPACES = re.compile(r"[ \t  -   　]+")


def normalize_text(text: str) -> str:
    """NFC, drop zero-width/soft hyphens, unify spaces, trim each line."""
    text = unicodedata.normalize("NFC", text).translate(_ZERO_WIDTH)
    lines = [_SPACES.sub(" ", ln).strip() for ln in text.replace("\r\n", "\n").replace("\r", "\n").split("\n")]
    return "\n".join(lines).strip()


def normalize_inline(text: str) -> str:
    """Like normalize_text but collapses newlines too (single-line output)."""
    return " ".join(normalize_text(text).split())


def join_lines(lines: list[str]) -> str:
    """Join wrapped lines of one paragraph, repairing end-of-line hyphenation."""
    out = ""
    for raw in lines:
        line = raw.strip()
        if not line:
            continue
        if out.endswith("-") and len(out) > 1 and out[-2].isalpha() and line[:1].islower():
            out = out[:-1] + line
        else:
            out = f"{out} {line}" if out else line
    return normalize_inline(out)


# --- Numbering / structure ---------------------------------------------------

# "1.1.1." / "1.2" (multi-level) or "1." / "1)" (single level). Components are
# limited to 2 digits so that years ("2024 …") are not mistaken for numbering.
_NUMBERING = re.compile(
    r"^(?:(?P<multi>\d{1,2}(?:\.\d{1,2})+)\.?|(?P<single>\d{1,2})[.)])(?=\s|$)\s*(?P<rest>.*)$", re.S
)
_LIST_MARKER = re.compile(
    r"^(?:[-•–·◦▪▫■□●⬤○►▶➢➤✓✔*]"  # bullets
    r"|\(?[a-zA-Z]\)|\(?(?:i|ii|iii|iv|v|vi|vii|viii|ix|x)\)"  # a)  (iv)
    r"|\d{1,2}[.)])\s+"  # 1.  2)
)
# "ALLEGATO 1", "Appendice A", "Capo II", and the bare word ("Appendice") used as a title.
_STRUCTURAL = re.compile(
    r"^(?:allegato|appendice|capo|titolo|parte|annex|annesso|sezione)(?:\s+[A-Z0-9IVX]+\b.*|\s*)$", re.I
)
_ARTICLE = re.compile(r"^(?:art\.|articolo)\s*\d+", re.I)


def split_numbering(text: str) -> tuple[str | None, int | None, str]:
    """Return (number, depth, rest). ('1.1.1', 3, 'GV.OC-04: …') or (None, None, text)."""
    m = _NUMBERING.match(text.strip())
    if not m:
        return None, None, text.strip()
    if m.group("multi"):
        num = m.group("multi")
        return num, num.count(".") + 1, m.group("rest").strip()
    return m.group("single"), 1, m.group("rest").strip()


def list_marker(text: str) -> str | None:
    m = _LIST_MARKER.match(text.strip())
    return m.group(0).strip() if m else None


def is_structural_heading(text: str) -> bool:
    """ALLEGATO 1, Appendice A, Capo II, …"""
    return bool(_STRUCTURAL.match(text.strip())) and len(text) < 120


def is_article_heading(text: str) -> bool:
    return bool(_ARTICLE.match(text.strip())) and len(text) < 150


# --- Printed TOC / page furniture ---------------------------------------------

_TOC_LINE = re.compile(r"(?:\.\s?){4,}\s*[\divxlc]*\s*$|…{2,}\s*\d*\s*$", re.I)
_PAGE_NUMBER = re.compile(
    r"^(?:pag(?:ina|\.)?\s*)?(?:\d{1,4}|[ivxlc]{1,6})(?:\s*(?:di|/|of|su)\s*\d{1,4})?$", re.I
)


def is_toc_line(text: str) -> bool:
    return bool(_TOC_LINE.search(text))


def is_page_number(text: str) -> bool:
    return bool(_PAGE_NUMBER.match(text.strip()))


def furniture_key(text: str) -> str:
    """Key used to detect repeated headers/footers: digits masked, case-folded."""
    return re.sub(r"\d+", "#", normalize_inline(text)).casefold()


# --- Identifiers ----------------------------------------------------------------

_ID_PATTERNS = [
    re.compile(r"\b[A-Z]{2}\.[A-Z]{2,3}-\d{2}\b"),  # NIST CSF / ACN measures: GV.OC-04
    re.compile(r"\bIS-\d{1,2}\b"),  # significant incidents: IS-1
    re.compile(r"\b[A-Z]{2,4}-\d{2,3}\b"),  # catalogue / requirement codes: POL-01, REQ-001
]
_ARTICLE_REF = re.compile(r"\bart(?:icolo|\.)\s*(\d{1,3}(?:-(?:bis|ter|quater))?)\b", re.I)


def extract_identifiers(text: str) -> list[str]:
    """Normative / catalogue identifiers, deduplicated, in order of appearance."""
    # Patterns are ordered from most to least specific; a match nested inside an
    # earlier one ("OC-04" inside "GV.OC-04") is discarded.
    spans: list[tuple[int, int, str]] = []
    for pat in _ID_PATTERNS:
        for m in pat.finditer(text):
            if not any(s <= m.start() and m.end() <= e for s, e, _ in spans):
                spans.append((m.start(), m.end(), m.group(0)))
    spans.extend((m.start(), m.end(), f"art. {m.group(1).lower()}") for m in _ARTICLE_REF.finditer(text))
    seen: set[str] = set()
    out: list[str] = []
    for _, _, ident in sorted(spans):
        if ident not in seen:
            seen.add(ident)
            out.append(ident)
    return out


# --- Cell values ------------------------------------------------------------------


def cell_to_str(value: object) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    if isinstance(value, float):
        return str(int(value)) if value.is_integer() else repr(value)
    if isinstance(value, datetime):
        return value.date().isoformat() if value.time() == time(0) else value.isoformat(sep=" ")
    if isinstance(value, date):
        return value.isoformat()
    return normalize_text(str(value))
