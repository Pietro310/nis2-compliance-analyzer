import { useState } from "react";
import { Link } from "react-router-dom";
import type { AnalysisRequirement } from "../../types/analysis";
import { SectionTitle } from "../common/PageHeader";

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
          <SectionTitle help={<>L'elenco dei requisiti NIS2 che il sistema ritiene trattati dal tuo documento, dal
            più pertinente. Quelli con la spunta verranno verificati. Puoi togliere la spunta a quelli che non ti
            interessano o, con «Tutti i requisiti», aggiungerne altri. Il numero indica quanto il testo del documento
            è simile al requisito (più è alto, più è pertinente).</>}>Quali requisiti verificare</SectionTitle>
          <div className="segmented">
            <button className={!showAll ? "active" : ""} onClick={() => setShowAll(false)}>Proposti</button>
            <button className={showAll ? "active" : ""} onClick={() => setShowAll(true)}>Tutti i requisiti ({rows.length})</button>
          </div>
        </div>
        <p className="muted small"><strong>{selected} requisiti selezionati.</strong> In questa fase non viene ancora dato
          nessun giudizio: si sceglie solo cosa verificare.</p>
      </div>
      {visible.length === 0 && <p className="table__notice muted">Nessun requisito proposto: usa «Tutti i requisiti» per sceglierli a mano.</p>}
      {visible.length > 0 && (
        <table className="table">
          <thead><tr><th>Verifica</th><th>Requisito</th><th>Pertinenza</th><th>Passaggio più simile nel documento</th></tr></thead>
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
