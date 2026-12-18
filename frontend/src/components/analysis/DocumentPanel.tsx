import type { AnalysisDocument } from "../../types/analysis";
import { formatBytes, formatDateTime } from "../../utils/format";
import { DOCUMENT_TYPE_LABELS } from "../../utils/labels";
import { HelpTip } from "../common/HelpTip";
import { StatusBadge } from "../status/StatusBadge";

const typeLabel = (t: string | null | undefined) =>
  t ? DOCUMENT_TYPE_LABELS[t as keyof typeof DOCUMENT_TYPE_LABELS] ?? t : "—";

export function DocumentPanel({ item }: { item: AnalysisDocument }) {
  const d = item.document;
  const c = item.classification;
  const s = d.structure;
  return (
    <section className="card card--padded">
      <div className="card__title-row">
        <h3>{d.filename}</h3>
        <div className="actions">
          <StatusBadge status={d.status} />
          <StatusBadge status={`cls_${item.classification_status}`} />
        </div>
      </div>
      {d.status_message && <p className="notice notice--warning">{d.status_message}</p>}
      <p className="doc-type">
        <span className="muted">Tipo di documento:</span> <strong>{typeLabel(item.effective_type)}</strong>
        {item.declared_type && <span className="tag tag--human">indicato da te</span>}
        {!item.declared_type && c?.document_type && <span className="tag tag--ai">proposto dal sistema</span>}
      </p>
      {c?.catalog && (
        <p className="doc-type"><span className="muted">Documento del catalogo:</span>
          <strong>{c.catalog.code} – {c.catalog.title}</strong>
          <span className={`tag ${c.catalog.origin === "user" ? "tag--human" : "tag--ai"}`}>
            {c.catalog.origin === "user" ? "indicato da te" : `proposto dal sistema, affidabilità ${c.catalog.confidence}`}</span>
          <HelpTip>Il Catalogo documenti NIS2 è la mappa dei documenti che un'azienda dovrebbe avere. Sapere quale
            documento stai analizzando permette di capire quali requisiti deve dimostrare lui e quali spettano ad altri
            documenti.</HelpTip>
        </p>
      )}
      {c && !c.catalog && item.classification_status === "done" && (
        <p className="muted small">Non associato a un documento del Catalogo documenti NIS2.</p>)}
      {c?.mismatch && <p className="notice notice--warning small"><strong>Incongruenza:</strong> {c.mismatch}</p>}
      {c?.rationale && <p className="muted small">{c.rationale}</p>}
      {item.checks && item.checks.anomalies.length > 0 && (
        <div className="notice notice--warning small">
          <strong className="section-title">Controlli automatici su date e tabelle
            <HelpTip>Il sistema controlla da solo, senza intelligenza artificiale, le date (impossibili, future, scadute
              rispetto alla data dell'analisi), gli orari, le durate e le tabelle con valori non attribuibili. Queste
              anomalie abbassano l'affidabilità dei risultati e impediscono un esito «Conforme» quando il requisito chiede
              qualcosa di aggiornato.</HelpTip></strong>
          <ul>{item.checks.anomalies.map((an, i) => <li key={i}>{an.message}{an.citation && <span className="muted"> ({an.citation})</span>}</li>)}</ul>
        </div>
      )}
      {c?.error && <p className="small">Non è stato possibile capire il tipo di documento: {c.error}</p>}
      {c?.topics && (
        <>
          <h4 className="section-title">Di cosa parla <HelpTip>I temi di sicurezza NIS2 trattati nel documento. Per
            ognuno il sistema riporta la frase del documento che lo dimostra: se la frase non esiste davvero nel testo,
            il tema viene scartato.</HelpTip></h4>
          {c.topics.length === 0 && <p className="muted small">Nessun tema di sicurezza riconosciuto con certezza.</p>}
          <ul className="elements">
            {c.topics.map((t) => (
              <li key={t.letter} className="element">
                <strong>{t.domain}</strong> <span className="tag tag--ai">frase verificata</span>
                <blockquote className="quote">«{t.evidence_quote}»</blockquote>
                <div className="muted small">{t.location?.citation ?? "posizione non determinata"}</div>
              </li>
            ))}
          </ul>
          {c.rejected_topics && c.rejected_topics.length > 0 && (
            <details className="small"><summary>Temi scartati perché la frase citata non è nel documento ({c.rejected_topics.length})</summary>
              <ul>{c.rejected_topics.map((t, i) => <li key={i}><code>{t.domain}</code> – {t.reason}: «{t.evidence_quote}»</li>)}</ul>
            </details>
          )}
          {c.prompt && <p className="muted small">Prompt <span className="mono">{c.prompt.prompt_id} v{c.prompt.version}</span>
            {c.llm && <> · {c.llm.model} · {(c.llm.duration_ms / 1000).toFixed(1)} s{c.llm.repaired ? " · output corretto al 2° tentativo" : ""}</>}
            {c.excerpt && <> · estratto di {c.excerpt.blocks_shown} blocchi{c.excerpt.truncated ? " (documento non inviato per intero)" : ""}</>}</p>}
        </>
      )}

      <details className="tech-details">
        <summary>Dettagli tecnici del documento</summary>
        <dl className="props">
          <dt>File</dt>
          <dd>{d.file_format.toUpperCase()} · {formatBytes(d.size_bytes)} · sha256 <span className="mono">{d.checksum_sha256.slice(0, 16)}…</span>
            {!d.file_available && <span className="muted"> · originale eliminato (conservazione)</span>}</dd>
          <dt>Estrazione</dt>
          <dd>{d.parser_name ? `${d.parser_name} v${d.parser_version}` : "—"}
            {d.page_count != null && ` · ${d.page_count} pagine`} · {d.section_count ?? 0} sezioni · {d.block_count ?? 0} blocchi
            {d.table_count ? ` · ${d.table_count} tabelle` : ""} · {d.chunk_count ?? 0} passaggi
            <span className="muted small"> · {formatDateTime(d.parsed_at)}</span></dd>
          {d.detected_title && <><dt>Titolo rilevato</dt><dd>{d.detected_title}</dd></>}
          {c?.document_type && <><dt>Tipo proposto</dt><dd>{typeLabel(c.document_type)} (confidenza {c.confidence})</dd></>}
        </dl>
      {s && (
          <details>
            <summary>Struttura del documento ({s.heading_count} intestazioni, profondità {s.max_depth}, ~{s.token_estimate} token)</summary>
            {s.warnings.map((w) => <p key={w} className="notice notice--warning small">{w}</p>)}
            <ul className="outline">
              {s.outline.map((o) => (
                <li key={o.id} style={{ paddingLeft: `${(o.level - 1) * 1.2}rem` }}>
                  {o.number && <span className="mono">{o.number} </span>}{o.title}
                  <span className="muted small"> · {o.blocks} blocchi · {o.citation}</span>
                </li>
              ))}
            </ul>
          </details>
        )}
        {d.warnings.length > 0 && (
          <details className="small"><summary>Avvisi del parser ({d.warnings.length})</summary>
            <ul>{d.warnings.map((w) => <li key={w}>{w}</li>)}</ul></details>
        )}
    </details>
    </section>
  );
}
