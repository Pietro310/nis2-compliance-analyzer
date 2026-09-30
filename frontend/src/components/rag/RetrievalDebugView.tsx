import type { RetrievalDebug, RetrievedChunk } from "../../types/rag";
import { ChannelList } from "./ChannelList";
import { HelpTip } from "../common/HelpTip";

interface Props {
  results: RetrievedChunk[];
  context: string;
  debug: RetrievalDebug;
  identifiers: string[];
}

/** Everything the retrieval did for one query (spec §53). */
export function RetrievalDebugView({ results, context, debug, identifiers }: Props) {
  const finalIds = new Set(results.map((r) => r.chunk_id));
  const t = debug.timings_ms;
  return (
    <>
      <section className="card card--padded">
        <h2 className="section-title">Query <HelpTip>La domanda come è stata interpretata: codici riconosciuti, parole chiave e filtri applicati.</HelpTip></h2>
        <dl className="props">
          <dt>Identificativi</dt><dd>{identifiers.length ? identifiers.map((i) => <span key={i} className="tag tag--id">{i}</span>) : "—"}</dd>
          <dt>Query FTS5</dt><dd className="mono">{debug.fts_query ?? "—"}</dd>
          <dt>Filtro Qdrant</dt><dd><pre className="pre">{JSON.stringify(debug.qdrant_filter, null, 1)}</pre></dd>
          <dt>Indice</dt><dd className="mono">{String(debug.index.collection)} · {String(debug.index.embedding_model)} · {String(debug.index.points)} vettori</dd>
          <dt>Parametri</dt><dd className="mono small">{JSON.stringify(debug.parameters)}</dd>
          <dt>Tempi (ms)</dt><dd className="mono">{Object.entries(t).map(([k, v]) => `${k}=${v}`).join(" · ")}</dd>
        </dl>
      </section>

      <section className="card card--padded">
        <h2 className="section-title">Risultati finali ({results.length}) — passati all'LLM <HelpTip>I passaggi della normativa scelti dopo aver unito i canali di ricerca ed eliminato i doppioni, nell'ordine in cui verrebbero dati all'intelligenza artificiale.</HelpTip></h2>
        <table className="table">
          <thead>
            <tr><th>Rif.</th><th>Fonte</th><th>Requisito</th><th>Canali (rank)</th><th>RRF</th><th>Peso aut.</th><th>Finale</th></tr>
          </thead>
          <tbody>
            {results.map((r) => (
              <tr key={r.chunk_id}>
                <td className="mono">{r.source_ref}</td>
                <td>{r.document_id}<div className="muted small">{r.citation}</div></td>
                <td>{r.requirement_id ? <span className="tag tag--id">{r.requirement_id}</span> : r.requirement_family ?? "—"}</td>
                <td className="mono small">{Object.entries(r.ranks).map(([k, v]) => `${k}#${v}`).join(" ")}</td>
                <td className="mono">{r.rrf_score.toFixed(4)}</td>
                <td className="mono">×{r.authority_weight}</td>
                <td className="mono"><strong>{r.final_score.toFixed(4)}</strong></td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>

      <section className="card card--padded">
        <h2 className="section-title">Canali di ricerca <HelpTip>Cosa ha trovato ciascun metodo di ricerca separatamente: per significato (semantica), per parole (keyword) e per codice del requisito.</HelpTip></h2>
        <p className="muted small">Evidenziati: risultati arrivati al contesto finale.</p>
        <div className="channels">
          {Object.entries(debug.channels).map(([name, hits]) => (
            <ChannelList key={name} name={name} hits={hits} finalIds={finalIds} />
          ))}
        </div>
      </section>

      {(debug.removed.length > 0 || debug.dropped_by_budget.length > 0) && (
        <section className="card card--padded">
          <h2 className="section-title">Esclusi <HelpTip>Passaggi scartati perché duplicati di un risultato migliore o perché oltre il limite di lunghezza.</HelpTip></h2>
          <ul className="small">
            {debug.removed.map((r) => (
              <li key={r.chunk_id}><span className="mono">{r.document_id}</span> {r.requirement_id && <span className="tag tag--id">{r.requirement_id}</span>} — {r.reason}</li>
            ))}
            {debug.dropped_by_budget.map((id) => <li key={id} className="mono">{id} — oltre il budget di token del contesto</li>)}
          </ul>
        </section>
      )}

      <section className="card card--padded">
        <h2 className="section-title">Contesto normativo per l'LLM <HelpTip>Il testo esatto che verrebbe passato all'intelligenza artificiale come fonte normativa.</HelpTip></h2>
        <pre className="pre pre--context">{context}</pre>
      </section>
    </>
  );
}
