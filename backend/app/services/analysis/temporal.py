"""Temporal and structural checks of a company document (deterministic, no LLM).

Temporal (validity of the evidence at the ANALYSIS DATE, not only syntax):
* impossible dates (31/02/2025, month 13) and times (25:10, 14:75);
* inconsistent intervals ("dal 10/03/2025 al 05/03/2025");
* dates by role, recognised from their label (table cell header / key, or the words just before):
  issue, last update / verification, next review / expiry, approval;
* next review / expiry before the analysis date -> the declared review is OVERDUE;
* last update older than the declared frequency (annual, biennial, semiannual…) -> STALE;
* approval / issue / update dated after the analysis date -> event presented as done but in the future.

Tables (relations row / column / header / value must survive extraction):
* a row with a different number of cells than the header, or with at least half of its value cells
  empty, is AMBIGUOUS: its values cannot be attributed with certainty to the column headers.

The report is attached to the document and passed to the LLM and to the Requirements Engine: a
requirement that speaks of "aggiornato / periodicamente / almeno ogni…" cannot be CONFORME on the
strength of a document whose review is overdue.
"""

from __future__ import annotations

import calendar
import re
from dataclasses import asdict, dataclass, field
from datetime import date
from typing import Any

from app.services.parsers.models import Block, BlockType, DocumentContent

TEMPORAL_VERSION = "1.0.0"
MONTHS = {m: i for i, m in enumerate(
    ["gennaio", "febbraio", "marzo", "aprile", "maggio", "giugno", "luglio", "agosto", "settembre", "ottobre",
     "novembre", "dicembre"], start=1)}
_NUM_DATE = re.compile(r"\b(\d{1,2})[/.\-](\d{1,2})[/.\-](\d{4})\b")
_ISO_DATE = re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b")
_TXT_DATE = re.compile(r"\b(?:(\d{1,2})\s+)?(" + "|".join(MONTHS) + r")\s+(\d{4})\b", re.I)
_TIME = re.compile(r"(?<![\d/.:])(\d{1,2})[:.](\d{2})(?:\s*(?:ore|h))?(?![\d/:]|\.\d)")
_TIME_CONTEXT = re.compile(r"\b(ore|alle|dalle|orario|h)\b", re.I)
_HMS = re.compile(r"(?<![\d:])(\d{1,3}):(\d{2}):(\d{2})(?![\d:])")
_HOURS_MINUTES = re.compile(r"\b(\d+)\s*or[ae]\s*e\s*(\d+)\s*minut", re.I)
_MINUTES_SECONDS = re.compile(r"\b(\d+)\s*minut[oi]\s*e\s*(\d+)\s*second", re.I)
_INTERVAL = re.compile(r"\bdal(?:le|lo|la|l['’])?\s*(.{4,25}?)\s+al(?:le|lo|la|l['’])?\s*(.{4,25}?)"
                       r"(?=[\s,;)]|\.(?!\d)|$)", re.I)

ROLE_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("next_review", re.compile(r"prossim[oa]\s+(riesame|revisione|aggiornamento|verifica|test|prova|controllo)|"
                               r"da\s+riesaminare|valid[oa]\s+fino|validit[àa]", re.I)),
    ("deadline", re.compile(r"scadenz|entro\s+il|termine", re.I)),
    ("approval", re.compile(r"approvat|approvazione|delibera|firma|ratific", re.I)),
    ("last_update", re.compile(r"ultim[oa]\s+(aggiornamento|revisione|verifica|riesame)|aggiornat[oa]\s+al|"
                               r"revisionat|verificat", re.I)),
    ("issue", re.compile(r"emission|emess|redatt|data\s+documento|pubblicat", re.I)),
]
FREQUENCIES: list[tuple[re.Pattern[str], int, str]] = [
    (re.compile(r"\b(semestral\w*|ogni\s+sei\s+mesi|ogni\s+6\s+mesi)\b", re.I), 6, "semestrale"),
    (re.compile(r"\b(annual\w*|ogni\s+anno|una\s+volta\s+(all|l)['’]anno|cadenza\s+annuale)\b", re.I), 12, "annuale"),
    (re.compile(r"\b(biennal\w*|ogni\s+(due|2)\s+anni)\b", re.I), 24, "biennale"),
    (re.compile(r"\b(triennal\w*|ogni\s+(tre|3)\s+anni)\b", re.I), 36, "triennale"),
]
GRACE_MONTHS = 1


@dataclass
class DateFact:
    role: str  # issue | last_update | next_review | deadline | approval | other
    value: str  # ISO date
    precision: str  # day | month
    text: str
    citation: str
    label: str = ""


@dataclass
class Anomaly:
    type: str
    message: str
    citation: str
    block_id: str | None = None


@dataclass
class TemporalReport:
    analysis_date: str
    facts: list[DateFact] = field(default_factory=list)
    anomalies: list[Anomaly] = field(default_factory=list)
    declared_frequency: str | None = None
    review_overdue: bool = False
    stale: bool = False
    ambiguous_table_blocks: list[str] = field(default_factory=list)
    version: str = TEMPORAL_VERSION

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)

    @property
    def validity_problem(self) -> bool:
        return self.review_overdue or self.stale or any(
            a.type in ("future_event", "impossible_date") for a in self.anomalies)


# --------------------------------------------------------------------------- parsing helpers
def _valid(y: int, m: int, d: int) -> bool:
    return 1 <= m <= 12 and 1 <= d <= calendar.monthrange(y, m)[1] if 1 <= m <= 12 else False


def find_dates(text: str) -> list[tuple[str, date | None, str, tuple[int, int]]]:
    """(raw, date or None if impossible, precision, span) for every date expression in `text`."""
    out: list[tuple[str, date | None, str, tuple[int, int]]] = []
    taken: list[tuple[int, int]] = []
    for m in _NUM_DATE.finditer(text):
        d_, mo, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
        out.append((m.group(0), date(y, mo, d_) if _valid(y, mo, d_) else None, "day", m.span()))
        taken.append(m.span())
    for m in _ISO_DATE.finditer(text):
        y, mo, d_ = int(m.group(1)), int(m.group(2)), int(m.group(3))
        out.append((m.group(0), date(y, mo, d_) if _valid(y, mo, d_) else None, "day", m.span()))
        taken.append(m.span())
    for m in _TXT_DATE.finditer(text):
        if any(a <= m.start() < b for a, b in taken):
            continue
        mo, y = MONTHS[m.group(2).lower()], int(m.group(3))
        if m.group(1):
            d_ = int(m.group(1))
            out.append((m.group(0), date(y, mo, d_) if _valid(y, mo, d_) else None, "day", m.span()))
        else:
            out.append((m.group(0), date(y, mo, 1), "month", m.span()))
    return out


def _role(label: str) -> str:
    for role, pat in ROLE_PATTERNS:
        if pat.search(label):
            return role
    return "other"


def _end_of_month(d: date) -> date:
    return date(d.year, d.month, calendar.monthrange(d.year, d.month)[1])


def _months_between(a: date, b: date) -> int:
    return (b.year - a.year) * 12 + (b.month - a.month) - (1 if b.day < a.day else 0)


def _labelled_values(block: Block) -> list[tuple[str, str]]:
    """(label, value) pairs: table cells with their header (or key for 2-column key/value tables)."""
    t = block.table
    if block.type is BlockType.TABLE and t is not None:
        pairs: list[tuple[str, str]] = []
        header = t.header or []
        key_value = len(header) == 2 and all(len(r) == 2 for r in t.rows)
        rows = ([header] if key_value and header else []) + t.rows
        for r in rows:
            if key_value:
                pairs.append((r[0], r[1]))
            else:
                pairs += [(header[i] if i < len(header) else "", v) for i, v in enumerate(r)]
        return pairs
    return [("", block.text)]


# --------------------------------------------------------------------------- analysis
def analyse(content: DocumentContent, analysis_date: date) -> TemporalReport:
    report = TemporalReport(analysis_date=analysis_date.isoformat())
    full_text = content.full_text()
    for pat, months, label in FREQUENCIES:
        if pat.search(full_text):
            report.declared_frequency = label
            freq_months = months
            break
    else:
        freq_months = None

    for b in content.blocks:
        if b.type is BlockType.HEADING:
            continue
        cite = b.location.label()
        for label, value in _labelled_values(b):
            for raw, d, precision, (start, _end) in find_dates(value):
                context = f"{label} {value[max(0, start - 60):start]}"
                if d is None:
                    report.anomalies.append(Anomaly("impossible_date", f"Data impossibile: «{raw}».", cite, b.id))
                    continue
                role = _role(context)
                report.facts.append(DateFact(role, d.isoformat(), precision, raw, cite, label.strip()))
            _times(value, cite, b.id, report)
            _durations(value, cite, b.id, report)
            _intervals(value, cite, b.id, report)
        if b.type is BlockType.TABLE and b.table is not None and _ambiguous_table(b):
            report.ambiguous_table_blocks.append(b.id)
            report.anomalies.append(Anomaly(
                "ambiguous_table", "Tabella con righe incomplete o disallineate rispetto alle intestazioni: "
                "i valori non sono attribuibili con certezza alle colonne.", cite, b.id))

    today = analysis_date
    for f in report.facts:
        d = date.fromisoformat(f.value)
        when = _end_of_month(d) if f.precision == "month" else d
        if f.role == "next_review" and when < today:
            report.review_overdue = True
            report.anomalies.append(Anomaly(
                "review_overdue", f"Riesame/scadenza previsto per «{f.text}» già superato alla data di analisi "
                f"({today.strftime('%d/%m/%Y')}): il documento non risulta aggiornato.", f.citation))
        if f.role == "deadline" and when < today:
            report.anomalies.append(Anomaly(
                "deadline_passed", f"Scadenza superata alla data di analisi: «{f.text}»"
                + (f" ({f.label})" if f.label else "") + ": verificare lo stato dell'attività.", f.citation))
        if f.role in ("approval", "issue", "last_update") and d > today:
            report.anomalies.append(Anomaly(
                "future_event",
                f"Data futura per un evento presentato come avvenuto ({f.label or f.role}: «{f.text}»).", f.citation))
    past = [date.fromisoformat(f.value) for f in report.facts
            if f.role in ("issue", "last_update", "approval") and date.fromisoformat(f.value) <= today]
    if freq_months and past:
        latest = max(past)
        age = _months_between(latest, today)
        if age > freq_months + GRACE_MONTHS:
            report.stale = True
            report.anomalies.append(Anomaly(
                "stale", f"Ultimo aggiornamento/approvazione noto: {latest.strftime('%d/%m/%Y')} ({age} mesi fa), "
                f"oltre la frequenza dichiarata ({report.declared_frequency}).", ""))
    return report


def _times(text: str, cite: str, block_id: str, report: TemporalReport) -> None:
    for m in _TIME.finditer(text):
        h, mi = int(m.group(1)), int(m.group(2))
        near = text[max(0, m.start() - 12):m.end() + 4]
        if not _TIME_CONTEXT.search(near):
            continue  # numbers like 3.15 or versions: only times introduced as times are checked
        if h > 23 or mi > 59:
            report.anomalies.append(Anomaly("impossible_time", f"Orario impossibile: «{m.group(0)}».", cite, block_id))


def _durations(text: str, cite: str, block_id: str, report: TemporalReport) -> None:
    """hh:mm:ss with minutes/seconds over 59, "1 ora e 74 minuti", "3 minuti e 90 secondi"."""
    for m in _HMS.finditer(text):
        if int(m.group(2)) > 59 or int(m.group(3)) > 59:
            report.anomalies.append(Anomaly("impossible_duration", f"Durata impossibile: «{m.group(0)}».", cite,
                                            block_id))
    for pat, unit in ((_HOURS_MINUTES, "minuti"), (_MINUTES_SECONDS, "secondi")):
        for m in pat.finditer(text):
            if int(m.group(2)) > 59:
                report.anomalies.append(Anomaly(
                    "inconsistent_duration", f"Durata non normalizzata o incoerente: «{m.group(0)}…» ({m.group(2)} "
                    f"{unit} oltre 59).", cite, block_id))


def _intervals(text: str, cite: str, block_id: str, report: TemporalReport) -> None:
    for m in _INTERVAL.finditer(text):
        a, b = find_dates(m.group(1)), find_dates(m.group(2))
        if a and b and a[0][1] and b[0][1] and b[0][1] < a[0][1]:
            report.anomalies.append(Anomaly(
                "inconsistent_interval",
                f"Intervallo incoerente: la fine («{b[0][0]}») precede l'inizio («{a[0][0]}»).", cite, block_id))
        ta, tb = _TIME.search(m.group(1)), _TIME.search(m.group(2))
        if not a and ta and tb and (int(tb.group(1)), int(tb.group(2))) < (int(ta.group(1)), int(ta.group(2))):
            report.anomalies.append(Anomaly(
                "inconsistent_interval", f"Intervallo orario incoerente: «{m.group(0).strip()}».", cite, block_id))


def _ambiguous_table(b: Block) -> bool:
    t = b.table
    assert t is not None
    width = len(t.header) if t.header else max((len(r) for r in t.rows), default=0)
    if width < 3:
        return False
    for r in t.rows:
        if len(r) != width:
            return True
        values = r[1:]
        if values and sum(1 for v in values if not str(v).strip()) * 2 >= len(values):
            return True
    return False


TEMPORAL_REQUIREMENT_RE = re.compile(
    r"aggiornat|periodic|tempestiv|almeno\s+(ogni|con\s+cadenza)|cadenza|riesaminat|riesame|mantenut", re.I)


def requirement_is_temporal(text: str) -> bool:
    """The requirement asks for currency (updated, periodic review, at least every X…)."""
    return bool(TEMPORAL_REQUIREMENT_RE.search(text))
