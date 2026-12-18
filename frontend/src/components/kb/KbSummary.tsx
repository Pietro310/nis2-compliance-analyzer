import type { KnowledgeStats } from "../../types/knowledge";
import { formatDateTime } from "../../utils/format";

export function KbSummary({ stats }: { stats: KnowledgeStats }) {
  const processing = (stats.sources_by_status.UPLOADED ?? 0) + (stats.sources_by_status.PARSING ?? 0)
    + (stats.sources_by_status.INDEXING ?? 0);
  const items = [
    { label: "Fonti registrate", value: stats.sources_total },
    { label: "Utilizzabili", value: stats.sources_usable, hint: "attive, indicizzate, in vigore, validate" },
    { label: "In elaborazione", value: processing },
    { label: "Da verificare", value: stats.sources_needing_attention, hint: "errori o OCR necessario",
      warn: stats.sources_needing_attention > 0 },
    { label: "Blocchi estratti", value: stats.total_blocks },
    { label: "Chunk indicizzati", value: stats.total_chunks, hint: "chunk delle fonti utilizzabili" },
  ];
  return (
    <div className="summary">
      {items.map((i) => (
        <div key={i.label} className={`summary__item${i.warn ? " summary__item--warn" : ""}`} title={i.hint}>
          <div className="summary__value">{i.value}</div>
          <div className="summary__label">{i.label}</div>
        </div>
      ))}
      <div className="summary__meta muted">
        Impronta KB: <span className="mono">{stats.kb_fingerprint ?? "—"}</span> · ultimo aggiornamento{" "}
        {formatDateTime(stats.last_update)}
      </div>
    </div>
  );
}
