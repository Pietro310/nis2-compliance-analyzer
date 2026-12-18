import { useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { AnalysisProgress } from "../components/analysis/AnalysisProgress";
import { DocumentPanel } from "../components/analysis/DocumentPanel";
import { FindingsList } from "../components/analysis/FindingsList";
import { RequirementsSelection } from "../components/analysis/RequirementsSelection";
import { ErrorNotice } from "../components/common/ErrorNotice";
import { Icon } from "../components/common/Icon";
import { PageHeader, SectionTitle } from "../components/common/PageHeader";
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

  const phase: 1 | 2 | 3 | 4 = a.status === "COMPLETED" || a.status === "ANALYZED" ? 4
    : a.analysis_requested_at ? 3 : a.prepared_at ? 2 : 1;
  const minutes = Math.max(1, Math.round(((s.selected ?? 0) * 50) / 60));
  const latest = reports.data?.[0];
  const runButton = a.can_run_requirements && (
    <button className="button button--primary button--large" disabled={busy}
      onClick={() => void act(async () => detail.setData(await analysisService.run(a.id)))}>
      {a.analysis_requested_at ? "Ripeti la verifica" : "Avvia la verifica"} di {s.selected ?? 0} requisiti
    </button>
  );
  const selection = reqs.data && reqs.data.length > 0 && (
    <RequirementsSelection rows={reqs.data}
      editable={!!a.prepared_at && ["PREPARED", "ANALYZED", "COMPLETED", "FAILED", "CANCELLED"].includes(a.status) && !busy}
      onToggle={(r, v) => void toggle(r, v)} />
  );

  return (
    <div className="page">
      <PageHeader
        back={{ to: "/analyses", label: "Le mie analisi" }}
        title={a.title}
        subtitle={<>{[a.company_name, a.project_name].filter(Boolean).join(" · ")}
          {(a.company_name || a.project_name) && " · "}{ENTITY_LABELS[a.entity_type]} ·{" "}
          {a.analysis_mode === "CORPUS_ANALYSIS" ? "tutta la documentazione" : "analisi di singoli documenti"}
          {a.analysis_date && ` · data di analisi ${new Date(a.analysis_date).toLocaleDateString("it-IT")}`}
          {" "}· creata {formatDateTime(a.created_at)}</>}
        help={<>Qui segui un'analisi dall'inizio alla fine. La barra dei passi mostra a che punto sei; il riquadro
          arancione ti dice cosa fare adesso. Più in basso trovi i risultati, i documenti analizzati e, chiusi, i
          dettagli tecnici.</>}
        actions={<>
          <StatusBadge status={a.status} />
          {active && !a.cancel_requested && (
            <button className="button button--small" disabled={busy}
              onClick={() => void act(async () => detail.setData(await analysisService.cancel(a.id)))}>Interrompi</button>)}
          {!active && <button className="button button--small button--danger" disabled={busy} onClick={() => void remove()}>Elimina</button>}
        </>}
      />

      <Journey phase={phase} failed={a.status === "FAILED" || a.status === "CANCELLED"} />
      {error && <ErrorNotice error={error} title="Operazione non riuscita" />}

      {/* ------------------------------------------------ what to do now */}
      <section className="next-step">
        {active && (<>
          <SectionTitle help={<>Puoi chiudere questa pagina: il lavoro continua sul computer e ritrovi l'analisi in «Le
            mie analisi». Il sistema lavora su un requisito alla volta.</>}>
            {a.analysis_requested_at ? "Verifica in corso…" : "Lettura dei documenti in corso…"}</SectionTitle>
          <AnalysisProgress analysis={a} />
        </>)}
        {a.status === "PREPARED" && (<>
          <SectionTitle help={<>Il sistema ha letto i documenti e ha proposto i requisiti NIS2 che sembrano trattati.
            Puoi aggiungerne o toglierne con le caselle nell'elenco qui sotto. Poi avvia la verifica: per ogni requisito
            l'intelligenza artificiale confronta il tuo documento con la normativa.</>}>
            Adesso: controlla i requisiti proposti e avvia la verifica</SectionTitle>
          <p>Abbiamo trovato <strong>{s.candidates ?? 0} requisiti pertinenti</strong> su {s.applicable_requirements ?? 0}
            {" "}applicabili alla tua azienda. Sono già selezionati: se ti va bene, avvia la verifica (circa {minutes} minuti).</p>
          <div className="actions">{runButton}</div>
        </>)}
        {phase === 4 && !active && (<>
          <SectionTitle help={<>Il report riassume l'esito di ogni requisito, con le prove trovate nel documento, cosa
            manca e cosa fare. Si apre in una nuova scheda: per il PDF usa «Stampa → Salva come PDF». Il file CSV si apre
            con Excel.</>}>{a.status === "COMPLETED" ? "Fatto! Il report è pronto" : "Verifica completata"}</SectionTitle>
          <p>{s.needs_review ? <>Controlla i <strong>{s.needs_review} risultati «da rivedere»</strong> nell'elenco qui sotto:
            l'ultima parola spetta sempre a una persona.</> : "Tutti i risultati sono stati revisionati."}</p>
          <div className="actions">
            {latest && <>
              <a className="button button--primary button--large" href={latest.html_url} target="_blank" rel="noreferrer">
                <Icon name="report" /> Apri il report</a>
              <a className="button" href={`${latest.html_url}&download=true`}>Scarica (HTML/PDF)</a>
              <a className="button" href={latest.csv_url}>Scarica per Excel (CSV)</a>
            </>}
            {!latest && <button className="button button--primary" disabled={busy} onClick={() => void act(async () => {
              await analysisService.generateReport(a.id);
              void detail.refresh();
              void reports.refresh();
            })}>Crea il report</button>}
          </div>
          {latest && <p className="muted small">Versione {latest.version} del {formatDateTime(latest.created_at)}
            {" "}({REPORT_REASONS[latest.reason]}). Si aggiorna da solo a ogni revisione.
            {reports.data && reports.data.length > 1 && <> Versioni precedenti: {reports.data.slice(1).map((r) => (
              <a key={r.id} href={r.html_url} target="_blank" rel="noreferrer"> v{r.version}</a>))}.</>}</p>}
        </>)}
        {(a.status === "FAILED" || a.status === "CANCELLED") && (<>
          <SectionTitle help={<>Se il problema dipende da un servizio non attivo (ad esempio il modello di intelligenza
            artificiale), controlla «Stato del sistema» nella pagina iniziale e poi riprova.</>}>
            {a.status === "FAILED" ? "Qualcosa è andato storto" : "Analisi interrotta"}</SectionTitle>
          <p>{a.status === "FAILED" ? a.error_message : a.progress_message}</p>
          <div className="actions">
            <button className="button button--primary" disabled={busy}
              onClick={() => void act(async () => detail.setData(await analysisService.retry(a.id)))}>Riprova</button>
          </div>
        </>)}
      </section>

      {s.warnings && s.warnings.length > 0 && (
        <section className="notice notice--warning"><strong>Da sapere:</strong>
          <ul>{s.warnings.map((w) => <li key={w}>{w}</li>)}</ul></section>
      )}

      {/* ------------------------------------------------ results */}
      {s.findings && Object.keys(s.findings).length > 0 && (
        <div className="summary">
          {(["CONFORME", "PARZIALE", "MANCANTE", "NON_APPLICABILE", "NON_DETERMINABILE"] as const).map((k) => (
            <div key={k} className="summary__item"><div className="summary__value">{s.findings?.[k] ?? 0}</div>
              <div className="summary__label"><StatusBadge status={k} /></div></div>
          ))}
          {s.needs_review != null && <div className="summary__item summary__item--warn"><div className="summary__value">{s.needs_review}</div>
            <div className="summary__label">Da rivedere</div></div>}
        </div>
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

      {reqs.error && <ErrorNotice error={reqs.error} />}
      {phase === 2 ? selection : selection && (
        <details className="card card--padded fold">
          <summary><strong>Requisiti verificati</strong> <span className="muted">— modifica la selezione e ripeti la verifica</span></summary>
          {runButton && <div className="actions" style={{ margin: "12px 0" }}>{runButton}</div>}
          {selection}
        </details>
      )}

      <div className="section-head">
        <SectionTitle help={<>I documenti che hai caricato: che tipo di documento sembrano, quali temi di sicurezza
          trattano (con la frase del documento che lo dimostra) e com'è organizzato il testo.</>}>
          Documenti analizzati</SectionTitle>
      </div>
      {a.documents.map((d) => <DocumentPanel key={d.document.id} item={d} />)}

      <details className="card card--padded fold">
        <summary><strong>Dettagli tecnici</strong> <span className="muted">— per chi deve verificare come è stata fatta l'analisi</span></summary>
        {s.applicable_requirements != null && (
          <div className="summary">
            <div className="summary__item"><div className="summary__value">{s.documents_usable}/{s.documents}</div><div className="summary__label">Documenti leggibili</div></div>
            <div className="summary__item"><div className="summary__value">{s.chunks}</div><div className="summary__label">Passaggi estratti</div></div>
            <div className="summary__item"><div className="summary__value">{s.applicable_requirements}</div><div className="summary__label">Requisiti applicabili</div></div>
            <div className="summary__item"><div className="summary__value">{s.candidates}</div><div className="summary__label">Proposti</div></div>
            <div className="summary__item"><div className="summary__value">{s.selected}</div><div className="summary__label">Selezionati</div></div>
          </div>
        )}
        <h3>Tracciabilità</h3>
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
        <h3>Registro delle operazioni (audit)</h3>
        {events.data && <AuditTimeline events={events.data} />}
      </details>
    </div>
  );
}

const JOURNEY = ["Lettura dei documenti", "Scelta dei requisiti", "Verifica", "Report"];

/** Where the analysis is, in four plain steps. */
function Journey({ phase, failed }: { phase: 1 | 2 | 3 | 4; failed: boolean }) {
  return (
    <ol className="journey" aria-label="Avanzamento dell'analisi">
      {JOURNEY.map((label, i) => {
        const n = i + 1;
        const state = n < phase || (n === 4 && phase === 4) ? "done" : n === phase ? (failed ? "failed" : "current") : "todo";
        return (
          <li key={label} className={`journey__step journey__step--${state}`} aria-current={n === phase ? "step" : undefined}>
            <span className="journey__n">{state === "done" ? "✓" : n}</span>{label}
          </li>
        );
      })}
    </ol>
  );
}
