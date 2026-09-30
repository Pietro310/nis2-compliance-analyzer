import { Fragment, useState } from "react";
import { Link } from "react-router-dom";
import { analysisService } from "../../services/analysisService";
import { ApiError } from "../../services/apiClient";
import type { AssessmentStatus, Evidence, Finding } from "../../types/analysis";
import { formatDateTime } from "../../utils/format";
import { ErrorNotice } from "../common/ErrorNotice";
import { HelpTip } from "../common/HelpTip";
import { SectionTitle } from "../common/PageHeader";
import { StatusBadge } from "../status/StatusBadge";

const FILTERS: [string, string][] = [
  ["all", "Tutti"], ["CONFORME", "Conformi"], ["PARZIALE", "Parziali"], ["MANCANTE", "Mancanti"],
  ["NON_APPLICABILE", "Non applicabili"], ["NON_DETERMINABILE", "Non determinabili"], ["review", "Da rivedere"],
];

const ELEMENTS_SOURCE: Record<Finding["elements_source"], string> = {
  validated: "elementi del catalogo validati",
  draft: "elementi del catalogo non ancora validati",
  none: "elementi ricavati dal modello (catalogo senza elementi)",
};

function EvidenceItem({ e }: { e: Evidence }) {
  return (
    <li className="element">
      <span className="tag tag--id">{e.ref}</span>
      <blockquote className="quote">«{e.quote}»</blockquote>
      <div className="muted small">
        {e.kind === "regulatory"
          ? <><Link to={`/kb/${e.document_id}`}>{e.document_title}</Link>{e.document_version && ` v${e.document_version}`} · {e.citation}</>
          : <>{e.document_title} · {e.citation}</>}
        {e.score != null && e.kind === "company" && ` · similarità ${e.score.toFixed(2)}`}
      </div>
    </li>
  );
}

const COVERAGE_LABELS: Record<string, string> = {
  COVERED: "coperto", PARTIAL: "parziale", UNVERIFIED: "non verificato", MISSING: "mancante", NOT_ASSESSED: "non valutato",
};

function EngineBlock({ f }: { f: Finding }) {
  const e = f.engine;
  if (!e) return null;
  const total = e.elements.length;
  return (
    <div className={`notice ${e.status_changed ? "notice--warning" : "notice--info"} small`}>
      <strong>Controllo automatico</strong> <HelpTip>Dopo l'intelligenza artificiale, un controllo a regole fisse
        verifica che ogni obbligo dato per presente sia davvero dimostrato da un passaggio del documento. Se l'esito
        dell'IA era troppo ottimista, viene corretto in modo prudente (mai il contrario).</HelpTip>{" "}
      IA <StatusBadge status={e.llm_status} /> · controllo <StatusBadge status={e.engine_status} /> ·
      esito <StatusBadge status={e.final_status} /> <span className="muted">(v{e.version})</span>
      <div>Copertura: {total ? Object.entries(e.coverage).map(([k, n]) => `${n} ${COVERAGE_LABELS[k] ?? k}`).join(", ") : "nessun elemento"}
        {` su ${total} elementi richiesti`}
        {f.llm_confidence != null && f.confidence != null && f.llm_confidence !== f.confidence &&
          ` · confidenza ${f.llm_confidence.toFixed(2)} → ${f.confidence.toFixed(2)}`}</div>
      {e.rules.length > 0 && <ul>{e.rules.map((r) => <li key={r}>{r}</li>)}</ul>}
    </div>
  );
}

const ALL_STATUSES: AssessmentStatus[] = ["CONFORME", "PARZIALE", "MANCANTE", "NON_APPLICABILE", "NON_DETERMINABILE"];
const STATUS_TEXT: Record<AssessmentStatus, string> = {
  CONFORME: "Conforme", PARZIALE: "Parziale", MANCANTE: "Mancante", NON_APPLICABILE: "Non applicabile",
  NON_DETERMINABILE: "Non determinabile",
};

/** Human review (spec §30): the person confirms or overrides the assessment; the report is regenerated. */
function ReviewBox({ f, analysisId, editable, onChange }: {
  f: Finding; analysisId: string; editable: boolean; onChange: (f: Finding) => void;
}) {
  const [mode, setMode] = useState<"view" | "override">("view");
  const [status, setStatus] = useState<AssessmentStatus>(f.effective_status);
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<ApiError | null>(null);
  const send = async (body: Parameters<typeof analysisService.review>[2]) => {
    setBusy(true);
    setError(null);
    try {
      onChange(await analysisService.review(analysisId, f.id, body));
      setMode("view");
      setNote("");
    } catch (err) {
      setError(err instanceof ApiError ? err : new ApiError(String(err), "UNKNOWN", 0));
    } finally {
      setBusy(false);
    }
  };
  return (
    <section className="review">
      <h4 className="section-title">La tua decisione <HelpTip>Sei tu ad avere l'ultima parola: conferma l'esito se sei
        d'accordo, oppure modificalo spiegando il motivo. Ogni scelta viene registrata e il report si aggiorna da solo.</HelpTip></h4>
      {error && <ErrorNotice error={error} />}
      {f.review_status === "pending"
        ? <p className="muted small">Non ancora revisionato. L'esito finale resta quello verificato automaticamente finché una
            persona non lo conferma o lo modifica.</p>
        : <p className="small"><StatusBadge status={`rv_${f.review_status}`} />{" "}
            {f.review_status === "overridden" && <>esito impostato a <StatusBadge status={f.effective_status} /> (verifica automatica: {STATUS_TEXT[f.status]}) · </>}
            {f.review_note && <>«{f.review_note}» · </>}{f.reviewed_by}, {formatDateTime(f.reviewed_at)}</p>}
      {editable && mode === "view" && (
        <div className="actions">
          {f.review_status !== "confirmed" && <button className="button button--small" disabled={busy}
            onClick={() => void send({ decision: "confirm" })}>Conferma esito</button>}
          <button className="button button--small" disabled={busy} onClick={() => setMode("override")}>Modifica esito</button>
          {f.review_status !== "pending" && <button className="button button--small" disabled={busy}
            onClick={() => void send({ decision: "reset" })}>Annulla revisione</button>}
        </div>
      )}
      {editable && mode === "override" && (
        <div className="form-grid">
          <label className="field"><span className="field__label">Nuovo esito</span>
            <select value={status} onChange={(e) => setStatus(e.target.value as AssessmentStatus)}>
              {ALL_STATUSES.map((x) => <option key={x} value={x}>{STATUS_TEXT[x]}</option>)}
            </select></label>
          <label className="field field--wide"><span className="field__label">Motivazione (obbligatoria)</span>
            <textarea rows={2} value={note} onChange={(e) => setNote(e.target.value)} maxLength={2000} /></label>
          <div className="actions">
            <button className="button button--small button--primary" disabled={busy || note.trim().length < 5}
              onClick={() => void send({ decision: "override", status, note })}>Salva</button>
            <button className="button button--small" onClick={() => setMode("view")}>Annulla</button>
          </div>
        </div>
      )}
    </section>
  );
}

function FindingDetail({ f, analysisId, editable, onChange }: {
  f: Finding; analysisId: string; editable: boolean; onChange: (f: Finding) => void;
}) {
  if (f.outcome === "failed") {
    return (<>
      <p className="notice notice--danger">Analisi del requisito non riuscita: {f.error_message} ({f.error_code})</p>
      <ReviewBox f={f} analysisId={analysisId} editable={editable} onChange={onChange} />
    </>);
  }
  return (
    <div className="finding">
      <EngineBlock f={f} />
      <p><strong>{f.summary}</strong></p>
      <p>{f.reason}</p>
      {f.needs_human_review && f.review_status === "pending" && (
        <div className="notice notice--warning small"><strong>Da rivedere:</strong> {f.review_reasons.join("; ")}</div>
      )}
      <ReviewBox f={f} analysisId={analysisId} editable={editable} onChange={onChange} />
      <div className="split">
        <section>
          <h4>Cosa chiede la normativa</h4>
          <p className="requirement-text small">{f.requirement_text}</p>
          {f.regulatory_evidence.length ? <ul className="elements">{f.regulatory_evidence.map((e) => <EvidenceItem key={e.ref + e.quote} e={e} />)}</ul>
            : <p className="muted small">Nessuna citazione normativa verificata.</p>}
        </section>
        <section>
          <h4>Cosa abbiamo trovato nel tuo documento</h4>
          {f.company_evidence.length ? <ul className="elements">{f.company_evidence.map((e) => <EvidenceItem key={e.ref + e.quote} e={e} />)}</ul>
            : <p className="muted small">Nessuna evidenza aziendale verificata.</p>}
        </section>
      </div>
      <h4 className="section-title">Punto per punto <HelpTip>Il requisito scomposto nei singoli obblighi, con l'esito di
        ciascuno: Presente, Parziale o Mancante, e il riferimento al passaggio del documento (E1, E2…) che lo dimostra.
        </HelpTip> <span className="muted small">({ELEMENTS_SOURCE[f.elements_source]})</span></h4>
      <table className="table">
        <thead><tr><th>Elemento</th><th>Esito</th><th>Evidenze</th><th>Nota</th></tr></thead>
        <tbody>{f.elements.map((el) => (
          <tr key={el.name}>
            <td>{el.name}{el.in_scope === false && <span className="tag tag--warn"
              title="Non deriva dal testo del requisito: escluso dalla verifica del Requirements Engine">fuori ambito</span>}</td>
            <td><StatusBadge status={`el_${el.status}`} />{el.status !== "MISSING" && !el.supported && <span className="tag tag--warn">senza evidenza</span>}</td>
            <td className="mono small">{el.evidence_refs.join(", ") || "—"}</td>
            <td className="small">{el.note || "—"}</td>
          </tr>))}</tbody>
      </table>
      {f.corrective_actions.length > 0 && (<><h4>Cosa fare</h4><ul>{f.corrective_actions.map((x) => <li key={x}>{x}</li>)}</ul></>)}
      {f.suggested_text && (
        <><h4 className="section-title">Testo da aggiungere al documento <HelpTip>Una proposta di paragrafo da inserire nel
          tuo documento per colmare la lacuna. Le parti tra [PARENTESI QUADRE] vanno completate da voi: il sistema non
          inventa mai nomi, date o frequenze.</HelpTip></h4>
          <p className="muted small">Proposta da adattare: i dati tra [PARENTESI QUADRE] vanno definiti dall'organizzazione.</p>
          <pre className="pre suggested">{f.suggested_text}</pre></>
      )}
      {f.validation_issues.length > 0 && (
        <details className="small"><summary>Controlli sull'output del modello ({f.validation_issues.length})</summary>
          <ul>{f.validation_issues.map((i, n) => <li key={n}><code>{i.type}</code> {JSON.stringify({ ...i, type: undefined })}</li>)}</ul>
        </details>
      )}
      <p className="muted small">
        {f.llm.model} · {f.llm.duration_total_ms != null ? `${(f.llm.duration_total_ms / 1000).toFixed(1)} s` : ""}
        {f.llm.repaired ? " · output corretto al 2° tentativo" : ""} · prompt {f.prompt.prompt_id} v{f.prompt.version}
        {f.confidence != null && ` · confidenza operativa ${f.confidence.toFixed(2)}`}
        {f.retrieval_trace_id != null && <> · trace retrieval #{f.retrieval_trace_id}</>}
      </p>
    </div>
  );
}

/** Findings of the requirement-by-requirement analysis (spec §21–§28); the full report comes with Phase 10. */
const toReview = (f: Finding) => f.needs_human_review && f.review_status === "pending";

export function FindingsList({ findings, analysisId, editable, onChange }: {
  findings: Finding[]; analysisId: string; editable: boolean; onChange: (f: Finding) => void;
}) {
  const [filter, setFilter] = useState("all");
  const [open, setOpen] = useState<string | null>(null);
  const match = (f: Finding, k: string) => k === "all" || (k === "review" ? toReview(f) : f.effective_status === k);
  const count = (k: string) => findings.filter((f) => match(f, k)).length;
  const visible = findings.filter((f) => match(f, filter));
  return (
    <section className="card">
      <div className="card__header">
        <div className="card__title-row">
          <SectionTitle help={<>Per ogni requisito verificato trovi l'esito: <b>Conforme</b> = il documento lo
            soddisfa del tutto; <b>Parziale</b> = in parte, qualcosa manca; <b>Mancante</b> = il documento non lo
            tratta; <b>Non applicabile</b> = non riguarda la tua azienda; <b>Non determinabile</b> = le informazioni
            non bastano per decidere. Clicca una riga per vedere le prove, cosa manca, le azioni consigliate e un
            testo da aggiungere al documento. «Da rivedere» = serve il controllo di una persona.</>}>
            Risultati per requisito</SectionTitle>
          <div className="segmented">
            {FILTERS.map(([k, l]) => (
              <button key={k} className={filter === k ? "active" : ""} onClick={() => setFilter(k)}>{l} ({count(k)})</button>
            ))}
          </div>
        </div>
        <p className="muted small">Clicca un requisito per il dettaglio. È una valutazione automatica di supporto: non è una
          certificazione e va confermata da una persona.</p>
      </div>
      <table className="table table--hover findings-table">
        <thead><tr><th>Requisito</th><th>Esito</th><th>Cosa manca</th><th>Cosa fare</th></tr></thead>
        <tbody>
          {visible.map((f) => (
            <Fragment key={f.id}>
              <tr className={open === f.id ? "row--selected" : ""} onClick={() => setOpen(open === f.id ? null : f.id)}
                style={{ cursor: "pointer" }}>
                <td className="nowrap"><span className="mono table__link">{f.requirement_id}</span>
                  {f.variant && <span className="muted small"> · {f.variant}</span>}<div className="small clamp">{f.title}</div></td>
                <td className="nowrap"><StatusBadge status={f.effective_status} />
                  {f.engine?.status_changed && <span className="tag tag--warn" title={f.engine.rules.join("; ")}>corretto (modello: {f.llm_status})</span>}
                  {f.review_status !== "pending" ? <StatusBadge status={`rv_${f.review_status}`} title={f.review_note ?? ""} />
                    : f.needs_human_review && <StatusBadge status="review" title={f.review_reasons.join("; ")} />}
                  {f.confidence != null && <div className="muted small">confidenza {f.confidence.toFixed(2)}</div>}</td>
                <td className="small">{f.missing_elements.join("; ") || "—"}</td>
                <td className="small">{f.corrective_actions[0] ?? "—"}{f.corrective_actions.length > 1 && ` (+${f.corrective_actions.length - 1})`}</td>
              </tr>
              {open === f.id && (
                <tr><td colSpan={4}><FindingDetail f={f} analysisId={analysisId} editable={editable} onChange={onChange} /></td></tr>
              )}
            </Fragment>
          ))}
        </tbody>
      </table>
    </section>
  );
}
