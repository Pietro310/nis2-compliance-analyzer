import type { CompanyDocumentType } from "../types/analysis";
import type { AuthorityLevel, EntityType, KnowledgeStatus, SourceType } from "../types/knowledge";

export const SOURCE_TYPE_LABELS: Record<SourceType, string> = {
  legislation: "Normativa (legge/decreto)",
  authority_act: "Atto dell'autorità (determinazione)",
  technical_specification: "Specifica tecnica / misure",
  guideline: "Linee guida",
  faq: "FAQ ufficiali",
  standard: "Standard",
  template: "Template / modello",
  internal_mapping: "Mapping interno",
  other: "Altro",
};

export const AUTHORITY_LABELS: Record<AuthorityLevel, string> = {
  authoritative: "Vincolante",
  official: "Ufficiale",
  internal: "Interna",
  reference: "Riferimento",
};

export const AUTHORITY_HELP: Record<AuthorityLevel, string> = {
  authoritative: "Testo normativo vincolante (norme, determinazioni, allegati).",
  official: "Pubblicazione ufficiale non vincolante o formato derivato (linee guida, XLSX ACN).",
  internal: "Materiale interno: usabile come riferimento solo dopo validazione umana.",
  reference: "Materiale di contesto.",
};

export const ENTITY_LABELS: Record<EntityType, string> = {
  essenziale: "Soggetti essenziali",
  importante: "Soggetti importanti",
};

export const STATUS_LABELS: Record<KnowledgeStatus, string> = {
  UPLOADED: "Caricato",
  PARSING: "In elaborazione",
  PARSED: "Elaborato",
  INDEXING: "In indicizzazione",
  INDEXED: "Indicizzato",
  FAILED: "Errore",
  OCR_REQUIRED: "OCR necessario",
  DISABLED: "Disattivato",
};

export function entityLabel(types: EntityType[]): string {
  if (types.length === 0 || types.length === 2) return "Tutti i soggetti";
  return types.map((t) => ENTITY_LABELS[t]).join(", ");
}

export const DOCUMENT_TYPE_LABELS: Record<CompanyDocumentType, string> = {
  politica: "Politica",
  procedura: "Procedura",
  piano: "Piano",
  registro: "Registro / inventario",
  istruzione_operativa: "Istruzione operativa",
  report_verbale: "Report / verbale",
  contratto_accordo: "Contratto / accordo",
  altro: "Altro",
};

export const STAGE_LABELS: Record<string, string> = {
  parsing: "Estrazione testo e struttura",
  chunking: "Suddivisione in evidenze",
  classification: "Classificazione e temi (LLM)",
  candidates: "Requisiti pertinenti",
  retrieval: "Recupero fonti ed evidenze",
  llm: "Valutazione del requisito (LLM)",
};
