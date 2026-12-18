import { useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { ErrorNotice } from "../components/common/ErrorNotice";
import { Field } from "../components/common/Field";
import { type EditableElement, ElementsEditor, toEditable } from "../components/requirements/ElementsEditor";
import { JobProgress } from "../components/requirements/JobProgress";
import { StatusBadge } from "../components/status/StatusBadge";
import { useResource } from "../hooks/useResource";
import { ApiError } from "../services/apiClient";
import { requirementsService } from "../services/requirementsService";
import type { Job, Severity } from "../types/requirements";
import { formatDateTime } from "../utils/format";
import { HelpTip } from "../components/common/HelpTip";

const SEVERITIES: [Severity, string][] = [["low", "Bassa"], ["medium", "Media"], ["high", "Alta"], ["critical", "Critica"]];

export function RequirementPage() {
  const { rowId = "" } = useParams();
  const detail = useResource((s) => requirementsService.get(rowId, s), [rowId]);
  const [job, setJob] = useState<Job | null>(null);
  const [editing, setEditing] = useState(false);
  const [mandatory, setMandatory] = useState<EditableElement[]>([]);
  const [evidence, setEvidence] = useState<EditableElement[]>([]);
  const [note, setNote] = useState("");
  const [error, setError] = useState<ApiError | null>(null);
  const [busy, setBusy] = useState(false);
  const d = detail.data;

  useEffect(() => {
    if (d && !editing) {
      setMandatory(toEditable(d.mandatory_elements));
      setEvidence(toEditable(d.expected_evidence));
    }
  }, [d, editing]);

  // Poll the proposal job, then reload the requirement.
  useEffect(() => {
    if (!job || !["QUEUED", "RUNNING"].includes(job.status)) return;
    const id = window.setInterval(async () => {
      const j = await requirementsService.job(job.id);
      setJob(j);
      if (!["QUEUED", "RUNNING"].includes(j.status)) void detail.refresh();
    }, 2000);
    return () => window.clearInterval(id);
  }, [job, detail]);

  const act = async (fn: () => Promise<unknown>) => {
    setBusy(true);
    setError(null);
    try {
      await fn();
    } catch (err) {
      setError(err instanceof ApiError ? err : new ApiError(String(err), "UNKNOWN", 0));
    } finally {
      setBusy(false);
    }
  };

  if (detail.error) return <div className="page"><ErrorNotice error={detail.error} /></div>;
  if (!d) return <div className="page"><p className="muted">Caricamento…</p></div>;
  const running = job && ["QUEUED", "RUNNING"].includes(job.status);

  const propose = (force: boolean) => act(async () => {
    if (force && !window.confirm("Gli elementi sono validati: sostituirli con una nuova proposta dell'AI da rivalidare?")) return;
    setJob(await requirementsService.propose({ requirement_ids: [d.id], force }));
  });
  const save = () => act(async () => {
    const clean = (xs: EditableElement[]) => xs.filter((x) => x.name.trim())
      .map(({ id, name, description, evidence_quote }) => ({ id, name, description, evidence_quote }));
    detail.setData(await requirementsService.update(d.id, { mandatory_elements: clean(mandatory), expected_evidence: clean(evidence) }));
    setEditing(false);
  });

  return (
    <div className="page">
      <header className="page__header">
        <div>
          <p className="breadcrumb"><Link to="/requirements">← Requisiti NIS2</Link></p>
          <h1 className="page__title"><span className="mono">{d.requirement_id}</span>{d.variant && <span className="muted"> · variante {d.variant}</span>}
            <HelpTip>La scheda di un singolo requisito: il testo ufficiale, da dove viene e a chi si applica. Sotto si
            definiscono gli «elementi obbligatori», cioè le cose precise da cercare nei documenti aziendali. Quando li
            confermi con «Valida», le verifiche su questo requisito diventano più affidabili.</HelpTip></h1>
          <p className="muted">{d.function_name ?? d.function_code} › {d.category_name} ({d.category_code})</p>
        </div>
        <div className="actions"><StatusBadge status={`el_${d.elements_status}`} />{!d.active && <StatusBadge status="DISABLED" />}</div>
      </header>

      {error && <ErrorNotice error={error} title="Operazione non riuscita" />}
      {d.status_note && <p className="notice notice--warning">{d.status_note}</p>}

      <section className="card card--padded">
        <h2 className="section-title">Cosa chiede la normativa</h2>
        <p className="requirement-text">{d.description}</p>
        {d.measure_description && <p className="muted"><strong>Misura {d.measure_code}:</strong> {d.measure_description}</p>}
        <dl className="props">
          <dt>Fonte vincolante</dt><dd>{d.source_document_id ? (
            <><span className="mono">{d.source_document_id}</span> v{d.source_version} · {d.source_citation}</>) : "—"}</dd>
          <dt>Fonti strutturate</dt><dd>{d.structured_sources.map((s) => (
            <div key={s.document_id + s.citation} className="small"><span className="mono">{s.document_id}</span> ({s.entity_type}) · {s.citation}</div>))}</dd>
          <dt>Applicabilità</dt><dd>{d.entity_types.join(", ")}</dd>
          {d.policy_domains.length > 0 && <><dt>Ambiti politiche</dt><dd>{d.policy_domains.join(", ")}</dd></>}
          {d.catalog_documents && d.catalog_documents.length > 0 && <><dt>Documenti che lo dimostrano
            <HelpTip>Secondo il Catalogo documenti NIS2 (mappa interna, non normativa), questi sono i documenti aziendali
              in cui deve comparire l'evidenza di questo requisito.</HelpTip></dt>
            <dd>{d.catalog_documents.map((c) => (
              <div key={c.code} className="small"><span className="mono">{c.code}</span> – {c.title}
                {c.doc_type && <span className="muted"> ({c.doc_type})</span>}
                {c.entity_types.length === 1 && <span className="muted"> · solo {c.entity_types[0]}</span>}</div>))}</dd></>}
          <dt>Severità</dt>
          <dd>
            <select value={d.severity ?? ""} disabled={busy}
              onChange={(e) => void act(async () => detail.setData(await requirementsService.update(d.id,
                e.target.value ? { severity: e.target.value as Severity } : { clear_severity: true })))}>
              <option value="">Non definita</option>{SEVERITIES.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
            </select>
            <span className="muted small"> impostata solo da una persona, mai dedotta automaticamente</span>
          </dd>
        </dl>
      </section>

      <section className="card card--padded">
        <div className="card__title-row">
          <h2 className="section-title">Cosa cercare nei documenti <HelpTip>Gli «elementi obbligatori» sono gli obblighi precisi contenuti nel requisito (ad esempio: un responsabile, una periodicità, un'approvazione). Le «evidenze attese» sono le prove documentali che li dimostrano. L'IA può proporli; tu puoi modificarli e poi confermarli con «Valida».</HelpTip></h2>
          <div className="actions">
            {!editing && <button className="button button--small" disabled={busy || !!running}
              onClick={() => void propose(d.elements_status === "validated")}>
              {d.mandatory_elements.length ? "Nuova proposta AI" : "Proponi con AI"}</button>}
            {!editing && <button className="button button--small" onClick={() => setEditing(true)}>Modifica</button>}
            {editing && <button className="button button--small" onClick={() => setEditing(false)}>Annulla</button>}
            {editing && <button className="button button--small button--primary" disabled={busy} onClick={() => void save()}>Salva</button>}
          </div>
        </div>
        {job && <JobProgress job={job} />}
        {d.elements_proposal && (
          <p className="muted small">Ultima proposta AI: {formatDateTime(d.elements_proposal.proposed_at)} · {d.elements_proposal.llm.model}
            {" "}· prompt {d.elements_proposal.prompt.prompt_id} v{d.elements_proposal.prompt.version}
            {" "}· {Math.round(d.elements_proposal.llm.duration_ms / 1000)} s</p>
        )}
        <div className="elements-grid">
          <ElementsEditor title="Elementi obbligatori" items={mandatory} onChange={setMandatory} editing={editing} />
          <ElementsEditor title="Evidenze attese" items={evidence} onChange={setEvidence} editing={editing} />
        </div>
        {d.elements_proposal && d.elements_proposal.rejected.length > 0 && (
          <details className="small">
            <summary>{d.elements_proposal.rejected.length} proposte scartate automaticamente (citazione non presente nel testo)</summary>
            <ul>{d.elements_proposal.rejected.map((r, i) => <li key={i}><strong>{r.name}</strong> — «{r.evidence_quote}»</li>)}</ul>
          </details>
        )}
      </section>

      {!editing && d.mandatory_elements.length > 0 && d.elements_status !== "validated" && (
        <section className="card card--padded">
          <h2 className="section-title">Conferma <HelpTip>Confermando, dichiari che gli elementi sono corretti: da quel momento le verifiche su questo requisito li useranno come riferimento sicuro.</HelpTip></h2>
          <p className="muted">Confermando, gli elementi diventano il riferimento per il Requirements Engine nelle analisi.</p>
          <Field label="Nota (opzionale)" wide><input value={note} onChange={(e) => setNote(e.target.value)} /></Field>
          <div className="form__actions">
            <button className="button button--primary" disabled={busy}
              onClick={() => void act(async () => detail.setData(await requirementsService.validate(d.id, note || null)))}>
              Valida elementi
            </button>
          </div>
        </section>
      )}
      {d.elements_status === "validated" && (
        <p className="muted">Validato da {d.validated_by} il {formatDateTime(d.validated_at)}{d.validation_note ? ` — ${d.validation_note}` : ""}.</p>
      )}
    </div>
  );
}
