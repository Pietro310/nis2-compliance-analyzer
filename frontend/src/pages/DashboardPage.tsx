import { KnowledgeBaseNotice } from "../components/status/KnowledgeBaseNotice";
import { StatusBadge } from "../components/status/StatusBadge";
import { SystemStatusPanel } from "../components/status/SystemStatusPanel";
import { useSystemStatus } from "../hooks/useSystemStatus";
import { formatDateTime } from "../utils/format";

export function DashboardPage() {
  const { status, error, loading, refresh } = useSystemStatus();

  return (
    <div className="page">
      <header className="page__header">
        <div>
          <h1>Dashboard</h1>
          <p className="muted">Stato dei componenti locali della piattaforma.</p>
        </div>
        <button className="button" onClick={() => void refresh()} disabled={loading}>
          {loading ? "Verifica…" : "Aggiorna"}
        </button>
      </header>

      {error && (
        <section className="notice notice--danger" role="alert">
          <h2 className="notice__title">Impossibile leggere lo stato del sistema</h2>
          <p>{error.message}</p>
          <p className="mono muted">
            codice: {error.code}
            {error.requestId ? ` · request_id: ${error.requestId}` : ""}
          </p>
        </section>
      )}

      {status && (
        <>
          {status.knowledge_base !== "ready" && <KnowledgeBaseNotice />}

          <section className="card">
            <div className="card__header">
              <h2>Stato sistema</h2>
              <div className="card__meta">
                <StatusBadge status={status.overall} />
                <span className="muted">verificato {formatDateTime(status.checked_at)}</span>
              </div>
            </div>
            <SystemStatusPanel status={status} />
          </section>
        </>
      )}

      {!status && !error && loading && <p className="muted">Verifica dello stato in corso…</p>}
    </div>
  );
}
