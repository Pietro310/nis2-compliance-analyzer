import { Fragment, useState } from "react";
import { Link } from "react-router-dom";
import type { AssessmentStatus, Evidence, Finding } from "../../types/analysis";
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
      <strong>Requirements Engine v{e.version}:</strong>{" "}
      modello <StatusBadge status={e.llm_status} /> · verifica elementi <StatusBadge status={e.engine_status} /> ·
      esito finale <StatusBadge status={e.final_status} />
      <div>Copertura: {total ? Object.entries(e.coverage).map(([k, n]) => `${n} ${COVERAGE_LABELS[k] ?? k}`).join(", ") : "nessun elemento"}
        {` su ${total} elementi richiesti`}
        {f.llm_confidence != null && f.confidence != null && f.llm_confidence !== f.confidence &&
          ` · confidenza ${f.llm_confidence.toFixed(2)} → ${f.confidence.toFixed(2)}`}</div>
      {e.rules.length > 0 && <ul>{e.rules.map((r) => <li key={r}>{r}</li>)}</ul>}
    </div>
  );
}

function FindingDetail({ f }: { f: Finding }) {
  if (f.outcome === "failed") {
    return <p className="notice notice--danger">Analisi del requisito non riuscita: {f.error_message} ({f.error_code})</p>;
  }
  return (
    <div className="finding">
      <EngineBlock f={f} />
      <p><strong>{f.summary}</strong></p>
      <p>{f.reason}</p>
      {f.needs_human_review && (
        <div className="notice notice--warning small"><strong>Da rivedere:</strong> {f.review_reasons.join("; ")}</div>
      )}
      <div className="split">
        <section>
          <h4>Requisito e fonte normativa</h4>
          <p className="requirement-text small">{f.requirement_text}</p>
          {f.regulatory_evidence.length ? <ul className="elements">{f.regulatory_evidence.map((e) => <EvidenceItem key={e.ref + e.quote} e={e} />)}</ul>
            : <p className="muted small">Nessuna citazione normativa verificata.</p>}
        </section>
        <section>
          <h4>Evidenze nel documento aziendale</h4>
          {f.company_evidence.length ? <ul className="elements">{f.company_evidence.map((e) => <EvidenceItem key={e.ref + e.quote} e={e} />)}</ul>
            : <p className="muted small">Nessuna evidenza aziendale verificata.</p>}
        </section>
      </div>
      <h4>Elementi <span className="muted small">({ELEMENTS_SOURCE[f.elements_source]})</span></h4>
      <table className="table">
        <thead><tr><th>Elemento</th><th>Esito</th><th>Evidenze</th><th>Nota</th></tr></thead>
        <tbody>{f.elements.map((el) => (
          <tr key={el.name}>
            <td>{el.name}</td>
            <td><StatusBadge status={`el_${el.status}`} />{el.status !== "MISSING" && !el.supported && <span className="tag tag--warn">senza evidenza</span>}</td>
            <td className="mono small">{el.evidence_refs.join(", ") || "—"}</td>
            <td className="small">{el.note || "—"}</td>
          </tr>))}</tbody>
      </table>
      {f.corrective_actions.length > 0 && (<><h4>Azioni correttive</h4><ul>{f.corrective_actions.map((x) => <li key={x}>{x}</li>)}</ul></>)}
      {f.suggested_text && (
        <><h4>Testo suggerito</h4>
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
export function FindingsList({ findings }: { findings: Finding[] }) {
  const [filter, setFilter] = useState("all");
  const [open, setOpen] = useState<string | null>(null);
  const count = (k: string) => (k === "all" ? findings.length : k === "review"
    ? findings.filter((f) => f.needs_human_review).length : findings.filter((f) => f.status === k).length);
  const visible = findings.filter((f) => filter === "all" || (filter === "review" ? f.needs_human_review : f.status === filter as AssessmentStatus));
  return (
    <section className="card">
      <div className="card__header">
        <div className="card__title-row">
          <h2>Esito per requisito</h2>
          <div className="segmented">
            {FILTERS.map(([k, l]) => (
              <button key={k} className={filter === k ? "active" : ""} onClick={() => setFilter(k)}>{l} ({count(k)})</button>
            ))}
          </div>
        </div>
        <p className="muted small">Valutazione automatizzata di supporto alla gap analysis, da sottoporre a revisione umana:
          non costituisce una certificazione di conformità. Le citazioni sono verificate alla lettera; le posizioni sono
          ricavate dal sistema.</p>
      </div>
      <table className="table table--hover findings-table">
        <thead><tr><th>Requisito</th><th>Esito</th><th>Elementi mancanti</th><th>Azione correttiva</th></tr></thead>
        <tbody>
          {visible.map((f) => (
            <Fragment key={f.id}>
              <tr className={open === f.id ? "row--selected" : ""} onClick={() => setOpen(open === f.id ? null : f.id)}
                style={{ cursor: "pointer" }}>
                <td className="nowrap"><span className="mono table__link">{f.requirement_id}</span>
                  {f.variant && <span className="muted small"> · {f.variant}</span>}<div className="small clamp">{f.title}</div></td>
                <td className="nowrap"><StatusBadge status={f.status} />
                  {f.engine?.status_changed && <span className="tag tag--warn" title={f.engine.rules.join("; ")}>corretto (modello: {f.llm_status})</span>}{f.needs_human_review && <StatusBadge status="review" title={f.review_reasons.join("; ")} />}
                  {f.confidence != null && <div className="muted small">confidenza {f.confidence.toFixed(2)}</div>}</td>
                <td className="small">{f.missing_elements.join("; ") || "—"}</td>
                <td className="small">{f.corrective_actions[0] ?? "—"}{f.corrective_actions.length > 1 && ` (+${f.corrective_actions.length - 1})`}</td>
              </tr>
              {open === f.id && (
                <tr><td colSpan={4}><FindingDetail f={f} /></td></tr>
              )}
            </Fragment>
          ))}
        </tbody>
      </table>
    </section>
  );
}
