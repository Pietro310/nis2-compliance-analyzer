import type { KnowledgeVersion } from "../../types/knowledge";
import { formatBytes, formatDate, formatDateTime } from "../../utils/format";
import { StatusBadge } from "../status/StatusBadge";

interface Props {
  versions: KnowledgeVersion[];
  selectedId: string | null;
  onSelect: (id: string) => void;
  onReparse: (id: string) => void;
  busy: boolean;
}

const REPARSABLE = ["UPLOADED", "PARSED", "INDEXED", "FAILED", "OCR_REQUIRED"];

export function VersionsTable({ versions, selectedId, onSelect, onReparse, busy }: Props) {
  return (
    <table className="table">
      <thead>
        <tr>
          <th>Versione</th>
          <th>File</th>
          <th>Validità</th>
          <th>Elaborazione</th>
          <th>Stato</th>
          <th />
        </tr>
      </thead>
      <tbody>
        {versions.map((v) => (
          <tr key={v.id} className={v.id === selectedId ? "row--selected" : ""}>
            <td>
              <strong>v{v.version}</strong>
              {v.is_current && <span className="tag">in uso</span>}
              {!v.in_force && <span className="tag tag--warn">non in vigore</span>}
              <div className="muted">caricata {formatDateTime(v.created_at)}</div>
            </td>
            <td>
              <div>{v.filename}</div>
              <div className="mono muted" title={v.checksum_sha256}>
                {v.file_format.toUpperCase()} · {formatBytes(v.size_bytes)} · sha256 {v.checksum_sha256.slice(0, 12)}…
              </div>
            </td>
            <td className="muted">
              {v.publication_date && <div>pubbl. {formatDate(v.publication_date)}</div>}
              {v.effective_date && <div>dal {formatDate(v.effective_date)}</div>}
              {v.expiration_date && <div>al {formatDate(v.expiration_date)}</div>}
              {v.notes && <div title={v.notes}>📝 {v.notes.slice(0, 60)}{v.notes.length > 60 ? "…" : ""}</div>}
            </td>
            <td className="muted">
              {v.parser_name ? <div className="mono">{v.parser_name} v{v.parser_version}</div> : "—"}
              {v.block_count != null && (
                <div>{v.page_count ? `${v.page_count} pag. · ` : ""}{v.block_count} blocchi · {v.section_count} sez.
                  {v.table_count ? ` · ${v.table_count} tab.` : ""}</div>
              )}
              {v.chunk_count != null && <div>{v.chunk_count} chunk{v.indexed_at ? ` · indicizzata ${formatDateTime(v.indexed_at)}` : ""}</div>}
              {v.parsed_at && !v.indexed_at && <div>{formatDateTime(v.parsed_at)}</div>}
            </td>
            <td>
              <StatusBadge status={v.status} />
              {v.status_message && <div className="table__notice">{v.status_message}</div>}
              {v.warnings.map((w) => <div key={w} className="muted small">• {w}</div>)}
            </td>
            <td className="actions">
              {v.block_count != null && (
                <button className="button button--small" onClick={() => onSelect(v.id)}
                  disabled={v.id === selectedId}>Dettagli</button>
              )}
              {REPARSABLE.includes(v.status) && (
                <button className="button button--small" onClick={() => onReparse(v.id)} disabled={busy}>
                  Rielabora
                </button>
              )}
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}
