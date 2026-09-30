import type { EntityType } from "./knowledge";

export type AnalysisStatus =
  | "QUEUED" | "PARSING" | "DISCOVERING" | "PREPARED" | "RETRIEVING" | "ANALYZING" | "BUILDING_REPORT"
  | "COMPLETED" | "FAILED" | "CANCELLED";

export const ACTIVE_ANALYSIS_STATES: AnalysisStatus[] = [
  "QUEUED", "PARSING", "DISCOVERING", "RETRIEVING", "ANALYZING", "BUILDING_REPORT",
];

export type CompanyDocumentType =
  | "politica" | "procedura" | "piano" | "registro" | "istruzione_operativa" | "report_verbale"
  | "contratto_accordo" | "altro";

export interface OutlineItem {
  id: string;
  title: string;
  number: string | null;
  level: number;
  path: string[];
  blocks: number;
  tokens: number;
  citation: string;
}

export interface DocumentStructure {
  heading_count: number;
  max_depth: number;
  body_blocks: number;
  table_count: number;
  token_estimate: number;
  has_structure: boolean;
  outline: OutlineItem[];
  warnings: string[];
}

export interface CompanyDocument {
  id: string;
  filename: string;
  file_format: string;
  mime_type: string | null;
  size_bytes: number;
  checksum_sha256: string;
  status: string;
  status_message: string | null;
  error_code: string | null;
  parser_name: string | null;
  parser_version: string | null;
  detected_title: string | null;
  page_count: number | null;
  block_count: number | null;
  section_count: number | null;
  table_count: number | null;
  warnings: string[];
  chunk_count: number | null;
  structure: DocumentStructure | null;
  created_at: string;
  parsed_at: string | null;
  file_available: boolean;
  analysis_id: string | null;
}

export interface Topic {
  domain: string;
  letter: string;
  evidence_quote: string;
  location: { block_id: string; citation: string; section_path: string[] } | null;
}

export interface Classification {
  document_type?: CompanyDocumentType;
  confidence?: "alta" | "media" | "bassa";
  rationale?: string;
  declared_type?: string | null;
  type_agrees_with_declared?: boolean | null;
  topics?: Topic[];
  rejected_topics?: { domain: string; evidence_quote: string; reason: string }[];
  excerpt?: { tokens_budget: number; truncated: boolean; blocks_shown: number };
  prompt?: { prompt_id: string; version: string; sha256: string };
  llm?: { model: string; duration_ms: number; attempts: number; repaired: boolean };
  error?: string;
  error_code?: string;
}

export interface AnalysisDocument {
  document: CompanyDocument;
  position: number;
  declared_type: string | null;
  effective_type: string | null;
  classification_status: "pending" | "done" | "failed" | "skipped";
  classification: Classification | null;
}

export interface AnalysisSummaryData {
  documents?: number;
  documents_usable?: number;
  chunks?: number;
  applicable_requirements?: number;
  candidates?: number;
  selected?: number;
  topics?: string[];
  warnings?: string[];
}

export interface AnalysisSummary {
  id: string;
  title: string;
  company_name: string | null;
  project_name: string | null;
  entity_type: EntityType;
  status: AnalysisStatus;
  stage: string | null;
  progress_message: string | null;
  error_message: string | null;
  document_count: number;
  summary: AnalysisSummaryData;
  created_at: string;
  prepared_at: string | null;
  finished_at: string | null;
}

export interface AnalysisDetail extends AnalysisSummary {
  sectors: string[];
  notes: string | null;
  error_code: string | null;
  cancel_requested: boolean;
  llm_model: string | null;
  embedding_model: string | null;
  kb_fingerprint: string | null;
  catalog_info: { applicable?: number; last_import_at?: string | null; elements_status?: Record<string, number> };
  prompts: { prompt_id: string; version: string; sha256: string }[];
  parameters: Record<string, unknown>;
  step_durations_ms: Record<string, number>;
  started_at: string | null;
  documents: AnalysisDocument[];
}

export interface RequirementMatch {
  chunk_id: string;
  document_id: string;
  filename: string;
  citation: string;
  score: number;
  snippet: string;
}

export interface AnalysisRequirement {
  id: number;
  requirement_pk: string;
  requirement_id: string;
  variant: string;
  title: string;
  rank: number;
  score: number;
  domain_match: boolean;
  candidate: boolean;
  selected: boolean;
  selection_origin: "auto" | "human";
  reasons: string[];
  matches: RequirementMatch[];
  policy_domains: string[];
  catalog_changed: boolean;
}

export interface AnalysisReadiness {
  ready: boolean;
  kb_usable_sources: number;
  kb_fingerprint: string | null;
  catalog_active: number;
  catalog_by_entity_type: Record<string, number>;
  llm_model: string;
  embedding_model: string;
  max_upload_size_mb: number;
  max_documents: number;
  issues: string[];
}

export interface AnalysisCreate {
  title?: string;
  company_name?: string;
  project_name?: string;
  entity_type: EntityType;
  sectors?: string[];
  notes?: string;
  documents: { document_id: string; declared_type?: CompanyDocumentType }[];
}
