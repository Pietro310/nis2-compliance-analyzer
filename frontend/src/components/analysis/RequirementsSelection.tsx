import { useState } from "react";
import { Link } from "react-router-dom";
import type { AnalysisRequirement } from "../../types/analysis";

/** Candidate requirements with the reasons of the proposal; the user confirms the selection. */
export function RequirementsSelection({ rows, editable, onToggle }: {
  rows: AnalysisRequirement[]; editable: boolean; onToggle: (row: AnalysisRequirement, selected: boolean) => void;
}) {
  const [showAll, setShowAll] = useState(false);
  const visible = showAll ? rows : rows.filter((r) => r.candidate || r.selected);
  const selected = rows.filter((r) => r.selected).length;
  return (
    <section className="card">
      <div className="card__header">
        <div className="card__title-row">
          <h2>Requisiti pertinenti</h2>
          <div className="segmented">
            <button className={!showAll ? "active" : ""} onClick={() => setShowAll(false)}>Proposti e selezionati</button>
            <button className={showAll ? "active" : ""} onClick={() => setShowAll(true)}>Tutti gli applicabili ({rows.length})</button>
          </div>
        </div>
        <p className="muted small">{selected} requisiti selezionati. La proposta è deterministica: similarità semantica tra
          il requisito e i passaggi dei documenti, rafforzata dai temi con citazione verificata. Nessun giudizio di conformità
          viene espresso in questa fase.</p>
      </div>
      {visible.length === 0 && <p className="table__notice muted">Nessun requisito proposto: mostrare tutti gli applicabili per selezionarli a mano.</p>}
      {visible.length > 0 && (
        <table className="table">
          <thead><tr><th>Analizza</th><th>Requisito</th><th>Pertinenza</th><th>Passaggio più simile nei documenti</th></tr></thead>
          <tbody>
            {visible.map((r) => {
              const best = r.matches[0];
              return (
                <tr key={r.id} className={r.selected ? "row--selected" : r.candidate ? "" : "row--muted"}>
                  <td>
                    <input type="checkbox" checked={r.selected} disabled={!editable}
                      aria-label={`Analizza ${r.requirement_id}`} onChange={(e) => onToggle(r, e.target.checked)} />
                    {r.selection_origin === "human" && <div><span className="tag tag--human">scelta manuale</span></div>}
                  </td>
                  <td>
                    <Link to={`/requirements/${r.requirement_pk}`} className="table__link mono">{r.requirement_id}</Link>
                    {r.variant && <span className="muted small"> · {r.variant}</span>}
                    <div className="small">{r.title}</div>
                    {r.catalog_changed && <span className="tag tag--warn">testo del catalogo cambiato</span>}
                  </td>
                  <td className="nowrap">
                    <strong>{r.score.toFixed(2)}</strong>{r.candidate ? " · proposto" : ""}
                    {r.domain_match && <div><span className="tag">tema del documento</span></div>}
                    <ul className="small muted reasons">{r.reasons.map((x) => <li key={x}>{x}</li>)}</ul>
                  </td>
                  <td className="small">
                    {best ? (
                      <>
                        <div className="muted">{best.filename} · {best.citation} · {best.score.toFixed(2)}</div>
                        <div>{best.snippet}</div>
                        {r.matches.length > 1 && (
                          <details><summary>Altri passaggi ({r.matches.length - 1})</summary>
                            {r.matches.slice(1).map((m) => (
                              <div key={m.chunk_id} className="match"><div className="muted">{m.filename} · {m.citation} · {m.score.toFixed(2)}</div>{m.snippet}</div>
                            ))}
                          </details>
                        )}
                      </>
                    ) : "—"}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      )}
    </section>
  );
}
