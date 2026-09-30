import { useState } from "react";
import { useResource } from "../../hooks/useResource";
import { ApiError } from "../../services/apiClient";
import { knowledgeService } from "../../services/knowledgeService";
import { formatDateTime } from "../../utils/format";
import { ErrorNotice } from "../common/ErrorNotice";
import { StatusBadge } from "../status/StatusBadge";
import { HelpTip } from "../common/HelpTip";

/** Vector index status and "Rebuild Knowledge Base Index" (spec §45). */
export function IndexPanel({ onChange }: { onChange?: () => void }) {
  const status = useResource((s) => knowledgeService.indexStatus(s), [], { pollWhile: (d) => d.building != null });
  const [error, setError] = useState<ApiError | null>(null);
  const [busy, setBusy] = useState(false);
  const s = status.data;

  const rebuild = async () => {
    setBusy(true);
    setError(null);
    try {
      await knowledgeService.rebuildIndex();
      await status.refresh();
      onChange?.();
    } catch (err) {
      setError(err instanceof ApiError ? err : new ApiError(String(err), "UNKNOWN", 0));
    } finally {
      setBusy(false);
    }
  };

  return (
    <section className="card card--padded">
      <div className="card__title-row">
        <h2 className="section-title">Indice di ricerca <HelpTip>I documenti ufficiali vengono suddivisi in brevi passaggi e trasformati in «impronte» numeriche che permettono di cercarli per significato, non solo per parole. Questo riquadro mostra lo stato di questo indice. «Ricostruisci» serve solo dopo un cambio del modello di ricerca.</HelpTip></h2>
        <button className={`button button--small${s?.stale || s?.outdated_reason ? " button--primary" : ""}`}
          disabled={busy || !s || s.building != null} onClick={() => void rebuild()}
          title="Crea un nuovo indice con il modello configurato e lo sostituisce in modo atomico">
          {s?.building ? "Ricostruzione in corso…" : "Ricostruisci indice"}
        </button>
      </div>
      {status.error && <ErrorNotice error={status.error} />}
      {error && <ErrorNotice error={error} title="Ricostruzione non avviata" />}
      {s && (
        <>
          {s.stale && <p className="notice notice--warning">{s.stale_reason}</p>}
          {s.outdated_reason && <p className="notice notice--info">{s.outdated_reason}</p>}
          {s.qdrant_error && <p className="notice notice--danger">{s.qdrant_error}</p>}
          {s.active ? (
            <dl className="props">
              <dt>Indice attivo</dt>
              <dd><span className="mono">{s.alias} → {s.active.collection_name}</span> <StatusBadge status={s.active.status} /></dd>
              <dt>Modello embedding</dt>
              <dd className="mono">{s.active.embedding_model} · dimensione {s.active.embedding_dimension} (misurata) · {s.active.distance}</dd>
              <dt>Contenuto</dt>
              <dd>{s.points_count} vettori · chunker v{s.active.chunker_version}</dd>
              <dt>Attivato</dt><dd>{formatDateTime(s.active.activated_at)}</dd>
            </dl>
          ) : <p className="muted">Nessun indice: verrà creato alla prima indicizzazione.</p>}
          {s.last_failed && (
            <p className="muted small">Ultima ricostruzione fallita ({s.last_failed.collection_name}):{" "}
              {s.last_failed.status_message} — l'indice precedente è rimasto in uso.</p>
          )}
        </>
      )}
    </section>
  );
}
