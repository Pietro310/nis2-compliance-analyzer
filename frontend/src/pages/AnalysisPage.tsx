import { useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { AnalysisProgress } from "../components/analysis/AnalysisProgress";
import { DocumentPanel } from "../components/analysis/DocumentPanel";
import { FindingsList } from "../components/analysis/FindingsList";
import { RequirementsSelection } from "../components/analysis/RequirementsSelection";
import { ErrorNotice } from "../components/common/ErrorNotice";
import { AuditTimeline } from "../components/kb/AuditTimeline";
import { StatusBadge } from "../components/status/StatusBadge";
import { useResource } from "../hooks/useResource";
import { analysisService } from "../services/analysisService";
import { ApiError } from "../services/apiClient";
import { ACTIVE_ANALYSIS_STATES, type AnalysisRequirement } from "../types/analysis";
import { formatDateTime } from "../utils/format";
import { ENTITY_LABELS, STAGE_LABELS } from "../utils/labels";

const REPORT_REASONS: Record<string, string> = {
  analysis_completed: "fine analisi", human_review: "dopo una revisione", manual: "generato manualmente",
};

export function AnalysisPage() {
  const { analysisId = "" } = useParams();
  const navigate = useNavigate();
  const detail = useResource((s) => analysisService.get(analysisId, s), [analysisId], {
    pollWhile: (a) => ACTIVE_ANALYSIS_STATES.includes(a.status),
  });
  const a = detail.data;
  const status = a?.status;
  // Reload dependent data when the status changes (e.g. DISCOVERING -> PREPARED).
  const reqs = useResource((s) => analysisService.requirements(analysisId, s), [analysisId, status]);
  const events = useResource((s) => analysisService.events(analysisId, s), [analysisId, status]);
  const progressDone = a?.summary.progress?.done;
  const findings = useResource((s) => analysisService.findings(analysisId, s), [analysisId, status, progressDone]);
  const reports = useResource((s) => analysisService.reports(analysisId, s), [analysisId, status]);
  const [error, setError] = useState<ApiError | null>(null);
  const [busy, setBusy] = useState(false);

  const act = async (fn: () => Promise<unknown>) => {
    setBusy(true);
    setError(null);
    try {
      await fn();
    } catch (err) {
      setError(err instanceof ApiError ? err : new ApiError(String(err), "UNKNOWN", 0));
    } finally {
      setBusy(false);
    }
  };

  if (detail.error) return <div className="page"><ErrorNotice error={detail.error} /></div>;
  if (!a) return <div className="page"><p className="muted">Caricamento…</p></div>;
  const active = ACTIVE_ANALYSIS_STATES.includes(a.status);
  const s = a.summary;

  const toggle = (row: AnalysisRequirement, selected: boolean) => act(async () => {
    reqs.setData(await analysisService.updateSelection(a.id, [{ id: row.id, selected }]));
    void detail.refresh();
    void events.refresh();
  });
  const remove = () => act(async () => {
    if (!window.confirm("Eliminare l'analisi, i documenti caricati e tutti i dati estratti? L'operazione non è reversibile "
      + "(resta solo il registro di audit).")) return;
    await analysisService.remove(a.id);
    navigate("/analyses");
  });

  return (
    <div className="page">
      <header className="page__header">
        <div>
          <p className="breadcrumb"><Link to="/analyses">Analisi</Link> ›</p>
          <h1>{a.title}</h1>
          <p className="muted">{[a.company_name, a.project_name].filter(Boolean).join(" · ")}
            {(a.company_name || a.project_name) && " · "}{ENTITY_LABELS[a.entity_type]}
            {a.sectors.length > 0 && ` · settori: ${a.sectors.join(", ")}`} · creata {formatDateTime(a.created_at)}</p>
        </div>
        <div className="actions">
          <StatusBadge status={a.status} />
          {active && !a.cancel_requested && (
            <button className="button button--small" disabled={busy}
              onClick={() => void act(async () => detail.setData(await analysisService.cancel(a.id)))}>Annulla</button>)}
          {(a.status === "FAILED" || a.status === "CANCELLED") && (
            <button className="button button--small" disabled={busy}
              onClick={() => void act(async () => detail.setData(await analysisService.retry(a.id)))}>Rilancia</button>)}
          {!active && <button className="button button--small button--danger" disabled={busy} onClick={() => void remove()}>Elimina</button>}
        </div>
      </header>

      {error && <ErrorNotice error={error} title="Operazione non riuscita" />}
      {active && (
        <section className="card card--padded"><h2>Avanzamento</h2><AnalysisProgress analysis={a} /></section>
      )}
      {a.status === "FAILED" && (
        <section className="notice notice--danger" role="alert">
          <h2 className="notice__title">Analisi non riuscita{a.stage ? ` (${STAGE_LABELS[a.stage] ?? a.stage})` : ""}</h2>
          <p>{a.error_message}</p>
          {a.error_code && <p className="mono muted">codice: {a.error_code}</p>}
        </section>
      )}
      {a.status === "CANCELLED" && <p className="notice notice--info">{a.progress_message}</p>}
      {s.warnings && s.warnings.length > 0 && (
        <section className="notice notice--warning"><ul>{s.warnings.map((w) => <li key={w}>{w}</li>)}</ul></section>
      )}
      {a.status === "PREPARED" && (
        <section className="notice notice--info analysis-pending">
          <h2 className="notice__title">Pre-analisi completata</h2>
          <p>Documenti elaborati e requisiti pertinenti proposti. Verificare la selezione qui sotto, poi avviare l'analisi
            requisito per requisito: per ciascuno il sistema recupera le fonti normative dalla Knowledge Base e le evidenze
            dai documenti, e {a.llm_model} ne valuta la copertura.</p>
        </section>
      )}
      {a.can_run_requirements && (
        <div className="actions">
          <button className="button button--primary" disabled={busy}
            onClick={() => void act(async () => detail.setData(await analysisService.run(a.id)))}>
            {a.analysis_requested_at ? "Ripeti l'analisi dei requisiti" : "Avvia l'analisi dei requisiti"} ({s.selected ?? 0})
          </button>
          <span className="muted small">Circa {Math.max(1, Math.round(((s.selected ?? 0) * 45) / 60))} minuti stimati
            {a.analysis_requested_at && a.status === "ANALYZED" ? " · i risultati attuali verranno sostituiti" : ""}.</span>
        </div>
      )}
      {(a.status === "ANALYZED" || a.status === "COMPLETED") && (
        <section className="notice notice--info">
          <h2 className="notice__title">{a.status === "COMPLETED" ? "Analisi completata" : "Analisi dei requisiti completata"}</h2>
          <p>{a.progress_message} Ogni esito è verificato dal Requirements Engine; dove il modello era meno prudente è stato
            corretto (indicato in tabella). Revisionare gli esiti «da rivedere»: la decisione finale spetta a una persona.</p>
        </section>
      )}
      {s.findings && Object.keys(s.findings).length > 0 && (
        <div className="summary">
          {(["CONFORME", "PARZIALE", "MANCANTE", "NON_APPLICABILE", "NON_DETERMINABILE"] as const).map((k) => (
            <div key={k} className="summary__item"><div className="summary__value">{s.findings?.[k] ?? 0}</div>
              <div className="summary__label"><StatusBadge status={k} /></div></div>
          ))}
          {s.needs_review != null && <div className="summary__item summary__item--warn"><div className="summary__value">{s.needs_review}</div>
            <div className="summary__label">Da rivedere</div></div>}
          {s.human_reviewed != null && <div className="summary__item"><div className="summary__value">{s.human_reviewed}</div>
            <div className="summary__label">Revisionati</div></div>}
        </div>
      )}
      {(a.status === "COMPLETED" || a.status === "ANALYZED") && (
        <section className="card card--padded">
          <div className="card__title-row">
            <h2>Report</h2>
            <div className="actions">
              {reports.data?.[0] && <>
                <a className="button button--primary" href={reports.data[0].html_url} target="_blank" rel="noreferrer">Apri report</a>
                <a className="button" href={`${reports.data[0].html_url}&download=true`}>Scarica HTML</a>
                <a className="button" href={reports.data[0].csv_url}>Scarica CSV (matrice)</a>
              </>}
              <button className="button" disabled={busy} onClick={() => void act(async () => {
                await analysisService.generateReport(a.id);
                void detail.refresh();
                void reports.refresh();
              })}>{reports.data?.length ? "Rigenera" : "Genera report"}</button>
            </div>
          </div>
          {reports.data && reports.data.length === 0 && <p className="muted">Nessun report generato.</p>}
          {reports.data?.[0] && (
            <p className="muted small">Versione {reports.data[0].version} del {formatDateTime(reports.data[0].created_at)}
              {" "}({REPORT_REASONS[reports.data[0].reason]}). Il report si aggiorna automaticamente a ogni revisione; per il PDF
              aprirlo e usare «Stampa → Salva come PDF».
              {reports.data.length > 1 && <> Versioni precedenti: {reports.data.slice(1).map((r) => (
                <a key={r.id} href={r.html_url} target="_blank" rel="noreferrer"> v{r.version}</a>))}.</>}</p>
          )}
        </section>
      )}
      {findings.data && findings.data.length > 0 && (
        <FindingsList findings={findings.data} analysisId={a.id}
          editable={a.status === "COMPLETED" || a.status === "ANALYZED"}
          onChange={(f) => {
            findings.setData((prev) => prev?.map((x) => (x.id === f.id ? f : x)) ?? prev);
            void detail.refresh();
            void reports.refresh();
            void events.refresh();
          }} />
      )}

      {s.applicable_requirements != null && (
        <div className="summary">
          <div className="summary__item"><div className="summary__value">{s.documents_usable}/{s.documents}</div><div className="summary__label">Documenti analizzabili</div></div>
          <div className="summary__item"><div className="summary__value">{s.chunks}</div><div className="summary__label">Evidenze estratte</div></div>
          <div className="summary__item"><div className="summary__value">{s.applicable_requirements}</div><div className="summary__label">Requisiti applicabili</div></div>
          <div className="summary__item"><div className="summary__value">{s.candidates}</div><div className="summary__label">Proposti come pertinenti</div></div>
          <div className="summary__item"><div className="summary__value">{s.selected}</div><div className="summary__label">Selezionati</div></div>
          <div className="summary__meta muted">Temi: {s.topics && s.topics.length ? s.topics.map((t) => `${t})`).join(" ") : "—"}</div>
        </div>
      )}

      <h2>Documenti</h2>
      {a.documents.map((d) => <DocumentPanel key={d.document.id} item={d} />)}

      {reqs.error && <ErrorNotice error={reqs.error} />}
      {reqs.data && reqs.data.length > 0 && (
        <RequirementsSelection rows={reqs.data}
          editable={!!a.prepared_at && ["PREPARED", "ANALYZED", "FAILED", "CANCELLED"].includes(a.status) && !busy} onToggle={(r, v) => void toggle(r, v)} />
      )}

      <section className="card card--padded">
        <h2>Tracciabilità</h2>
        <dl className="props">
          <dt>Modello LLM</dt><dd>{a.llm_model ?? "—"}</dd>
          <dt>Embedding</dt><dd>{a.embedding_model ?? "—"}</dd>
          <dt>Knowledge Base</dt><dd>impronta <span className="mono">{a.kb_fingerprint ?? "—"}</span>
            {a.parameters.kb_usable_sources != null && ` · ${String(a.parameters.kb_usable_sources)} fonti utilizzabili`}</dd>
          <dt>Catalogo</dt><dd>{a.catalog_info.applicable ?? "—"} requisiti applicabili · ultimo import {formatDateTime(a.catalog_info.last_import_at)}</dd>
          <dt>Prompt</dt><dd>{a.prompts.length ? a.prompts.map((p) => (
            <span key={p.sha256} className="mono small">{p.prompt_id} v{p.version} ({p.sha256.slice(0, 10)}…) </span>)) : "—"}</dd>
          <dt>Parametri</dt><dd className="mono small">{Object.entries(a.parameters).filter(([k]) => k !== "kb_usable_sources")
            .map(([k, v]) => `${k}=${JSON.stringify(v)}`).join(" · ") || "—"}</dd>
          <dt>Tempi</dt><dd className="small">{Object.entries(a.step_durations_ms).map(([k, v]) =>
            `${STAGE_LABELS[k] ?? k}: ${(v / 1000).toFixed(1)} s`).join(" · ") || "—"}
            {a.started_at && ` · avviata ${formatDateTime(a.started_at)}`}{a.prepared_at && ` · pronta ${formatDateTime(a.prepared_at)}`}</dd>
        </dl>
      </section>

      <section className="card card--padded">
        <h2>Registro di audit</h2>
        {events.data && <AuditTimeline events={events.data} />}
      </section>
    </div>
  );
}
