import { Link } from "react-router-dom";
import { ErrorNotice } from "../components/common/ErrorNotice";
import { StatusBadge } from "../components/status/StatusBadge";
import { useResource } from "../hooks/useResource";
import { analysisService } from "../services/analysisService";
import { ACTIVE_ANALYSIS_STATES } from "../types/analysis";
import { formatDateTime } from "../utils/format";
import { ENTITY_LABELS } from "../utils/labels";

export function AnalysesPage() {
  const list = useResource((s) => analysisService.list(s), [], {
    pollWhile: (xs) => xs.some((a) => ACTIVE_ANALYSIS_STATES.includes(a.status)),
  });
  return (
    <div className="page">
      <header className="page__header">
        <div><h1>Analisi</h1><p className="muted">Analisi avviate, in corso e concluse.</p></div>
        <div className="actions"><Link className="button button--primary" to="/analyses/new">Nuova analisi</Link></div>
      </header>
      {list.error && <ErrorNotice error={list.error} />}
      {list.data && list.data.length === 0 && <p className="notice notice--info">Nessuna analisi. <Link to="/analyses/new">Avviane una</Link>.</p>}
      {list.data && list.data.length > 0 && (
        <section className="card">
          <table className="table table--hover">
            <thead><tr><th>Analisi</th><th>Profilo</th><th>Documenti</th><th>Stato</th><th>Requisiti pertinenti</th><th>Creata</th></tr></thead>
            <tbody>
              {list.data.map((a) => (
                <tr key={a.id}>
                  <td><Link className="table__link" to={`/analyses/${a.id}`}>{a.title}</Link>
                    {(a.company_name || a.project_name) && <div className="muted small">{[a.company_name, a.project_name].filter(Boolean).join(" · ")}</div>}</td>
                  <td className="small">{ENTITY_LABELS[a.entity_type]}</td>
                  <td>{a.document_count}</td>
                  <td><StatusBadge status={a.status} />
                    <div className="muted small">{a.status === "FAILED" ? a.error_message : a.progress_message}</div></td>
                  <td>{a.summary.candidates != null ? `${a.summary.selected ?? a.summary.candidates} selezionati · ${a.summary.candidates}/${a.summary.applicable_requirements} proposti` : "—"}</td>
                  <td className="nowrap small">{formatDateTime(a.created_at)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>
      )}
    </div>
  );
}
