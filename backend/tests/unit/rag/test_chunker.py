from datetime import UTC, datetime

import pytest

from app.services.parsers.base import DocumentBuilder, render_table
from app.services.parsers.models import BlockType, DocumentContent, DocumentMetadata, SourceFormat, TableData
from app.services.rag.chunker import Chunker, ChunkerConfig

# Small budgets make the rules easy to exercise: 1 token = 1 char.
CFG = ChunkerConfig(target_tokens=300, overlap_tokens=80, max_tokens=400, chars_per_token=1.0)


def content(builder: DocumentBuilder, fmt: SourceFormat) -> DocumentContent:
    meta = DocumentMetadata(filename="x", format=fmt, size_bytes=1, checksum_sha256="0" * 64, parser="t",
                            parser_version="1", parsed_at=datetime.now(UTC))
    return DocumentContent(metadata=meta, blocks=builder.blocks, sections=builder.sections)


def chunk(doc: DocumentContent, cfg: ChunkerConfig = CFG, **kw):
    return Chunker(cfg).chunk(doc, version_id="v1", source_title="Fonte", source_version="1.0", **kw)


def annex() -> DocumentContent:
    b = DocumentBuilder(SourceFormat.PDF)
    b.heading("ALLEGATO 1", 0, page=1)
    b.heading("GOVERNO (GOVERN)", 1, number="1", page=1)
    b.heading("Politica (GV.PO)", 2, number="1.4", page=1)
    b.block(BlockType.PARAGRAPH, "La politica di cybersecurity è stabilita.", page=1)
    b.heading("GV.PO-01", 3, number="1.4.1", page=1)
    b.block(BlockType.PARAGRAPH, "La politica è comunicata e applicata.", page=1)
    b.block(BlockType.LIST_ITEM, "1. Sono adottate politiche di sicurezza.", number="1.", page=1)
    b.block(BlockType.LIST_ITEM, "2. Le politiche sono approvate (vedi GV.RR-02).", number="2.", page=2)
    b.heading("GV.PO-02", 3, number="1.4.2", page=2)
    b.block(BlockType.LIST_ITEM, "1. Riesame almeno annuale.", number="1.", page=2)
    return content(b, SourceFormat.PDF)


def test_one_chunk_per_small_section_and_heading_only_sections_skipped():
    chunks = chunk(annex())
    assert [c.section_path[-1] for c in chunks] == ["1.4 Politica (GV.PO)", "1.4.1 GV.PO-01", "1.4.2 GV.PO-02"]
    measure = chunks[1]
    assert "1. Sono adottate" in measure.text and "2. Le politiche" in measure.text  # section not split
    assert measure.overlap_blocks == 0


def test_breadcrumb_header_is_embedded_with_text():
    c = chunk(annex())[1]
    assert c.context_header == "[Fonte · v1.0]\nALLEGATO 1 > 1 GOVERNO (GOVERN) > 1.4 Politica (GV.PO) > 1.4.1 GV.PO-01"
    assert c.embed_text.startswith(c.context_header) and c.embed_text.endswith(c.text)


def test_requirement_id_from_structure_only():
    chunks = chunk(annex())
    assert [c.requirement_id for c in chunks] == [None, "GV.PO-01", "GV.PO-02"]
    assert [c.requirement_family for c in chunks] == ["GV.PO", "GV.PO", "GV.PO"]
    # GV.RR-02 is only MENTIONED in the text: listed as identifier, never as requirement_id
    assert "GV.RR-02" in chunks[1].identifiers and chunks[1].requirement_id == "GV.PO-01"


def test_citation_spans_pages():
    c = chunk(annex())[1]
    assert (c.page_start, c.page_end) == (1, 2)
    assert c.citation == "pagine 1–2 – §1.4.1 GV.PO-01"


def test_large_section_split_with_overlap_and_limits():
    b = DocumentBuilder(SourceFormat.DOCX)
    b.heading("Controllo accessi", 1, paragraph_index=1)
    paras = [f"Paragrafo {i}: " + "testo " * 8 for i in range(20)]  # ~60 chars each (< overlap budget)
    for i, p in enumerate(paras):
        b.block(BlockType.PARAGRAPH, p, paragraph_index=i + 2)
    chunks = chunk(content(b, SourceFormat.DOCX))
    assert len(chunks) > 1
    assert all(c.token_estimate <= CFG.max_tokens for c in chunks)
    assert all(c.section_path == ["Controllo accessi"] for c in chunks)  # breadcrumb in every window
    assert all(c.overlap_blocks >= 1 for c in chunks[1:])
    # overlap: the first block of chunk n+1 is the last block of chunk n
    assert chunks[1].block_ids[0] == chunks[0].block_ids[-1]
    # every paragraph is covered, in order, never cut
    covered = [bid for c in chunks for bid in c.block_ids[c.overlap_blocks:]]
    assert covered == [blk.id for blk in b.blocks if blk.type is BlockType.PARAGRAPH]


def test_oversized_paragraph_split_at_sentences():
    b = DocumentBuilder(SourceFormat.TXT)
    b.heading("Sezione", 1, line_start=1)
    text = " ".join(f"Frase numero {i} della procedura di backup." for i in range(30))  # ~1300 chars
    b.block(BlockType.PARAGRAPH, text, line_start=2, line_end=2)
    chunks = chunk(content(b, SourceFormat.TXT))
    assert len(chunks) > 1 and all(c.token_estimate <= CFG.max_tokens for c in chunks)
    assert all(c.text.rstrip().endswith(".") for c in chunks)  # sentence boundaries


def test_table_split_only_between_rows():
    b = DocumentBuilder(SourceFormat.PDF)
    b.heading("Tabella requisiti", 1, page=1)
    rows = [[f"R-{i:02d}", ("descrizione del requisito numero " * 2).strip()] for i in range(20)]
    data = TableData(header=["Codice", "Descrizione"], rows=rows)
    b.block(BlockType.TABLE, render_table(data), table=data, page=1)
    chunks = chunk(content(b, SourceFormat.PDF))
    assert len(chunks) > 1
    for c in chunks:
        for line in c.text.split("\n"):
            assert line.startswith("Codice: R-") and line.endswith("descrizione del requisito numero")


def xlsx() -> DocumentContent:
    b = DocumentBuilder(SourceFormat.XLSX)
    b.heading("Misure di sicurezza", 1, sheet="Misure di sicurezza")
    rows = [("GV.OC-04", 1), ("GV.RR-02", 1), ("GV.RR-02", 2), ("GV.RR-02", 3), ("ID.AM-01", 1)]
    for r, (code, point) in enumerate(rows, start=3):
        cells = {"Codice": code, "Punto": str(point), "Requisito": f"testo {code} p{point}"}
        b.block(BlockType.SHEET_ROW, " | ".join(f"{k}: {v}" for k, v in cells.items()), attrs={"cells": cells},
                sheet="Misure di sicurezza", row_start=r, row_end=r, cell_range=f"A{r}:C{r}")
    b.heading("Migrazione tue categorie", 1, sheet="Migrazione tue categorie")
    b.block(BlockType.SHEET_ROW, "Tua categoria: x | Nuova: POL-01", sheet="Migrazione tue categorie",
            row_start=2, row_end=2, cell_range="A2:B2")
    return content(b, SourceFormat.XLSX)


def test_sheet_rows_grouped_by_requirement_code():
    chunks = chunk(xlsx())
    by_req = {c.requirement_id: c for c in chunks if c.sheet == "Misure di sicurezza"}
    assert list(by_req) == ["GV.OC-04", "GV.RR-02", "ID.AM-01"]
    rr = by_req["GV.RR-02"]
    # three points in one chunk; the shared code is written once
    assert rr.text.split("\n") == [
        "Codice: GV.RR-02",
        "- Punto: 1 | Requisito: testo GV.RR-02 p1",
        "- Punto: 2 | Requisito: testo GV.RR-02 p2",
        "- Punto: 3 | Requisito: testo GV.RR-02 p3",
    ]
    assert (rr.row_start, rr.row_end, rr.cell_range) == (4, 6, "A4:C6")
    assert rr.citation == 'Foglio "Misure di sicurezza", celle A4:C6'


def test_index_exclusions():
    chunks = chunk(xlsx(), exclusions=["Migrazione tue categorie"])
    assert all(c.sheet != "Migrazione tue categorie" for c in chunks)
    assert any(c.sheet == "Migrazione tue categorie" for c in chunk(xlsx()))


def test_ids_are_deterministic_and_checksums_track_content():
    a, b = chunk(annex()), chunk(annex())
    assert [c.chunk_id for c in a] == [c.chunk_id for c in b]
    assert [c.text_sha256 for c in a] == [c.text_sha256 for c in b]
    other = Chunker(CFG).chunk(annex(), version_id="v1", source_title="Fonte", source_version="2.0")
    assert other[0].text_sha256 != a[0].text_sha256  # header (version) is part of the embedded text


def test_invalid_config_rejected():
    with pytest.raises(ValueError):
        Chunker(ChunkerConfig(target_tokens=500, overlap_tokens=600, max_tokens=900))


def test_own_requirement_code_is_an_identifier():
    """The code lives in the heading (breadcrumb), not in the text: it must still be searchable."""
    c = chunk(annex())[2]  # GV.PO-02: text does not mention its own code
    assert "GV.PO-02" not in c.text
    assert c.identifiers[0] == "GV.PO-02"
