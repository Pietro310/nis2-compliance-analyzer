import { Link } from "react-router-dom";
import type { KnowledgeSource } from "../../types/knowledge";
import { entityLabel, SOURCE_TYPE_LABELS } from "../../utils/labels";
import { formatDate } from "../../utils/format";
import { StatusBadge } from "../status/StatusBadge";

export function KnowledgeTable({ sources }: { sources: KnowledgeSource[] }) {
  return (
    <table className="table table--hover">
      <thead>
        <tr>
          <th>Fonte</th>
          <th>Tipo</th>
          <th>Autorevolezza</th>
          <th>Applicabilità</th>
          <th>Versione in uso</th>
          <th>Contenuto</th>
          <th>Stato</th>
        </tr>
      </thead>
      <tbody>
        {sources.map((s) => {
          const v = s.current_version ?? s.latest_version;
          return (
            <tr key={s.document_id} className={s.active ? "" : "row--muted"}>
              <td>
                <Link to={`/kb/${encodeURIComponent(s.document_id)}`} className="table__link">{s.title}</Link>
                <div className="mono muted">{s.document_id}{s.issuer ? ` · ${s.issuer}` : ""}</div>
                {s.notices.map((n) => <div key={n} className="table__notice">⚠ {n}</div>)}
              </td>
              <td>{SOURCE_TYPE_LABELS[s.source_type]}</td>
              <td><StatusBadge status={s.authority_level} /></td>
              <td>{entityLabel(s.entity_types)}</td>
              <td>
                {s.current_version ? (
                  <>
                    <div>v{s.current_version.version}</div>
                    <div className="muted">
                      {s.current_version.effective_date ? `in vigore dal ${formatDate(s.current_version.effective_date)}`
                        : s.current_version.publication_date ? `pubbl. ${formatDate(s.current_version.publication_date)}` : ""}
                    </div>
                  </>
                ) : <span className="muted">nessuna</span>}
                {s.version_count > 1 && <div className="muted">{s.version_count} versioni</div>}
              </td>
              <td className="muted">
                {v?.block_count != null ? `${v.block_count} blocchi · ${v.section_count ?? 0} sezioni` : "—"}
                {v?.page_count ? <div>{v.page_count} pagine</div> : null}
              </td>
              <td><StatusBadge status={s.status} title={v?.status_message ?? undefined} /></td>
            </tr>
          );
        })}
      </tbody>
    </table>
  );
}
