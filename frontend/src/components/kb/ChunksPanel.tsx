import { useState } from "react";
import { useResource } from "../../hooks/useResource";
import { knowledgeService } from "../../services/knowledgeService";
import { ErrorNotice } from "../common/ErrorNotice";

const PAGE = 30;

/** How the version was split for the index: each chunk with header, tokens, citation, requirement. */
export function ChunksPanel({ versionId }: { versionId: string }) {
  const [offset, setOffset] = useState(0);
  const { data, error, loading } = useResource((s) => knowledgeService.chunks(versionId, offset, PAGE, s),
    [versionId, offset]);
  if (error) return <ErrorNotice error={error} />;
  if (!data) return <p className="muted">{loading ? "Caricamento…" : ""}</p>;
  if (data.total === 0) return <p className="muted">Nessun chunk: la versione non è ancora stata indicizzata.</p>;
  return (
    <div>
      <div className="extracted__bar">
        <span className="muted">Chunk {offset + 1}–{Math.min(offset + PAGE, data.total)} di {data.total}</span>
        <span>
          <button className="button button--small" disabled={offset === 0 || loading}
            onClick={() => setOffset(Math.max(0, offset - PAGE))}>‹ Precedenti</button>{" "}
          <button className="button button--small" disabled={offset + PAGE >= data.total || loading}
            onClick={() => setOffset(offset + PAGE)}>Successivi ›</button>
        </span>
      </div>
      {data.chunks.map((c) => (
        <div key={c.chunk_id} className="block">
          <div className="block__meta">
            <span className="tag">#{c.chunk_index}</span>
            <span className="mono muted">{c.citation}</span>
            <span className="muted">~{c.token_estimate} token</span>
            {c.requirement_id && <span className="tag tag--id" title="requisito (dalla struttura)">{c.requirement_id}</span>}
            {!c.requirement_id && c.requirement_family && <span className="tag">{c.requirement_family}</span>}
          </div>
          <div className="mono muted small chunk__header">{c.context_header}</div>
          <div className="block__text chunk__text">{c.text}</div>
        </div>
      ))}
    </div>
  );
}
