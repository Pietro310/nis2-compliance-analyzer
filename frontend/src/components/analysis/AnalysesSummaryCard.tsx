import { Link } from "react-router-dom";
import { useResource } from "../../hooks/useResource";
import { analysisService } from "../../services/analysisService";
import { ACTIVE_ANALYSIS_STATES } from "../../types/analysis";
import { formatDateTime } from "../../utils/format";
import { SectionTitle } from "../common/PageHeader";
import { StatusBadge } from "../status/StatusBadge";

/** Dashboard: analyses in progress, completed, latest reports (spec §32). */
export function AnalysesSummaryCard() {
  const list = useResource((s) => analysisService.list(s), [], {
    pollWhile: (xs) => xs.some((a) => ACTIVE_ANALYSIS_STATES.includes(a.status)),
  });
  const xs = list.data ?? [];
  const active = xs.filter((a) => ACTIVE_ANALYSIS_STATES.includes(a.status));
  const completed = xs.filter((a) => a.status === "COMPLETED");
  const toReview = completed.reduce((n, a) => n + (a.summary.needs_review ?? 0), 0);
  return (
    <section className="card card--padded">
      <div className="card__title-row">
        <SectionTitle help={<>Un riepilogo delle tue analisi: quante sono in corso, quante concluse e quanti risultati
          aspettano ancora il controllo di una persona. Sotto trovi gli ultimi report da aprire.</>}>Le tue analisi</SectionTitle>
        <div className="actions">
          <Link to="/analyses" className="button button--small">Vedi tutte</Link>
          <Link to="/analyses/new" className="button button--small button--primary">Nuova analisi</Link>
        </div>
      </div>
      <div className="summary">
        <div className="summary__item"><div className="summary__value">{xs.length}</div><div className="summary__label">Analisi effettuate</div></div>
        <div className="summary__item"><div className="summary__value">{active.length}</div><div className="summary__label">In corso</div></div>
        <div className="summary__item"><div className="summary__value">{completed.length}</div><div className="summary__label">Completate</div></div>
        <div className="summary__item summary__item--warn"><div className="summary__value">{toReview}</div><div className="summary__label">Risultati da rivedere</div></div>
      </div>
      {active.length > 0 && (
        <ul className="small">{active.map((a) => (
          <li key={a.id}><Link to={`/analyses/${a.id}`}>{a.title}</Link> <StatusBadge status={a.status} /> <span className="muted">{a.progress_message}</span></li>
        ))}</ul>
      )}
      {completed.length > 0 && (
        <>
          <h3>Ultimi report</h3>
          <ul className="small">{completed.slice(0, 5).map((a) => (
            <li key={a.id}><Link to={`/analyses/${a.id}`}>{a.title}</Link> · {formatDateTime(a.finished_at)} ·{" "}
              <a href={`/api/analyses/${a.id}/report.html`} target="_blank" rel="noreferrer">report</a></li>
          ))}</ul>
        </>
      )}
    </section>
  );
}
