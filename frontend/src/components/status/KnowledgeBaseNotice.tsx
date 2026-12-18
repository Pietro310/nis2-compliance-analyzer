import { Link } from "react-router-dom";
import type { KnowledgeStats } from "../../types/knowledge";

/** First-run guidance (spec §59) shown while the Knowledge Base cannot support an analysis. */
export function KnowledgeBaseNotice({ stats }: { stats: KnowledgeStats | null }) {
  const registered = stats?.sources_total ?? 0;
  return (
    <section className="notice notice--warning" role="status">
      <h2 className="notice__title">Knowledge Base non configurata.</h2>
      <p>L'analisi normativa non è disponibile finché la Knowledge Base non contiene fonti indicizzate.</p>
      <ol>
        <li className={registered > 0 ? "done" : ""}>
          caricare le fonti normative — <Link to="/kb/new">Aggiungi fonte</Link>
          {registered > 0 && ` (${registered} registrate, ${stats?.sources_usable ?? 0} utilizzabili)`};
        </li>
        <li className={(stats?.total_chunks ?? 0) > 0 ? "done" : ""}>
          indicizzarle (automatico dopo il caricamento; "Ricostruisci indice" nella pagina Knowledge Base);
        </li>
        <li>verificare lo stato dell'indicizzazione nella pagina <Link to="/kb">Knowledge Base</Link>;</li>
        <li>avviare l'analisi di un documento aziendale.</li>
      </ol>
    </section>
  );
}
