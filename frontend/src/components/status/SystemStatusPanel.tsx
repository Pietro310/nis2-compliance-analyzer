import type { ComponentDetail, SystemStatus } from "../../types/system";
import { formatBytes } from "../../utils/format";
import { StatusBadge } from "./StatusBadge";

interface Row {
  key: string;
  label: string;
  state: string;
  describe: (info: Record<string, unknown>) => string;
}

const str = (v: unknown) => (v == null || v === "" ? "—" : String(v));

function rows(s: SystemStatus): Row[] {
  return [
    { key: "backend", label: "Backend API", state: s.backend,
      describe: (i) => `v${str(i.version)} · ${str(i.env)}` },
    { key: "database", label: "Database applicativo", state: s.database,
      describe: (i) => `${str(i.dialect)} · migrazione ${str(i.alembic_revision)}` },
    { key: "qdrant", label: "Qdrant (vector DB)", state: s.qdrant,
      describe: (i) => `${str(i.url)} · v${str(i.version)}` },
    { key: "ollama", label: "Ollama", state: s.ollama,
      describe: (i) => `${str(i.base_url)} · v${str(i.version)}` },
    { key: "llm_model", label: "Modello LLM", state: s.llm_model,
      describe: (i) => [str(i.model), i.parameter_size && `${str(i.parameter_size)} param.`,
        i.quantization && str(i.quantization), i.size_bytes != null && formatBytes(i.size_bytes as number)]
        .filter(Boolean).join(" · ") },
    { key: "embedding_model", label: "Modello embedding", state: s.embedding_model,
      describe: (i) => [str(i.model), i.parameter_size && `${str(i.parameter_size)} param.`,
        i.size_bytes != null && formatBytes(i.size_bytes as number)].filter(Boolean).join(" · ") },
    { key: "knowledge_base", label: "Knowledge Base", state: s.knowledge_base,
      describe: (i) => `collection ${str(i.collection)} · ${str(i.points_count)} chunk` +
        (i.vector_size ? ` · dim ${str(i.vector_size)}` : "") },
  ];
}

export function SystemStatusPanel({ status }: { status: SystemStatus }) {
  return (
    <table className="table">
      <thead>
        <tr>
          <th>Componente</th>
          <th>Stato</th>
          <th>Dettagli</th>
          <th>Messaggio</th>
        </tr>
      </thead>
      <tbody>
        {rows(status).map((r) => {
          const d: ComponentDetail | undefined = status.details[r.key];
          return (
            <tr key={r.key}>
              <td className="table__label">{r.label}</td>
              <td><StatusBadge status={r.state} /></td>
              <td className="mono">{d ? r.describe(d.info) : "—"}</td>
              <td className="muted">{d?.message ?? ""}</td>
            </tr>
          );
        })}
      </tbody>
    </table>
  );
}
