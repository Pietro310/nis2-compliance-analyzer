"""Regression tests on the real Knowledge Base sources in ./knowledge-base (not in git).

Run with:  pytest -m integration
Skipped automatically when the folder or a specific file is missing.
"""

import re
from pathlib import Path

import pytest

from app.core.config import PROJECT_ROOT
from app.services.parsers.models import BlockType, ExtractionStatus
from app.services.parsers.registry import ParserRegistry

pytestmark = pytest.mark.integration
KB = PROJECT_ROOT / "knowledge-base"
MEASURE = re.compile(r"^[A-Z]{2}\.[A-Z]{2,3}-\d{2}$")


def _kb_file(name: str) -> Path:
    path = KB / name
    if not path.exists():
        pytest.skip(f"{name} not available")
    return path


@pytest.fixture(scope="module")
def registry():
    return ParserRegistry()


def test_every_kb_file_parses(registry):
    files = sorted(p for p in KB.glob("*") if p.suffix.lower() in {".pdf", ".docx", ".xlsx", ".txt", ".md"})
    if not files:
        pytest.skip("knowledge-base folder empty or missing")
    for f in files:
        c = registry.parse(f)
        assert c.status is ExtractionStatus.OK, f.name
        assert c.blocks, f.name


def _points_from_pdf(content):
    sections = {s.id: s for s in content.sections}
    points: dict[str, set[int]] = {}
    for b in content.blocks:
        if b.type is BlockType.LIST_ITEM and b.number and b.number.rstrip(".").isdigit() and b.section_id:
            title = sections[b.section_id].title
            if MEASURE.match(title):
                points.setdefault(title, set()).add(int(b.number.rstrip(".")))
    return points


def _points_from_xlsx(content):
    points: dict[str, set[int]] = {}
    for b in content.blocks:
        if b.type is BlockType.SHEET_ROW and b.location.sheet == "Misure di sicurezza":
            points.setdefault(b.attrs["cells"]["Codice"], set()).add(int(b.attrs["cells"]["Punto"]))
    return points


@pytest.mark.parametrize(
    "pdf,xlsx",
    [
        ("Allegato-1-importanti.pdf", "Modalita e specifiche di base NIS soggetti importanti.xlsx"),
        ("Allegato-2-essenziali .pdf", "Modalita e specifiche di base NIS soggetti essenziali.xlsx"),
    ],
)
def test_pdf_structure_matches_official_xlsx(registry, pdf, xlsx):
    """Every ACN measure and every numbered point in the PDF annex must match the official workbook."""
    from_pdf = _points_from_pdf(registry.parse(_kb_file(pdf)))
    from_xlsx = _points_from_xlsx(registry.parse(_kb_file(xlsx)))
    assert from_pdf == from_xlsx
