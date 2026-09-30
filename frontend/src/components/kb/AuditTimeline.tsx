import type { AuditEvent } from "../../types/knowledge";
import { formatDateTime } from "../../utils/format";

const LABELS: Record<string, string> = {
  KB_SOURCE_UPLOADED: "Fonte caricata",
  KB_VERSION_UPLOADED: "Nuova versione caricata",
  KB_PARSE_STARTED: "Elaborazione avviata",
  KB_PARSE_COMPLETED: "Elaborazione completata",
  KB_PARSE_FAILED: "Elaborazione fallita",
  KB_VERSION_PROMOTED: "Versione messa in uso",
  KB_SOURCE_UPDATED: "Metadati modificati",
  KB_VERSION_UPDATED: "Dati versione modificati",
  KB_SOURCE_DISABLED: "Fonte disattivata",
  KB_SOURCE_ENABLED: "Fonte riattivata",
  DOC_UPLOADED: "Documento caricato",
  DOC_PARSED: "Documento elaborato",
  DOC_PARSE_FAILED: "Elaborazione documento fallita",
  DOC_CLASSIFIED: "Documento classificato",
  DOC_CLASSIFICATION_FAILED: "Classificazione non riuscita",
  DOC_FILE_DELETED: "File eliminato",
  ANALYSIS_CREATED: "Analisi creata",
  ANALYSIS_STARTED: "Analisi avviata",
  ANALYSIS_CANDIDATES_DISCOVERED: "Requisiti pertinenti individuati",
  ANALYSIS_PREPARED: "Pre-analisi completata",
  ANALYSIS_FAILED: "Analisi fallita",
  ANALYSIS_CANCELLED: "Analisi annullata",
  ANALYSIS_SELECTION_UPDATED: "Selezione requisiti modificata",
};

function summary(e: AuditEvent): string {
  const d = e.details as Record<string, unknown>;
  switch (e.event_type) {
    case "KB_SOURCE_UPLOADED":
    case "KB_VERSION_UPLOADED":
      return `v${d.version} · ${d.filename} · sha256 ${String(d.checksum_sha256).slice(0, 12)}…`;
    case "KB_PARSE_COMPLETED":
      return `v${d.version} · ${d.status} · ${d.parser} v${d.parser_version} · ${d.blocks} blocchi · ${d.duration_ms} ms`;
    case "KB_PARSE_FAILED":
      return `v${d.version} · ${d.error_code}: ${d.message}`;
    case "KB_VERSION_PROMOTED":
      return `v${d.version}${d.replaced_version ? ` (sostituisce v${d.replaced_version})` : ""}`;
    case "KB_SOURCE_UPDATED":
    case "KB_VERSION_UPDATED":
      return Object.keys((d.changes as object) ?? {}).join(", ");
    case "DOC_UPLOADED":
      return `${d.filename} · sha256 ${String(d.checksum_sha256).slice(0, 12)}…`;
    case "DOC_PARSED":
      return `${d.filename} · ${d.parser} v${d.parser_version} · ${d.blocks} blocchi · ${d.duration_ms} ms`;
    case "DOC_PARSE_FAILED":
      return `${d.filename} · ${d.error_code ?? d.status}${d.message ? `: ${d.message}` : ""}`;
    case "DOC_CLASSIFIED":
      return `${d.document_type} (confidenza ${d.confidence}) · temi ${(d.topics as string[]).join(", ") || "—"}`;
    case "DOC_CLASSIFICATION_FAILED":
      return `${d.error_code}: ${d.error}`;
    case "ANALYSIS_STARTED":
      return `LLM ${d.llm_model} · embedding ${d.embedding_model} · KB ${d.kb_fingerprint ?? "—"}`;
    case "ANALYSIS_CANDIDATES_DISCOVERED":
      return `${d.candidates} pertinenti su ${d.applicable} applicabili · ${d.chunks} evidenze`;
    case "ANALYSIS_FAILED":
    case "ANALYSIS_CANCELLED":
      return `${d.stage ?? ""} ${d.message ?? ""}`.trim();
    case "ANALYSIS_SELECTION_UPDATED":
      return (d.changes as { requirement_id: string; selected: boolean }[])
        .map((c) => `${c.selected ? "+" : "−"}${c.requirement_id}`).join(" ");
    case "DOC_FILE_DELETED":
      return `${d.filename} (${d.reason})`;
    default:
      return d.version ? `v${d.version}` : "";
  }
}

export function AuditTimeline({ events }: { events: AuditEvent[] }) {
  if (events.length === 0) return <p className="muted">Nessun evento.</p>;
  return (
    <ol className="timeline">
      {events.map((e) => (
        <li key={e.id} className={e.event_type.endsWith("FAILED") ? "timeline__item--error" : ""}>
          <span className="muted mono">{formatDateTime(e.created_at)}</span>
          <strong>{LABELS[e.event_type] ?? e.event_type}</strong>
          <span className="muted">{summary(e)}</span>
        </li>
      ))}
    </ol>
  );
}
