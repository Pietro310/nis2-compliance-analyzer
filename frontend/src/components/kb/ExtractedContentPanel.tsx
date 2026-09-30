import { useState } from "react";
import { useResource } from "../../hooks/useResource";
import { knowledgeService } from "../../services/knowledgeService";
import type { ExtractedBlock } from "../../types/knowledge";
import { ErrorNotice } from "../common/ErrorNotice";

const PAGE = 50;
const TYPE_LABELS: Record<string, string> = {
  heading: "Titolo", paragraph: "Paragrafo", list_item: "Punto", table: "Tabella", sheet_row: "Riga",
  footnote: "Nota",
};

/** Shows exactly what the parser extracted: section tree + blocks with their citation. */
export function ExtractedContentPanel({ versionId }: { versionId: string }) {
  const [offset, setOffset] = useState(0);
  const { data, error, loading } = useResource((s) => knowledgeService.content(versionId, offset, PAGE, s),
    [versionId, offset]);

  if (error) return <ErrorNotice error={error} />;
  if (!data) return <p className="muted">{loading ? "Caricamento…" : ""}</p>;

  return (
    <div className="extracted">
      <aside className="extracted__toc">
        <h3>Struttura ({data.sections.length} sezioni)</h3>
        <ul>
          {data.sections.map((s) => (
            <li key={s.id} style={{ paddingLeft: `${s.level * 12}px` }} title={s.location}>
              {s.path[s.path.length - 1]}
            </li>
          ))}
        </ul>
      </aside>
      <div className="extracted__blocks">
        <div className="extracted__bar">
          <span className="muted">
            Blocchi {data.total_blocks === 0 ? 0 : offset + 1}–{Math.min(offset + PAGE, data.total_blocks)} di{" "}
            {data.total_blocks}
          </span>
          <span>
            <button className="button button--small" disabled={offset === 0 || loading}
              onClick={() => setOffset(Math.max(0, offset - PAGE))}>‹ Precedenti</button>{" "}
            <button className="button button--small" disabled={offset + PAGE >= data.total_blocks || loading}
              onClick={() => setOffset(offset + PAGE)}>Successivi ›</button>
          </span>
        </div>
        {data.blocks.map((b) => <BlockView key={b.id} block={b} />)}
      </div>
    </div>
  );
}

function BlockView({ block }: { block: ExtractedBlock }) {
  return (
    <div className={`block block--${block.type}`}>
      <div className="block__meta">
        <span className="tag">{TYPE_LABELS[block.type] ?? block.type}</span>
        <span className="mono muted">{block.location}</span>
        {block.identifiers.map((i) => <span key={i} className="tag tag--id">{i}</span>)}
      </div>
      <div className="block__text">{block.text}</div>
    </div>
  );
}
