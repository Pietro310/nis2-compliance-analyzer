import { Link } from "react-router-dom";
import { ErrorNotice } from "../components/common/ErrorNotice";
import { PageHeader } from "../components/common/PageHeader";
import { StatusBadge } from "../components/status/StatusBadge";
import { useResource } from "../hooks/useResource";
import { analysisService } from "../services/analysisService";
import type { AssessmentStatus } from "../types/analysis";
import { formatDateTime } from "../utils/format";
import { ENTITY_LABELS } from "../utils/labels";

const STATUSES: AssessmentStatus[] = ["CONFORME", "PARZIALE", "MANCANTE", "NON_APPLICABILE", "NON_DETERMINABILE"];

/** Completed analyses with their outcome and report (spec §33 "Storico analisi"). */
export function HistoryPage() {
  const list = useResource((s) => analysisService.list(s), []);
  const done = (list.data ?? []).filter((a) => a.status === "COMPLETED" || a.status === "ANALYZED");
  return (
    <div className="page">
      <PageHeader title="Report"
        subtitle="Le analisi concluse, con il riepilogo dei risultati e il report da aprire o scaricare."
        help={<>Qui trovi l'archivio delle analisi terminate. Per ciascuna vedi quanti requisiti sono risultati
          conformi, parziali o mancanti e quanti aspettano ancora il controllo di una persona. «Apri» mostra il
          report completo, stampabile anche in PDF.</>} />
      {list.error && <ErrorNotice error={list.error} />}
      {list.data && done.length === 0 && <section className="empty-state"><p>Nessuna analisi conclusa per ora.</p>
        <Link className="button button--primary" to="/analyses/new">Avvia un'analisi</Link></section>}
      {done.length > 0 && (
        <section className="card">
          <table className="table table--hover">
            <thead><tr><th>Analisi</th><th>Profilo</th><th>Esiti</th><th>Da rivedere</th><th>Conclusa</th><th>Report</th></tr></thead>
            <tbody>
              {done.map((a) => (
                <tr key={a.id}>
                  <td><Link className="table__link" to={`/analyses/${a.id}`}>{a.title}</Link>
                    <div className="muted small">{[a.company_name, a.project_name, `${a.document_count} ${a.document_count === 1 ? "documento" : "documenti"}`].filter(Boolean).join(" · ")}</div></td>
                  <td className="small">{ENTITY_LABELS[a.entity_type]}</td>
                  <td>{STATUSES.filter((k) => a.summary.findings?.[k]).map((k) => (
                    <span key={k} className="nowrap">{a.summary.findings?.[k]} <StatusBadge status={k} /> </span>))}</td>
                  <td>{a.summary.needs_review ?? 0}{a.summary.human_reviewed ? <div className="muted small">{a.summary.human_reviewed} revisionati</div> : null}</td>
                  <td className="nowrap small">{formatDateTime(a.finished_at ?? a.created_at)}</td>
                  <td>{a.status === "COMPLETED"
                    ? <a href={`/api/analyses/${a.id}/report.html`} target="_blank" rel="noreferrer">Apri</a>
                    : <span className="muted small">da generare</span>}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>
      )}
    </div>
  );
}
