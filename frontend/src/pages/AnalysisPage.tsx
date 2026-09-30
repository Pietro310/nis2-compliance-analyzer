import { useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { AnalysisProgress } from "../components/analysis/AnalysisProgress";
import { DocumentPanel } from "../components/analysis/DocumentPanel";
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
          <p>Documenti elaborati e requisiti pertinenti proposti. Verificare la selezione qui sotto: sarà l'insieme dei
            requisiti da analizzare uno per uno (retrieval normativo e valutazione con {a.llm_model}).</p>
          <p className="small">L'analisi requisito per requisito non è ancora disponibile in questa versione
            (fase 8 dello sviluppo): nessuna valutazione di conformità è stata prodotta.</p>
        </section>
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
        <RequirementsSelection rows={reqs.data} editable={a.status === "PREPARED" && !busy} onToggle={(r, v) => void toggle(r, v)} />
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
