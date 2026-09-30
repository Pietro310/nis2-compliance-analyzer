"""Structure analysis / section detection and the classifier excerpt (the document is never sent whole)."""

from __future__ import annotations

from pathlib import Path

from app.services.analysis.structure import analyse_structure, build_excerpt
from app.services.parsers.registry import ParserRegistry


def parse(tmp_path: Path, text: str, name: str = "doc.md"):
    path = tmp_path / name
    path.write_text(text, encoding="utf-8")
    return ParserRegistry().parse(path, filename=name)


LONG_MD = "# Politica\n\nIntroduzione breve.\n\n" + "\n\n".join(
    f"## Sezione {i}\n\n" + " ".join(f"Frase numero {j} della sezione {i}." for j in range(80)) for i in range(1, 9)
)


def test_outline_and_indicators(tmp_path):
    content = parse(tmp_path, LONG_MD)
    s = analyse_structure(content, chars_per_token=3.0)
    assert s["heading_count"] == 9 and s["max_depth"] == 2 and s["has_structure"] and not s["warnings"]
    assert [o["title"] for o in s["outline"]][:2] == ["Politica", "Sezione 1"]
    assert s["outline"][1]["blocks"] == 1 and s["outline"][1]["tokens"] > 300
    assert "Sezione 1" in s["outline"][1]["citation"]


def test_flat_document_is_flagged(tmp_path):
    content = parse(tmp_path, "Solo testo.\n\nSenza alcuna intestazione riconoscibile.", name="flat.txt")
    s = analyse_structure(content, chars_per_token=3.0)
    assert s["heading_count"] == 0 and not s["has_structure"]
    assert "Nessuna intestazione" in s["warnings"][0]


def test_excerpt_respects_budget_and_covers_every_section(tmp_path):
    content = parse(tmp_path, LONG_MD)
    ex = build_excerpt(content, budget_tokens=800, chars_per_token=3.0)
    assert len(ex.full) / 3.0 <= 800 * 1.05
    assert ex.truncated
    for i in range(1, 9):  # the opening of every section is shown, not just the first pages
        assert f"[Sezione {i}]" in ex.text
    assert "INDICE" in ex.outline and "- Sezione 8" in ex.outline
    assert len(content.full_text()) > 3 * len(ex.text)

    small = build_excerpt(parse(tmp_path, "# T\n\nTesto breve.", name="s.md"), budget_tokens=800,
                          chars_per_token=3.0)
    assert not small.truncated and "Testo breve." in small.text
