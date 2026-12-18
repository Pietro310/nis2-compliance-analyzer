"""Analysis report (spec §30, §31): a deterministic, versioned snapshot of the findings.

No LLM is involved: every sentence of the report comes from stored data (findings, evidences,
engine decisions, human reviews). Formats:

* JSON (`content`, stored in `reports`) — the source of truth of the version;
* HTML — self-contained, printable (browser "Stampa → PDF");
* CSV — the requirements matrix, for spreadsheets (UTF-8 with BOM, `;` separator for Excel it-IT).

The report always states that the automated assessment is decision support subject to human
review, never a legal certification of compliance.
"""

from __future__ import annotations

import base64
import csv
import io
from collections import Counter
from datetime import datetime
from html import escape
from pathlib import Path
from typing import Any

from app.models.analysis import Analysis, Finding

REPORT_VERSION = "1.0.0"
STATUSES = ["CONFORME", "PARZIALE", "MANCANTE", "NON_APPLICABILE", "NON_DETERMINABILE"]
RELATION_LABELS = {"PRIMARIO": "Primario", "SECONDARIO": "Secondario", "CORRELATO": "Correlato",
                   "FUORI_AMBITO": "Fuori ambito del documento"}
STATUS_LABELS = {"CONFORME": "Conforme", "PARZIALE": "Parziale", "MANCANTE": "Mancante",
                 "NON_APPLICABILE": "Non applicabile", "NON_DETERMINABILE": "Non determinabile"}
DISCLAIMER = (
    "Valutazione automatizzata di supporto alla gap analysis documentale, prodotta localmente con RAG e modello "
    "linguistico e verificata da regole deterministiche. Non costituisce una certificazione né un parere legale di "
    "conformità alla normativa NIS: ogni esito deve poter essere sottoposto a revisione umana."
)


def _iso(d: datetime | None) -> str | None:
    return d.isoformat() if d else None


def _finding(f: Finding) -> dict[str, Any]:
    ev = [{"kind": e.kind, "ref": e.ref, "document_id": e.document_id, "document_title": e.document_title,
           "document_version": e.document_version, "chunk_id": e.chunk_id, "citation": e.citation, "quote": e.quote}
          for e in f.evidences]
    return {
        "requirement_id": f.requirement_id, "variant": f.variant, "title": f.title,
        "requirement_text": f.requirement_text, "outcome": f.outcome,
        "status": f.effective_status, "engine_status": f.status, "llm_status": f.llm_status,
        "engine_rules": (f.engine or {}).get("rules", []), "confidence": f.confidence,
        "confidence_label": f.confidence_label, "relation": f.relation,
        "relation_reason": (f.checks or {}).get("relation_reason"), "cause": (f.checks or {}).get("cause"),
        "expected_documents": (f.checks or {}).get("expected_documents", []),
        "temporal_check": (f.checks or {}).get("temporal"), "approval_check": (f.checks or {}).get("approval"),
        "recommendations": f.recommendations or [],
        "limitations": [x["text"] for x in (f.checks or {}).get("limitations", [])],
        "summary": f.summary, "explanation": f.reason,
        "covered_elements": [e["name"] for e in f.elements if e["status"] == "FOUND"],
        "missing_elements": [e["name"] for e in f.elements if e["status"] != "FOUND"],
        "elements_source": f.elements_source,
        "corrective_actions": f.corrective_actions, "suggested_text": f.suggested_text,
        "company_evidence": [e for e in ev if e["kind"] == "company"],
        "regulatory_evidence": [e for e in ev if e["kind"] == "regulatory"],
        "needs_human_review": f.needs_human_review and f.review_status == "pending",
        "review_reasons": f.review_reasons,
        "human_review": {"status": f.review_status, "reviewed_status": f.reviewed_status, "note": f.review_note,
                         "reviewed_by": f.reviewed_by, "reviewed_at": _iso(f.reviewed_at)},
        "error": f.error_message,
    }


def build_report(a: Analysis, *, version: int, generated_at: datetime) -> dict[str, Any]:
    findings = [_finding(f) for f in a.findings]
    counts = Counter(f["status"] for f in findings)
    sources: dict[tuple[str, str | None], dict[str, Any]] = {}
    for f in findings:
        for e in f["regulatory_evidence"]:
            sources.setdefault((e["document_id"], e["document_version"]), {
                "document_id": e["document_id"], "title": e["document_title"], "version": e["document_version"]})
    return {
        "report_version": REPORT_VERSION, "version": version, "generated_at": generated_at.isoformat(),
        "disclaimer": DISCLAIMER,
        "analysis": {
            "id": a.id, "title": a.title, "company_name": a.company_name, "project_name": a.project_name,
            "entity_type": a.entity_type, "sectors": a.sectors, "created_at": _iso(a.created_at),
            "analyzed_at": _iso(a.analyzed_at),
            "analysis_mode": a.analysis_mode,
            "analysis_date": a.analysis_date.isoformat() if a.analysis_date else None,
            "documents": [{"filename": link.document.filename, "format": link.document.file_format,
                           "checksum_sha256": link.document.checksum_sha256, "type": link.effective_type,
                           "catalog_code": link.catalog_code,
                           "catalog_title": ((link.classification or {}).get("catalog") or {}).get("title"),
                           "catalog_confidence": ((link.classification or {}).get("catalog") or {}).get("confidence"),
                           "mismatch": (link.classification or {}).get("mismatch"),
                           "anomalies": [x["message"] for x in (link.checks or {}).get("anomalies", [])],
                           "pages": link.document.page_count, "parser": link.document.parser_name}
                          for link in a.documents],
            "kb_fingerprint": a.kb_fingerprint, "regulatory_sources_cited": list(sources.values()),
            "catalog": {"applicable": a.catalog_info.get("applicable"),
                        "last_import_at": a.catalog_info.get("last_import_at")},
            "llm_model": a.llm_model, "embedding_model": a.embedding_model, "prompts": a.prompts,
            "engine_version": a.parameters.get("engine_version"),
        },
        "executive_summary": {
            "requirements_analyzed": len(findings),
            **{s.lower(): counts.get(s, 0) for s in STATUSES},
            "needs_human_review": sum(1 for f in findings if f["needs_human_review"]),
            "human_reviewed": sum(1 for f in findings if f["human_review"]["status"] != "pending"),
            "failed": sum(1 for f in findings if f["outcome"] == "failed"),
        },
        "findings": findings,
    }


# ------------------------------------------------------------------------------ CSV
CSV_COLUMNS = ["Requisito", "Titolo", "Stato", "Relazione col documento", "Evidenza aziendale", "Elemento mancante",
               "Azione correttiva", "Documento da verificare (catalogo)", "Fonte normativa", "Affidabilità",
               "Revisione umana", "Da rivedere"]


def render_csv(report: dict[str, Any]) -> str:
    buf = io.StringIO()
    buf.write("﻿")
    w = csv.writer(buf, delimiter=";", quoting=csv.QUOTE_MINIMAL)
    w.writerow(CSV_COLUMNS)
    for f in report["findings"]:
        w.writerow([
            f["requirement_id"] + (f" ({f['variant']})" if f["variant"] else ""), f["title"],
            STATUS_LABELS.get(f["status"], f["status"]), RELATION_LABELS.get(f.get("relation") or "", ""),
            " | ".join(f"{e['document_title']}, {e['citation']}: «{e['quote']}»" for e in f["company_evidence"]),
            " | ".join(f["missing_elements"]), " | ".join(f["corrective_actions"]),
            " | ".join(f"{d['code']} – {d['title']}" for d in f.get("expected_documents") or []),
            " | ".join(f"{e['document_id']} v{e['document_version'] or '-'}, {e['citation']}"
                       for e in f["regulatory_evidence"]),
            f.get("confidence_label") or "", _review_label(f), "sì" if f["needs_human_review"] else "no",
        ])
    return buf.getvalue()


def _review_label(f: dict[str, Any]) -> str:
    r = f["human_review"]
    if r["status"] == "confirmed":
        return "confermato"
    if r["status"] == "overridden":
        return f"modificato (esito verificato automaticamente: {STATUS_LABELS.get(f['engine_status'], '')})"
    return "non ancora revisionato"


# ------------------------------------------------------------------------------ HTML
_CSS = """
body{font:14px/1.5 -apple-system,Segoe UI,Helvetica,Arial,sans-serif;color:#1c2330;margin:32px auto;max-width:1100px;
padding:0 24px;background:#fff}
h1{font-size:24px;margin:0 0 4px}
h2{font-size:18px;margin:32px 0 10px;border-bottom:2px solid #ec8219;padding-bottom:4px}
h3{font-size:15px;margin:0 0 6px}table{border-collapse:collapse;width:100%;font-size:12.5px}
th,td{border:1px solid #d6dbe3;padding:6px 8px;vertical-align:top;text-align:left}th{background:#f1f4f8}
.muted{color:#5b6576}.small{font-size:12px}.disclaimer{background:#fff4e8;border:1px solid #ec8219;padding:10px 12px;
border-radius:6px}.badge{display:inline-block;padding:1px 8px;border-radius:10px;font-size:12px;font-weight:600}
.CONFORME{background:#dcf3e3;color:#1c6b37}.PARZIALE{background:#fff1cc;color:#8a5a00}.MANCANTE{background:#fbe0e0;
color:#9b1c1c}.NON_APPLICABILE,.NON_DETERMINABILE{background:#e9ecf1;color:#3d4757}.kpis{display:flex;gap:10px;
flex-wrap:wrap}.kpi{border:1px solid #d6dbe3;border-radius:6px;padding:8px 14px;min-width:110px}.kpi b{display:block;
font-size:22px}.finding{border:1px solid #d6dbe3;border-radius:6px;padding:12px 14px;margin:0 0 14px;
page-break-inside:avoid}.cols{display:grid;grid-template-columns:1fr 1fr;gap:16px}blockquote{margin:4px 0 2px;
padding-left:10px;border-left:3px solid #ec8219;font-style:italic}pre{white-space:pre-wrap;background:#f6f8fb;
padding:8px;border-radius:4px;font:inherit}dl{display:grid;grid-template-columns:220px 1fr;gap:4px 12px;margin:0}
dt{color:#5b6576}dd{margin:0}.warn{color:#8a4a06;font-size:12px}.brand{display:flex;align-items:center;gap:14px;margin-bottom:18px;
padding-bottom:12px;border-bottom:3px solid #ec8219}.brand span{color:#b35c08;font-weight:600}
@media print{body{margin:0;max-width:none}h2{page-break-after:avoid}}
"""


_LOGO = base64.b64encode((Path(__file__).parent / "assets" / "globsit-logo.png").read_bytes()).decode()


def _e(v: Any) -> str:
    return escape(str(v)) if v not in (None, "") else "—"


def _when(iso: str | None) -> str:
    """'2026-09-30T10:56:00+00:00' -> '30/09/2026 10:56 UTC' (stored times are UTC)."""
    if not iso:
        return ""
    d = datetime.fromisoformat(iso)
    return d.strftime("%d/%m/%Y %H:%M") + " UTC"


def _badge(status: str) -> str:
    return f'<span class="badge {escape(status)}">{escape(STATUS_LABELS.get(status, status))}</span>'


def _evidence_html(items: list[dict[str, Any]], regulatory: bool) -> str:
    if not items:
        return '<p class="muted small">Nessuna citazione verificata.</p>'
    out = []
    for e in items:
        src = (f"{_e(e['title'] if 'title' in e else e['document_title'])} ({_e(e['document_id'])} "
               f"v{_e(e['document_version'])})" if regulatory else _e(e["document_title"]))
        out.append(f"<blockquote>«{_e(e['quote'])}»</blockquote><div class='muted small'>{src} · "
                   f"{_e(e['citation'])}</div>")
    return "".join(out)


def render_html(r: dict[str, Any]) -> str:
    a = r["analysis"]
    s = r["executive_summary"]
    doc_rows = "".join(
        f"<tr><td>{_e(d['filename'])}</td><td>{_e(d['type'])}</td>"
        f"<td>{_e(((d.get('catalog_code') or '') + ' – ' + (d.get('catalog_title') or '')) if d.get('catalog_code') else '')}</td>"  # noqa: E501
        f"<td>{_e(d['format'])}</td><td class='small'>{_e(d['checksum_sha256'])}"
        + ("".join(f"<div class='warn'>⚠ {escape(x)}</div>" for x in (d.get('anomalies') or [])))
        + (f"<div class='warn'>⚠ Incongruenza: {escape(d['mismatch'])}</div>" if d.get('mismatch') else "")
        + "</td></tr>" for d in a["documents"])
    src_rows = "".join(f"<li>{_e(x['title'])} — {_e(x['document_id'])} v{_e(x['version'])}</li>"
                       for x in a["regulatory_sources_cited"]) or "<li>—</li>"
    kpis = "".join(f"<div class='kpi'><b>{s[k.lower()]}</b>{_badge(k)}</div>" for k in STATUSES)
    matrix = "".join(
        f"<tr><td><b>{_e(f['requirement_id'])}</b>{(' · ' + escape(f['variant'])) if f['variant'] else ''}</td>"
        f"<td>{_e(f['title'])}</td><td>{_badge(f['status'])}{'<br><span class=small>da rivedere</span>' if f['needs_human_review'] else ''}</td>"  # noqa: E501
        f"<td class='small'>{_e(RELATION_LABELS.get(f.get('relation') or '', ''))}</td>"
        f"<td class='small'>{_e('; '.join(dict.fromkeys(e['citation'] for e in f['company_evidence'])))}</td>"
        f"<td class='small'>{_e('; '.join(f['missing_elements']))}</td>"
        f"<td class='small'>{_e(f['corrective_actions'][0] if f['corrective_actions'] else '')}</td>"
        f"<td class='small'>{_e('; '.join(dict.fromkeys(e['document_id'] + ', ' + e['citation'] for e in f['regulatory_evidence'])))}</td></tr>"  # noqa: E501
        for f in r["findings"])
    details = []
    for f in r["findings"]:
        review = f["human_review"]
        review_html = (
            f"<p><b>Revisione umana:</b> {escape(_review_label(f))}"
            f"{' — ' + escape(review['note']) if review['note'] else ''} <span class='muted small'>"
            f"({_e(review['reviewed_by'])}, {_e(_when(review['reviewed_at']))})</span></p>"
            if review["status"] != "pending" else
            (f"<p><b>Da rivedere:</b> {escape('; '.join(f['review_reasons']))}</p>" if f["needs_human_review"] else "")
        )
        engine = ("<p class='small muted'>Verifica automatica: " + escape("; ".join(f["engine_rules"])) + "</p>"
                  if f["engine_rules"] else "")
        extra = []
        if f.get("relation"):
            extra.append(f"<b>Relazione col documento:</b> {escape(RELATION_LABELS.get(f['relation'], f['relation']))}"
                         + (f" — {escape(f['relation_reason'])}" if f.get("relation_reason") else ""))
        if f.get("cause"):
            extra.append(f"<b>Causa:</b> {escape(f['cause'])}")
        if f.get("expected_documents"):
            extra.append("<b>Documenti previsti dal catalogo:</b> " + escape("; ".join(
                f"{d['code']} – {d['title']}" for d in f["expected_documents"])))
        t = f.get("temporal_check") or {}
        if t.get("requirement_temporal"):
            extra.append("<b>Validità temporale:</b> " + ("non dimostrata — " + escape("; ".join(t.get("reasons") or []))  # noqa: E501
                                                          if t.get("problem") else "nessuna anomalia"))
        ap = f.get("approval_check") or {}
        if ap.get("required"):
            extra.append(f"<b>Approvazione:</b> {escape(str(ap.get('act', '')).replace('_', ' '))}"
                         f"{' da ' + escape(ap['approver']) if ap.get('approver') else ''} — {escape(ap.get('reason', ''))}")  # noqa: E501
        if f.get("limitations"):
            extra.append("<b>Limitazioni dichiarate nel documento:</b> " + escape(" | ".join(f["limitations"][:3])))
        if f.get("confidence_label"):
            extra.append(f"<b>Affidabilità:</b> {escape(f['confidence_label'])}")
        engine += "<p class='small'>" + "<br>".join(extra) + "</p>" if extra else ""
        details.append(f"""
<div class="finding"><h3>{_e(f['requirement_id'])} — {_e(f['title'])} {_badge(f['status'])}</h3>
{"<p><b>Analisi non riuscita:</b> " + _e(f['error']) + "</p>" if f['outcome'] == 'failed' else ''}
<p><b>{_e(f['summary'])}</b></p><p>{_e(f['explanation'])}</p>{engine}{review_html}
<div class="cols"><div><h3>Requisito e fonte normativa</h3><p class="small">{_e(f['requirement_text'])}</p>
{_evidence_html(f['regulatory_evidence'], True)}</div>
<div><h3>Evidenze nel documento aziendale</h3>{_evidence_html(f['company_evidence'], False)}</div></div>
<p><b>Elementi coperti:</b> {_e('; '.join(f['covered_elements']))}<br>
<b>Elementi mancanti o parziali:</b> {_e('; '.join(f['missing_elements']))}</p>
{"<p><b>Azioni correttive:</b></p><ul>" + "".join(f"<li>{escape(x)}</li>" for x in f['corrective_actions']) + "</ul>" if f['corrective_actions'] else ''}
{"<p><b>Suggerimenti non obbligatori:</b></p><ul>" + "".join(f"<li>{escape(x)}</li>" for x in f['recommendations']) + "</ul>" if f.get('recommendations') else ''}
{"<p><b>Testo suggerito</b> <span class='muted small'>(i dati tra [PARENTESI QUADRE] vanno definiti dall'organizzazione)</span></p><pre>" + escape(f['suggested_text']) + "</pre>" if f['suggested_text'] else ''}
</div>""")  # noqa: E501
    return f"""<!doctype html><html lang="it"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>Report — {_e(a['title'])}</title>
<style>{_CSS}</style></head><body>
<header class="brand"><img src="data:image/png;base64,{_LOGO}" alt="Globsit" height="40">
<span>Analisi conformità NIS2</span></header>
<h1>Report di gap analysis NIS2 — {_e(a['title'])}</h1>
<p class="muted">{' · '.join(escape(x) for x in (a['company_name'], a['project_name']) if x)}
{' · ' if a['company_name'] or a['project_name'] else ''}profilo: soggetto {_e(a['entity_type'])} · report
v{r['version']} generato il {_e(_when(r['generated_at']))}</p>
<p class="disclaimer">{escape(r['disclaimer'])}</p>
<h2>Informazioni analisi</h2><dl>
<dt>ID analisi</dt><dd>{_e(a['id'])}</dd>
<dt>Ambito</dt><dd>{'intero corpus documentale' if a.get('analysis_mode') == 'CORPUS_ANALYSIS' else 'analisi di singoli documenti (l’assenza di evidenze che spettano ad altri documenti non è considerata mancanza)'}</dd>
<dt>Data di riferimento</dt><dd>{_e(a.get('analysis_date'))}</dd><dt>Data analisi</dt><dd>{_e(_when(a['analyzed_at']))}</dd>
<dt>Modello LLM</dt><dd>{_e(a['llm_model'])}</dd><dt>Modello di embedding</dt><dd>{_e(a['embedding_model'])}</dd>
<dt>Versione Knowledge Base</dt><dd>impronta {_e(a['kb_fingerprint'])}</dd>
<dt>Requirements Engine</dt><dd>v{_e(a['engine_version'])}</dd>
<dt>Prompt</dt><dd>{_e(', '.join(p['prompt_id'] + ' v' + p['version'] for p in a['prompts']))}</dd></dl>
<h3 style="margin-top:14px">Documenti analizzati</h3>
<table><tr><th>File</th><th>Tipologia</th><th>Documento del catalogo</th><th>Formato</th><th>SHA-256 / anomalie</th></tr>{doc_rows}</table>
<h3 style="margin-top:14px">Fonti normative citate</h3><ul>{src_rows}</ul>
<h2>Executive summary</h2><p>Requisiti analizzati: <b>{s['requirements_analyzed']}</b> · da rivedere:
<b>{s['needs_human_review']}</b> · revisionati da una persona: <b>{s['human_reviewed']}</b>{' · analisi non riuscite: <b>' + str(s['failed']) + '</b>' if s['failed'] else ''}</p>
<div class="kpis">{kpis}</div>
<h2>Matrice dei requisiti</h2><table><tr><th>Requisito</th><th>Titolo</th><th>Stato</th><th>Relazione</th><th>Evidenza aziendale</th>
<th>Elemento mancante</th><th>Azione correttiva</th><th>Fonte normativa</th></tr>{matrix}</table>
<h2>Dettaglio dei requisiti</h2>{''.join(details)}
<p class="muted small">Report generato localmente (NIS2 Document Compliance Analysis Engine, report v{REPORT_VERSION}).
{escape(r['disclaimer'])}</p></body></html>"""  # noqa: E501


# ------------------------------------------------------------------------------ generation
def generate_report(session: Any, storage: Any, a: Analysis, *, reason: str) -> Any:
    """Build a new report version, write its files and record it (caller commits)."""
    from app.models.analysis import Report
    from app.models.enums import AuditEventType
    from app.models.knowledge import utcnow
    from app.services.audit import record_event

    version = max((r.version for r in a.reports), default=0) + 1
    now = utcnow()
    content = build_report(a, version=version, generated_at=now)
    html_name, csv_name = f"{a.id}-v{version}.html", f"{a.id}-v{version}.csv"
    storage.write_report(html_name, render_html(content))
    storage.write_report(csv_name, render_csv(content))
    report = Report(analysis_id=a.id, version=version, generator_version=REPORT_VERSION, reason=reason,
                    content=content, html_filename=html_name, csv_filename=csv_name, created_at=now)
    a.reports.append(report)
    record_event(session, AuditEventType.REPORT_GENERATED, entity_type="analysis", entity_id=a.id,
                 details={"version": version, "reason": reason, "summary": content["executive_summary"]})
    return report


def summary_counts(a: Analysis) -> dict[str, Any]:
    """Counts by effective status (human decision when overridden)."""
    counts = Counter(f.effective_status for f in a.findings)
    return {"findings": dict(counts),
            "needs_review": sum(1 for f in a.findings if f.needs_human_review and f.review_status == "pending"),
            "human_reviewed": sum(1 for f in a.findings if f.review_status != "pending")}
