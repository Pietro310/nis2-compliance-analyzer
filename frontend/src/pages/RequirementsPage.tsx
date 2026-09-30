import { useState } from "react";
import { Link } from "react-router-dom";
import { ErrorNotice } from "../components/common/ErrorNotice";
import { Field } from "../components/common/Field";
import { JobProgress } from "../components/requirements/JobProgress";
import { StatusBadge } from "../components/status/StatusBadge";
import { useResource } from "../hooks/useResource";
import { ApiError } from "../services/apiClient";
import { PROPOSE_JOB, type RequirementFilters, requirementsService } from "../services/requirementsService";
import type { CatalogImport } from "../types/requirements";
import { formatDateTime } from "../utils/format";
import { HelpTip } from "../components/common/HelpTip";

const FUNCTIONS: [string, string][] = [["GV", "Governo"], ["ID", "Identificazione"], ["PR", "Protezione"],
  ["DE", "Rilevamento"], ["RS", "Risposta"], ["RC", "Ripristino"]];

export function RequirementsPage() {
  const [filters, setFilters] = useState<RequirementFilters>({});
  const list = useResource((s) => requirementsService.list(filters, s), [JSON.stringify(filters)]);
  const stats = useResource((s) => requirementsService.stats(s), [list.data]);
  const jobs = useResource((s) => requirementsService.jobs(PROPOSE_JOB, s), [],
    { pollWhile: (j) => j.some((x) => x.status === "QUEUED" || x.status === "RUNNING") });
  const [error, setError] = useState<ApiError | null>(null);
  const [report, setReport] = useState<CatalogImport | null>(null);
  const [busy, setBusy] = useState(false);
  const activeJob = jobs.data?.find((j) => j.status === "QUEUED" || j.status === "RUNNING");
  const lastJob = jobs.data?.[0];

  const act = async (fn: () => Promise<unknown>) => {
    setBusy(true);
    setError(null);
    try {
      await fn();
      await Promise.all([list.refresh(), jobs.refresh()]);
    } catch (err) {
      setError(err instanceof ApiError ? err : new ApiError(String(err), "UNKNOWN", 0));
    } finally {
      setBusy(false);
    }
  };
  const set = (k: keyof RequirementFilters, v: string) => setFilters({ ...filters, [k]: v || undefined });
  const s = stats.data;

  return (
    <div className="page">
      <header className="page__header">
        <div>
          <h1 className="page__title">Requisiti NIS2 <HelpTip>L'elenco completo di ciò che la normativa chiede, un
            requisito per ogni punto delle misure di sicurezza ACN. Viene creato automaticamente dai documenti ufficiali
            con «Aggiorna dalla normativa». Per ogni requisito si possono definire gli «elementi obbligatori» (le cose
            precise da trovare nei documenti): l'IA può proporli, ma diventano affidabili solo dopo che una persona li
            conferma.</HelpTip></h1>
          <p className="page__subtitle">Cosa chiede la normativa, punto per punto. Testi e riferimenti arrivano dai
            documenti ufficiali.</p>
        </div>
        <div className="actions">
          <button className="button" disabled={busy} onClick={() => void act(async () => setReport(await requirementsService.importCatalog()))}>
            Aggiorna dalla normativa
          </button>
          <button className="button" disabled={busy || !!activeJob}
            title="Propone elementi per i requisiti che non ne hanno (mai quelli già validati)"
            onClick={() => void act(async () => {
              if (!window.confirm("L'IA proporrà gli elementi per tutti i requisiti che ne sono privi: può richiedere "
                + "circa un'ora, un requisito alla volta. Le proposte andranno poi confermate da una persona. Procedere?")) return;
              await requirementsService.propose({ only_missing: true, entity_type: filters.entity_type });
            })}>
            Proponi elementi con l'IA
          </button>
        </div>
      </header>

      {error && <ErrorNotice error={error} title="Operazione non riuscita" />}
      {s && s.sources_changed_since_import.length > 0 && (
        <p className="notice notice--warning">Fonti aggiornate dopo l'ultimo import: {s.sources_changed_since_import.join(", ")}.
          Premere "Aggiorna dal Knowledge Base".</p>
      )}
      {report && (
        <p className="notice notice--info">Import: {report.created} nuovi, {report.updated} aggiornati, {report.unchanged} invariati,
          {" "}{report.deactivated} disattivati, {report.needs_revalidation} da rivalidare.
          {report.warnings.length > 0 && ` Avvisi: ${report.warnings.join(" · ")}`}</p>
      )}
      {(activeJob || lastJob) && (
        <section className="card card--padded">
          <h2 className="section-title">Proposta elementi con l'IA <HelpTip>L'intelligenza artificiale scompone i requisiti nei singoli obblighi da cercare nei documenti. Le proposte vanno poi confermate da una persona nella scheda di ogni requisito.</HelpTip></h2>
          <p className="muted small">Circa 20–90 secondi per requisito sul Mac mini; un'inferenza alla volta. Le proposte restano
            "da validare" finché una persona non le conferma.</p>
          <JobProgress job={(activeJob ?? lastJob)!}
            onCancel={activeJob ? () => void act(() => requirementsService.cancelJob(activeJob.id)) : undefined} />
        </section>
      )}

      {s && (
        <div className="summary">
          <div className="summary__item"><div className="summary__value">{s.active}</div><div className="summary__label">Requisiti attivi</div></div>
          <div className="summary__item"><div className="summary__value">{s.applicable_essenziale}</div><div className="summary__label">Applicabili agli essenziali</div></div>
          <div className="summary__item"><div className="summary__value">{s.applicable_importante}</div><div className="summary__label">Applicabili agli importanti</div></div>
          <div className="summary__item"><div className="summary__value">{s.by_elements_status.validated ?? 0}</div><div className="summary__label">Elementi validati</div></div>
          <div className="summary__item"><div className="summary__value">{s.by_elements_status.draft ?? 0}</div><div className="summary__label">Da validare</div></div>
          <div className="summary__item summary__item--warn"><div className="summary__value">{s.by_elements_status.needs_revalidation ?? 0}</div><div className="summary__label">Da rivalidare</div></div>
          <div className="summary__meta muted">Ultimo import: {formatDateTime(s.last_import_at)}</div>
        </div>
      )}

      <section className="card card--padded">
        <div className="form-grid">
          <Field label="Cerca"><input placeholder="codice o testo" onChange={(e) => set("q", e.target.value)} /></Field>
          <Field label="Tipo di soggetto">
            <select onChange={(e) => set("entity_type", e.target.value)}>
              <option value="">Tutti</option><option value="essenziale">Essenziali</option><option value="importante">Importanti</option>
            </select>
          </Field>
          <Field label="Funzione">
            <select onChange={(e) => set("function_code", e.target.value)}>
              <option value="">Tutte</option>{FUNCTIONS.map(([c, l]) => <option key={c} value={c}>{c} · {l}</option>)}
            </select>
          </Field>
          <Field label="Stato elementi">
            <select onChange={(e) => set("elements_status", e.target.value)}>
              <option value="">Tutti</option><option value="none">Senza elementi</option><option value="draft">Da validare</option>
              <option value="validated">Validati</option><option value="needs_revalidation">Da rivalidare</option>
            </select>
          </Field>
        </div>
      </section>

      {list.error && <ErrorNotice error={list.error} />}
      {list.data && list.data.length === 0 && (
        <p className="notice notice--warning">Catalogo vuoto: premere "Aggiorna dal Knowledge Base" (servono le fonti XLSX ACN indicizzate).</p>
      )}
      {list.data && list.data.length > 0 && (
        <section className="card">
          <table className="table table--hover">
            <thead><tr><th>Requisito</th><th>Testo</th><th>Applicabilità</th><th>Fonte</th><th>Elementi</th></tr></thead>
            <tbody>
              {list.data.map((r) => (
                <tr key={r.id}>
                  <td className="nowrap">
                    <Link to={`/requirements/${r.id}`} className="table__link mono">{r.requirement_id}</Link>
                    {r.variant && <div className="muted small">variante {r.variant}</div>}
                    <div className="muted small">{r.category_code}</div>
                  </td>
                  <td>{r.title}<div className="muted small">{r.category_name}</div></td>
                  <td className="small">{r.entity_types.join(", ")}</td>
                  <td className="small muted">{r.source_citation}</td>
                  <td className="nowrap">
                    <StatusBadge status={`el_${r.elements_status}`} />
                    <div className="muted small">{r.mandatory_count} obbl. · {r.evidence_count} evid.</div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>
      )}
    </div>
  );
}
