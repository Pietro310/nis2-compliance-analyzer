import { type FormEvent, useState } from "react";
import { ErrorNotice } from "../components/common/ErrorNotice";
import { Field } from "../components/common/Field";
import { RetrievalDebugView } from "../components/rag/RetrievalDebugView";
import { useResource } from "../hooks/useResource";
import { ApiError } from "../services/apiClient";
import { ragService } from "../services/ragService";
import type { EntityType } from "../types/knowledge";
import type { RetrievalDebug, RetrievedChunk } from "../types/rag";
import { formatDateTime } from "../utils/format";
import { HelpTip } from "../components/common/HelpTip";

interface View {
  results: RetrievedChunk[];
  context: string;
  debug: RetrievalDebug;
  identifiers: string[];
  label: string;
}

/** Developer tool: inspect the hybrid retrieval step by step (spec §53). Hidden unless DEBUG_RAG=true. */
export function RagDebugPage() {
  const [query, setQuery] = useState("");
  const [entity, setEntity] = useState<EntityType | "">("");
  const [includeUnvalidated, setIncludeUnvalidated] = useState(false);
  const [includeInactive, setIncludeInactive] = useState(false);
  const [view, setView] = useState<View | null>(null);
  const [error, setError] = useState<ApiError | null>(null);
  const [busy, setBusy] = useState(false);
  const traces = useResource((s) => ragService.traces(s), [view]);

  const run = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const r = await ragService.search(query, {
        entity_type: entity || null, include_unvalidated: includeUnvalidated, include_inactive: includeInactive,
      });
      if (r.debug) setView({ results: r.results, context: r.context, debug: r.debug,
        identifiers: r.detected_identifiers, label: `traccia #${r.trace_id}` });
    } catch (err) {
      setError(err instanceof ApiError ? err : new ApiError(String(err), "UNKNOWN", 0));
    } finally {
      setBusy(false);
    }
  };

  const openTrace = async (id: number) => {
    setError(null);
    try {
      const t = await ragService.trace(id);
      setQuery(t.query);
      setView({ results: t.trace.results ?? [], context: t.trace.context ?? "", debug: t.trace,
        identifiers: t.trace.requirement_codes, label: `traccia #${t.id} · ${formatDateTime(t.created_at)}` });
    } catch (err) {
      setError(err instanceof ApiError ? err : new ApiError(String(err), "UNKNOWN", 0));
    }
  };

  return (
    <div className="page">
      <header className="page__header">
        <div>
          <h1 className="page__title">Debug ricerca <HelpTip>Strumento tecnico per sviluppatori: scrivi una domanda e
            vedi quali passaggi della normativa trova il motore di ricerca, con quali punteggi, e il testo esatto che
            verrebbe dato all'intelligenza artificiale. Non serve per l'uso normale.</HelpTip></h1>
          <p className="page__subtitle">Per sviluppatori: cosa trova il motore di ricerca nella normativa (retrieval ibrido).</p>
        </div>
      </header>

      <form className="card card--padded form" onSubmit={run}>
        <div className="form-grid">
          <Field label="Query" wide>
            <textarea rows={2} required value={query} onChange={(e) => setQuery(e.target.value)}
              placeholder="es. revisione periodica degli account privilegiati · GV.RR-02" />
          </Field>
          <Field label="Tipo di soggetto">
            <select value={entity} onChange={(e) => setEntity(e.target.value as EntityType | "")}>
              <option value="">Tutti</option>
              <option value="essenziale">Soggetti essenziali</option>
              <option value="importante">Soggetti importanti</option>
            </select>
          </Field>
          <Field label="Diagnostica" hint="normalmente escluse dal retrieval">
            <div className="checks">
              <label className="check"><input type="checkbox" checked={includeUnvalidated}
                onChange={(e) => setIncludeUnvalidated(e.target.checked)} />fonti non validate</label>
              <label className="check"><input type="checkbox" checked={includeInactive}
                onChange={(e) => setIncludeInactive(e.target.checked)} />fonti disattivate</label>
            </div>
          </Field>
        </div>
        <div className="form__actions">
          <button className="button button--primary" disabled={busy || !query.trim()}>{busy ? "Ricerca…" : "Cerca"}</button>
        </div>
      </form>

      {error && <ErrorNotice error={error} title="Retrieval non riuscito" />}
      {view && <p className="muted">{view.label}</p>}
      {view && <RetrievalDebugView results={view.results} context={view.context} debug={view.debug}
        identifiers={view.identifiers} />}

      <section className="card card--padded">
        <h2 className="section-title">Tracce recenti <HelpTip>Le ultime ricerche eseguite (anche quelle fatte durante le analisi), per riesaminarle.</HelpTip></h2>
        {traces.data && traces.data.length === 0 && <p className="muted">Nessuna traccia.</p>}
        <ul className="trace-list">
          {traces.data?.map((t) => (
            <li key={t.id}>
              <button className="linklike" onClick={() => void openTrace(t.id)}>#{t.id} {t.query}</button>
              <span className="muted small"> · {t.purpose} · {t.result_count} risultati · {Math.round(t.duration_ms)} ms · {formatDateTime(t.created_at)}</span>
            </li>
          ))}
        </ul>
      </section>
    </div>
  );
}
