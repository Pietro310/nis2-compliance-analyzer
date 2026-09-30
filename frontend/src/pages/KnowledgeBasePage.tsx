import { Link } from "react-router-dom";
import { ErrorNotice } from "../components/common/ErrorNotice";
import { IndexPanel } from "../components/kb/IndexPanel";
import { KbSummary } from "../components/kb/KbSummary";
import { KnowledgeTable } from "../components/kb/KnowledgeTable";
import { useResource } from "../hooks/useResource";
import { knowledgeService } from "../services/knowledgeService";
import { PENDING_STATUSES } from "../types/knowledge";
import { HelpTip } from "../components/common/HelpTip";

export function KnowledgeBasePage() {
  const sources = useResource((s) => knowledgeService.list(s), [],
    { pollWhile: (list) => list.some((d) => PENDING_STATUSES.includes(d.latest_version?.status ?? "PARSED")) });
  const stats = useResource((s) => knowledgeService.stats(s), [sources.data]);

  return (
    <div className="page">
      <header className="page__header">
        <div>
          <h1 className="page__title">Normativa di riferimento <HelpTip>Qui si caricano i documenti ufficiali NIS2
            (decreto, determinazioni e allegati ACN, linee guida). Sono la «biblioteca» con cui il sistema confronta i
            documenti della tua azienda. Di solito si configura una volta sola e si aggiorna quando esce una nuova
            versione di un documento ufficiale. I documenti aziendali NON vanno caricati qui, ma in «Nuova analisi».</HelpTip></h1>
          <p className="page__subtitle">I documenti ufficiali su cui si basa ogni verifica (tecnicamente: la Knowledge Base).
            Ogni documento viene letto e reso consultabile dal motore di ricerca.</p>
        </div>
        <Link to="/kb/new" className="button button--primary">Aggiungi documento ufficiale</Link>
      </header>

      {sources.error && <ErrorNotice error={sources.error} title="Impossibile caricare la Knowledge Base" />}
      {stats.data && <KbSummary stats={stats.data} />}
      <IndexPanel onChange={() => void sources.refresh()} />

      {sources.data && sources.data.length === 0 && (
        <section className="notice notice--warning">
          <h2 className="notice__title">Nessun documento ufficiale caricato.</h2>
          <p>Carica i documenti NIS2 con <Link to="/kb/new">Aggiungi documento ufficiale</Link> (oppure, per chi gestisce
            l'installazione, con il comando <code>make kb-ingest</code>).</p>
        </section>
      )}

      {sources.data && sources.data.length > 0 && (
        <section className="card">
          <KnowledgeTable sources={sources.data} />
        </section>
      )}
    </div>
  );
}
