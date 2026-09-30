import { Link } from "react-router-dom";
import { AnalysesSummaryCard } from "../components/analysis/AnalysesSummaryCard";
import { ErrorNotice } from "../components/common/ErrorNotice";
import { Icon } from "../components/common/Icon";
import { PageHeader, SectionTitle } from "../components/common/PageHeader";
import { KbSummary } from "../components/kb/KbSummary";
import { StatusBadge } from "../components/status/StatusBadge";
import { SystemStatusPanel } from "../components/status/SystemStatusPanel";
import { useResource } from "../hooks/useResource";
import { useSystemStatus } from "../hooks/useSystemStatus";
import { analysisService } from "../services/analysisService";
import { knowledgeService } from "../services/knowledgeService";
import { formatDateTime } from "../utils/format";

const SYSTEM_TEXT = {
  ok: "Tutto funziona correttamente.",
  degraded: "Il sistema funziona, ma un componente richiede attenzione.",
  down: "Un componente essenziale non risponde: le analisi non possono partire.",
} as const;

function Step({ n, title, text, done, to, action, locked }: {
  n: number; title: string; text: string; done: boolean; to: string; action: string; locked?: boolean;
}) {
  return (
    <div className={`step-card${done ? " step-card--done" : ""}${locked ? " step-card--locked" : ""}`}>
      <div className="step-card__n">{done ? "✓" : n}</div>
      <div>
        <h3>{title}</h3>
        <p className="muted">{text}</p>
        {locked ? <span className="muted small">Completa prima i passi precedenti.</span>
          : <Link to={to} className={`button button--small${done ? "" : " button--primary"}`}>{action}</Link>}
      </div>
    </div>
  );
}

export function DashboardPage() {
  const { status, error, loading, refresh } = useSystemStatus();
  const kb = useResource((s) => knowledgeService.stats(s), [status?.checked_at]);
  const ready = useResource((s) => analysisService.readiness(s), [status?.checked_at]);
  const kbReady = (kb.data?.sources_usable ?? 0) > 0;
  const catalogReady = (ready.data?.catalog_active ?? 0) > 0;

  return (
    <div className="page">
      <PageHeader
        title="Benvenuto"
        subtitle={<>Questa piattaforma controlla i <strong>documenti della tua azienda</strong> (politiche, procedure,
          piani…) e ti dice quali <strong>requisiti NIS2</strong> sono già rispettati, quali mancano e cosa scrivere
          per colmare le lacune. Tutto avviene su questo computer.</>}
        help={<>Questa è la pagina di partenza. Qui vedi se la piattaforma è pronta, i passi da seguire e le tue
          ultime analisi. Se è la prima volta, segui i passi numerati da 1 a 3.</>}
        actions={<Link to="/analyses/new" className="button button--primary button--large">
          <Icon name="upload" /> Analizza un documento</Link>}
      />

      {error && <ErrorNotice error={error} title="Impossibile leggere lo stato del sistema" />}

      <section className="card card--padded">
        <SectionTitle help={<>I tre passi per arrivare a un report. I primi due si fanno una volta sola (di solito li
          prepara l'amministratore); poi si ripete solo il terzo, per ogni documento da verificare.</>}>
          Come funziona</SectionTitle>
        <div className="steps-grid">
          <Step n={1} title="Normativa di riferimento" done={kbReady} to="/kb"
            text={kbReady ? `${kb.data?.sources_usable} documenti ufficiali caricati (leggi, determinazioni ACN, linee guida).`
              : "Carica i documenti ufficiali NIS2: sono la base su cui vengono controllati i tuoi documenti."}
            action={kbReady ? "Vedi la normativa" : "Carica la normativa"} />
          <Step n={2} title="Elenco dei requisiti" done={catalogReady} to="/requirements" locked={!kbReady}
            text={catalogReady ? `${ready.data?.catalog_active} requisiti pronti da verificare.`
              : "Crea l'elenco dei requisiti da verificare, ricavato automaticamente dalla normativa."}
            action={catalogReady ? "Vedi i requisiti" : "Crea l'elenco"} />
          <Step n={3} title="Analizza i tuoi documenti" done={false} to="/analyses/new" locked={!kbReady || !catalogReady}
            text="Carica un documento aziendale: il sistema trova i requisiti pertinenti, li verifica uno per uno e prepara il report."
            action="Nuova analisi" />
        </div>
      </section>

      <AnalysesSummaryCard />

      <section className="card card--padded">
        <div className="card__title-row">
          <SectionTitle help={<>Mostra se i programmi che fanno funzionare la piattaforma (database, motore di ricerca,
            modello di intelligenza artificiale) sono attivi su questo computer.</>}>Stato del sistema</SectionTitle>
          <button className="button button--small" onClick={() => void refresh()} disabled={loading}>
            {loading ? "Verifica…" : "Verifica di nuovo"}</button>
        </div>
        {status && (
          <p className="system-line"><StatusBadge status={status.overall} /> {SYSTEM_TEXT[status.overall]}
            <span className="muted small"> Controllato {formatDateTime(status.checked_at)}.</span></p>
        )}
        {!status && loading && <p className="muted">Verifica in corso…</p>}
        <details className="tech-details">
          <summary>Dettagli tecnici</summary>
          {kb.data && <><h3>Normativa (Knowledge Base)</h3><KbSummary stats={kb.data} /></>}
          {status && <><h3>Componenti</h3><SystemStatusPanel status={status} /></>}
        </details>
      </section>
    </div>
  );
}
