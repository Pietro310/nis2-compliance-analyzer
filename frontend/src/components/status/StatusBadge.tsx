type Tone = "success" | "warning" | "danger" | "neutral" | "info";

const MAP: Record<string, { label: string; tone: Tone }> = {
  // system status
  ok: { label: "Tutto ok", tone: "success" },
  error: { label: "Errore", tone: "danger" },
  available: { label: "Disponibile", tone: "success" },
  not_installed: { label: "Non installato", tone: "danger" },
  unknown: { label: "Sconosciuto", tone: "neutral" },
  ready: { label: "Pronta", tone: "success" },
  not_configured: { label: "Non configurata", tone: "warning" },
  stale: { label: "Da ricostruire", tone: "warning" },
  ACTIVE: { label: "Attivo", tone: "success" },
  BUILDING: { label: "In costruzione", tone: "info" },
  RETIRED: { label: "Dismesso", tone: "neutral" },
  degraded: { label: "Attenzione", tone: "warning" },
  down: { label: "Non operativo", tone: "danger" },
  // knowledge base pipeline
  UPLOADED: { label: "Caricato", tone: "info" },
  PARSING: { label: "In elaborazione", tone: "info" },
  PARSED: { label: "Elaborato", tone: "success" },
  INDEXING: { label: "In indicizzazione", tone: "info" },
  INDEXED: { label: "Indicizzato", tone: "success" },
  FAILED: { label: "Errore", tone: "danger" },
  OCR_REQUIRED: { label: "OCR necessario", tone: "warning" },
  DISABLED: { label: "Disattivato", tone: "neutral" },
  // requirement elements
  el_none: { label: "Senza elementi", tone: "neutral" },
  el_draft: { label: "Da validare", tone: "warning" },
  el_validated: { label: "Validato", tone: "success" },
  el_needs_revalidation: { label: "Da rivalidare", tone: "danger" },
  // jobs
  QUEUED: { label: "In coda", tone: "info" },
  RUNNING: { label: "In esecuzione", tone: "info" },
  COMPLETED: { label: "Completata", tone: "success" },
  CANCELLED: { label: "Annullato", tone: "neutral" },
  // analyses
  DISCOVERING: { label: "Lettura documenti", tone: "info" },
  PREPARED: { label: "Da confermare", tone: "warning" },
  RETRIEVING: { label: "Verifica in corso", tone: "info" },
  ANALYZING: { label: "Verifica in corso", tone: "info" },
  BUILDING_REPORT: { label: "Preparazione report", tone: "info" },
  ANALYZED: { label: "Verifica completata", tone: "info" },
  // assessments (spec §22)
  CONFORME: { label: "Conforme", tone: "success" },
  PARZIALE: { label: "Parziale", tone: "warning" },
  MANCANTE: { label: "Mancante", tone: "danger" },
  NON_APPLICABILE: { label: "Non applicabile", tone: "neutral" },
  NON_DETERMINABILE: { label: "Non determinabile", tone: "neutral" },
  el_FOUND: { label: "Presente", tone: "success" },
  el_PARTIAL: { label: "Parziale", tone: "warning" },
  el_MISSING: { label: "Mancante", tone: "danger" },
  review: { label: "Da rivedere", tone: "warning" },
  rel_PRIMARIO: { label: "Documento principale", tone: "success" },
  rel_SECONDARIO: { label: "Documento di supporto", tone: "info" },
  rel_CORRELATO: { label: "Documento correlato", tone: "neutral" },
  rel_FUORI_AMBITO: { label: "Riguarda un altro documento", tone: "neutral" },
  conf_alta: { label: "Affidabilità alta", tone: "success" },
  conf_media: { label: "Affidabilità media", tone: "warning" },
  conf_bassa: { label: "Affidabilità bassa", tone: "danger" },
  rv_confirmed: { label: "Confermato da revisore", tone: "success" },
  rv_overridden: { label: "Modificato da revisore", tone: "info" },
  // classification
  cls_done: { label: "Classificato", tone: "success" },
  cls_failed: { label: "Non classificato", tone: "danger" },
  cls_pending: { label: "In attesa", tone: "neutral" },
  cls_skipped: { label: "Non analizzabile", tone: "warning" },
  // authority
  authoritative: { label: "Vincolante", tone: "info" },
  official: { label: "Ufficiale", tone: "neutral" },
  internal: { label: "Interna", tone: "warning" },
  reference: { label: "Riferimento", tone: "neutral" },
};

export function StatusBadge({ status, title }: { status: string; title?: string }) {
  const { label, tone } = MAP[status] ?? { label: status, tone: "neutral" as Tone };
  return <span className={`badge badge--${tone}`} title={title}>{label}</span>;
}
