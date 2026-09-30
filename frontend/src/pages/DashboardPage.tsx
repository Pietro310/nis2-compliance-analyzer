import { Link } from "react-router-dom";
import { AnalysesSummaryCard } from "../components/analysis/AnalysesSummaryCard";
import { ErrorNotice } from "../components/common/ErrorNotice";
import { KbSummary } from "../components/kb/KbSummary";
import { KnowledgeBaseNotice } from "../components/status/KnowledgeBaseNotice";
import { StatusBadge } from "../components/status/StatusBadge";
import { SystemStatusPanel } from "../components/status/SystemStatusPanel";
import { useResource } from "../hooks/useResource";
import { useSystemStatus } from "../hooks/useSystemStatus";
import { knowledgeService } from "../services/knowledgeService";
import { formatDateTime } from "../utils/format";

export function DashboardPage() {
  const { status, error, loading, refresh } = useSystemStatus();
  const kb = useResource((s) => knowledgeService.stats(s), [status?.checked_at]);

  return (
    <div className="page">
      <header className="page__header">
        <div>
          <h1>Dashboard</h1>
          <p className="muted">Stato dei componenti locali, della Knowledge Base e delle analisi.</p>
        </div>
        <button className="button" onClick={() => void refresh()} disabled={loading}>
          {loading ? "Verifica…" : "Aggiorna"}
        </button>
      </header>

      {error && <ErrorNotice error={error} title="Impossibile leggere lo stato del sistema" />}
      {status && status.knowledge_base !== "ready" && <KnowledgeBaseNotice stats={kb.data} />}

      <AnalysesSummaryCard />

      {kb.data && (
        <section className="card card--padded">
          <div className="card__title-row">
            <h2>Knowledge Base</h2>
            <Link to="/kb" className="button button--small">Apri</Link>
          </div>
          <KbSummary stats={kb.data} />
        </section>
      )}

      {status && (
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
      )}

      {!status && !error && loading && <p className="muted">Verifica dello stato in corso…</p>}
    </div>
  );
}
