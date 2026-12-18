import { Link } from "react-router-dom";
import { ErrorNotice } from "../components/common/ErrorNotice";
import { PageHeader } from "../components/common/PageHeader";
import { StatusBadge } from "../components/status/StatusBadge";
import { useResource } from "../hooks/useResource";
import { analysisService } from "../services/analysisService";
import { ACTIVE_ANALYSIS_STATES, type AnalysisSummary } from "../types/analysis";
import { formatDateTime } from "../utils/format";

function nextStep(a: AnalysisSummary): string {
  switch (a.status) {
    case "QUEUED": case "PARSING": case "DISCOVERING": return "Attendi: sto leggendo i documenti…";
    case "PREPARED": return `Conferma i ${a.summary.candidates ?? 0} requisiti proposti e avvia la verifica`;
    case "RETRIEVING": case "ANALYZING": case "BUILDING_REPORT": {
      const p = a.summary.progress;
      return p ? `Attendi: verifica in corso (${p.done}/${p.total})` : "Attendi: verifica in corso";
    }
    case "ANALYZED": return "Crea il report";
    case "COMPLETED": return a.summary.needs_review ? `Apri il report e rivedi ${a.summary.needs_review} risultati` : "Apri il report";
    case "FAILED": return "Qualcosa non ha funzionato: apri e riprova";
    case "CANCELLED": return "Interrotta: apri e riprova";
    default: return "";
  }
}

export function AnalysesPage() {
  const list = useResource((s) => analysisService.list(s), [], {
    pollWhile: (xs) => xs.some((a) => ACTIVE_ANALYSIS_STATES.includes(a.status)),
  });
  return (
    <div className="page">
      <PageHeader title="Le mie analisi"
        subtitle="Tutte le analisi avviate. Clicca su un'analisi per vedere a che punto è e cosa fare dopo."
        help={<>L'elenco delle tue analisi, dalla più recente. La colonna «Prossimo passo» ti dice cosa serve per
          andare avanti: ad esempio confermare i requisiti proposti o aprire il report.</>}
        actions={<Link className="button button--primary" to="/analyses/new">Nuova analisi</Link>} />
      {list.error && <ErrorNotice error={list.error} />}
      {list.data && list.data.length === 0 && <section className="empty-state"><p>Non hai ancora avviato nessuna analisi.</p>
        <Link className="button button--primary" to="/analyses/new">Analizza il primo documento</Link></section>}
      {list.data && list.data.length > 0 && (
        <section className="card">
          <table className="table table--hover">
            <thead><tr><th>Analisi</th><th>Stato</th><th>Prossimo passo</th><th>Documenti</th><th>Creata</th></tr></thead>
            <tbody>
              {list.data.map((a) => (
                <tr key={a.id}>
                  <td><Link className="table__link" to={`/analyses/${a.id}`}>{a.title}</Link>
                    {(a.company_name || a.project_name) && <div className="muted small">{[a.company_name, a.project_name].filter(Boolean).join(" · ")}</div>}</td>
                  <td><StatusBadge status={a.status} /></td>
                  <td className="small">{nextStep(a)}</td>
                  <td>{a.document_count}</td>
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
