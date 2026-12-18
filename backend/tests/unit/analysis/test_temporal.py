"""Deterministic temporal and structural checks (validity at the ANALYSIS DATE, impossible values, tables)."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import docx

from app.services.analysis.temporal import analyse, find_dates, requirement_is_temporal
from app.services.parsers.registry import ParserRegistry

TODAY = date(2026, 9, 30)


def parse_md(tmp_path: Path, text: str):
    p = tmp_path / "doc.md"
    p.write_text(text, encoding="utf-8")
    return ParserRegistry().parse(p, filename="doc.md")


def types(report) -> set[str]:
    return {a.type for a in report.anomalies}


def test_dates_are_parsed_and_impossible_ones_detected():
    found = {raw: d for raw, d, _, _ in find_dates("il 15/01/2025, il 31/02/2026, a gennaio 2026 e il 2026-13-01")}
    assert found["15/01/2025"] == date(2025, 1, 15)
    assert found["31/02/2026"] is None and found["2026-13-01"] is None
    assert found["gennaio 2026"] == date(2026, 1, 1)


def test_overdue_review_and_stale_document(tmp_path):
    c = parse_md(tmp_path, "# Elenco dei sistemi\n\nData di emissione: 15/01/2025.\n\n"
                           "Prossimo riesame: gennaio 2026.\n\n"
                           "Il Responsabile IT effettua una revisione generale ogni anno.\n")
    r = analyse(c, TODAY)
    assert r.review_overdue and r.stale and r.declared_frequency == "annuale"
    assert {"review_overdue", "stale"} <= types(r) and r.validity_problem
    # the same document read in December 2025 is valid
    assert not analyse(c, date(2025, 12, 1)).validity_problem


def test_future_approval_presented_as_done(tmp_path):
    c = parse_md(tmp_path, "# Politica\n\nLa politica è stata approvata dal Consiglio con delibera del 15/03/2027.\n")
    r = analyse(c, TODAY)
    assert "future_event" in types(r) and r.validity_problem


def test_impossible_times_durations_and_intervals(tmp_path):
    c = parse_md(tmp_path, "# Verbale\n\nIl test è stato eseguito dalle ore 14:30 alle ore 11:00.\n\n"
                           "Terminato alle ore 26:15. Durata 02:48:61, cioè 1 ora e 85 minuti.\n\n"
                           "Versione 3.15 del documento.\n")
    t = types(analyse(c, TODAY))
    assert {"impossible_time", "impossible_duration", "inconsistent_duration", "inconsistent_interval"} <= t
    # a version number like 3.15 is not a time
    assert sum(1 for a in analyse(c, TODAY).anomalies if a.type == "impossible_time") == 1


def test_activity_deadline_is_not_the_document_review(tmp_path):
    c = parse_md(tmp_path, "# Piano\n\nAzione AT-01, scadenza 31/08/2026, stato in corso.\n")
    r = analyse(c, TODAY)
    assert "deadline_passed" in types(r) and not r.review_overdue and not r.validity_problem


def test_ambiguous_table_rows_are_flagged(tmp_path):
    d = docx.Document()
    d.add_heading("Dipendenze", 1)
    t = d.add_table(rows=3, cols=4)
    for i, row in enumerate([["Sistema", "Dipendenza", "Tipo", "Note"],
                             ["ERP", "Active Directory", "Autenticazione", "necessaria"],
                             ["Gateway OT", "", "", "Segmentazione sufficiente"]]):
        for j, v in enumerate(row):
            t.cell(i, j).text = v
    path = tmp_path / "t.docx"
    d.save(path)
    c = ParserRegistry().parse(path, filename="t.docx")
    r = analyse(c, TODAY)
    assert "ambiguous_table" in types(r) and len(r.ambiguous_table_blocks) == 1
    # a complete table is not ambiguous
    d2 = docx.Document()
    t2 = d2.add_table(rows=2, cols=3)
    for i, row in enumerate([["Sistema", "Owner", "Criticità"], ["ERP", "IT", "Alta"]]):
        for j, v in enumerate(row):
            t2.cell(i, j).text = v
    d2.save(tmp_path / "ok.docx")
    assert not analyse(ParserRegistry().parse(tmp_path / "ok.docx", filename="ok.docx"), TODAY).ambiguous_table_blocks


def test_temporal_requirement_detection():
    assert requirement_is_temporal("È mantenuto un elenco aggiornato dei sistemi informativi e di rete rilevanti.")
    assert requirement_is_temporal("Le politiche sono riesaminate almeno con cadenza annuale.")
    assert not requirement_is_temporal("I permessi sono assegnati secondo il principio del minimo privilegio.")
