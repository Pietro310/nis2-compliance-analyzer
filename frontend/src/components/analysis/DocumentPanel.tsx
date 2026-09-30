import type { AnalysisDocument } from "../../types/analysis";
import { formatBytes, formatDateTime } from "../../utils/format";
import { DOCUMENT_TYPE_LABELS } from "../../utils/labels";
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
      <dl className="props">
        <dt>File</dt>
        <dd>{d.file_format.toUpperCase()} · {formatBytes(d.size_bytes)} · sha256 <span className="mono">{d.checksum_sha256.slice(0, 16)}…</span>
          {!d.file_available && <span className="muted"> · originale eliminato (conservazione)</span>}</dd>
        <dt>Estrazione</dt>
        <dd>{d.parser_name ? `${d.parser_name} v${d.parser_version}` : "—"}
          {d.page_count != null && ` · ${d.page_count} pagine`} · {d.section_count ?? 0} sezioni · {d.block_count ?? 0} blocchi
          {d.table_count ? ` · ${d.table_count} tabelle` : ""} · {d.chunk_count ?? 0} evidenze
          <span className="muted small"> · {formatDateTime(d.parsed_at)}</span></dd>
        {d.detected_title && <><dt>Titolo rilevato</dt><dd>{d.detected_title}</dd></>}
        <dt>Tipologia</dt>
        <dd>
          <strong>{typeLabel(item.effective_type)}</strong>
          {item.declared_type && <span className="tag tag--human">dichiarata</span>}
          {c?.document_type && (
            <span className="muted small"> · proposta dal modello: {typeLabel(c.document_type)} (confidenza {c.confidence})</span>
          )}
          {c?.rationale && <div className="muted small">{c.rationale}</div>}
          {c?.error && <div className="small">Classificazione non riuscita: {c.error}</div>}
        </dd>
      </dl>

      {c?.topics && (
        <>
          <h4>Temi individuati</h4>
          {c.topics.length === 0 && <p className="muted small">Nessun tema con citazione verificata.</p>}
          <ul className="elements">
            {c.topics.map((t) => (
              <li key={t.letter} className="element">
                <strong>{t.domain}</strong> <span className="tag tag--ai">AI · citazione verificata</span>
                <blockquote className="quote">«{t.evidence_quote}»</blockquote>
                <div className="muted small">{t.location?.citation ?? "posizione non determinata"}</div>
              </li>
            ))}
          </ul>
          {c.rejected_topics && c.rejected_topics.length > 0 && (
            <details className="small"><summary>Temi scartati dal controllo di grounding ({c.rejected_topics.length})</summary>
              <ul>{c.rejected_topics.map((t, i) => <li key={i}><code>{t.domain}</code> – {t.reason}: «{t.evidence_quote}»</li>)}</ul>
            </details>
          )}
          {c.prompt && <p className="muted small">Prompt <span className="mono">{c.prompt.prompt_id} v{c.prompt.version}</span>
            {c.llm && <> · {c.llm.model} · {(c.llm.duration_ms / 1000).toFixed(1)} s{c.llm.repaired ? " · output corretto al 2° tentativo" : ""}</>}
            {c.excerpt && <> · estratto di {c.excerpt.blocks_shown} blocchi{c.excerpt.truncated ? " (documento non inviato per intero)" : ""}</>}</p>}
        </>
      )}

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
    </section>
  );
}
