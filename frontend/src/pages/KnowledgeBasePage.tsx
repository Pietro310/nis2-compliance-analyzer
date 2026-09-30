import { Link } from "react-router-dom";
import { ErrorNotice } from "../components/common/ErrorNotice";
import { IndexPanel } from "../components/kb/IndexPanel";
import { KbSummary } from "../components/kb/KbSummary";
import { KnowledgeTable } from "../components/kb/KnowledgeTable";
import { useResource } from "../hooks/useResource";
import { knowledgeService } from "../services/knowledgeService";
import { PENDING_STATUSES } from "../types/knowledge";

export function KnowledgeBasePage() {
  const sources = useResource((s) => knowledgeService.list(s), [],
    { pollWhile: (list) => list.some((d) => PENDING_STATUSES.includes(d.latest_version?.status ?? "PARSED")) });
  const stats = useResource((s) => knowledgeService.stats(s), [sources.data]);

  return (
    <div className="page">
      <header className="page__header">
        <div>
          <h1>Knowledge Base</h1>
          <p className="muted">Fonti normative e di riferimento usate per l'analisi. Non contiene documenti aziendali.</p>
        </div>
        <Link to="/kb/new" className="button button--primary">Aggiungi fonte</Link>
      </header>

      {sources.error && <ErrorNotice error={sources.error} title="Impossibile caricare la Knowledge Base" />}
      {stats.data && <KbSummary stats={stats.data} />}
      <IndexPanel onChange={() => void sources.refresh()} />

      {sources.data && sources.data.length === 0 && (
        <section className="notice notice--warning">
          <h2 className="notice__title">Knowledge Base non configurata.</h2>
          <p>Caricare le fonti normative con <Link to="/kb/new">Aggiungi fonte</Link> oppure importare il manifest con{" "}
            <code>scripts/ingest_kb.py</code>.</p>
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
