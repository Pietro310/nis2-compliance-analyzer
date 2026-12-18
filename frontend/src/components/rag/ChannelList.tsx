import type { ChannelHit } from "../../types/rag";

const TITLES: Record<string, string> = {
  semantic: "Semantico (Qdrant, coseno)",
  keyword: "Parole chiave (FTS5, −BM25)",
  requirement: "Codice requisito (esatto)",
};

export function ChannelList({ name, hits, finalIds }: { name: string; hits: ChannelHit[]; finalIds: Set<string> }) {
  return (
    <div className="channel">
      <h3>{TITLES[name] ?? name} <span className="muted">· {hits.length}</span></h3>
      <ol>
        {hits.map((h) => (
          <li key={h.chunk_id} className={finalIds.has(h.chunk_id) ? "channel__hit--final" : ""} title={h.snippet}>
            <span className="mono">#{h.rank} {h.score.toFixed(3)}</span>{" "}
            {h.requirement_id && <span className="tag tag--id">{h.requirement_id}</span>}
            <span className="small">{h.document_id}</span>
            <div className="muted small">{h.citation}</div>
          </li>
        ))}
      </ol>
    </div>
  );
}
