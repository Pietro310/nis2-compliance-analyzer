import type { EntityType } from "./knowledge";

export type AnalysisStatus =
  | "QUEUED" | "PARSING" | "DISCOVERING" | "PREPARED" | "RETRIEVING" | "ANALYZING" | "ANALYZED" | "BUILDING_REPORT"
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

export interface CatalogRef {
  code: string;
  title: string;
  doc_type: string | null;
  category?: string | null;
  confidence?: "alta" | "media" | "bassa";
  mentioned?: boolean;
  origin?: "classifier" | "user";
}

export interface DocumentAnomaly { type: string; message: string; citation: string }

export interface DocumentChecks {
  analysis_date: string;
  anomalies: DocumentAnomaly[];
  declared_frequency: string | null;
  review_overdue: boolean;
  stale: boolean;
}

export interface CatalogDocument {
  code: string;
  title: string;
  category: string | null;
  doc_type: string | null;
  nature: string | null;
  board_approval: boolean | null;
  review: string | null;
  requirements_essenziale: string[];
  requirements_importante: string[];
}

export interface Classification {
  catalog?: CatalogRef | null;
  catalog_proposed?: CatalogRef | null;
  mismatch?: string | null;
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
  declared_catalog_code: string | null;
  catalog_code: string | null;
  classification_status: "pending" | "done" | "failed" | "skipped";
  classification: Classification | null;
  checks: DocumentChecks | null;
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
  progress?: { done: number; total: number; failed: number };
  findings?: Partial<Record<AssessmentStatus, number>>;
  analyzed?: number;
  failed?: number;
  needs_review?: number;
  engine_corrections?: number;
  human_reviewed?: number;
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
  analysis_mode: AnalysisMode;
  analysis_date: string | null;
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
  analysis_requested_at: string | null;
  analyzed_at: string | null;
  can_run_requirements: boolean;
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
  catalog_documents: { code: string; title: string; doc_type: string | null }[];
  catalog_primary: boolean;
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
  analysis_mode?: AnalysisMode;
  sectors?: string[];
  notes?: string;
  documents: { document_id: string; declared_type?: CompanyDocumentType; catalog_code?: string }[];
}

export type AssessmentStatus = "CONFORME" | "PARZIALE" | "MANCANTE" | "NON_APPLICABILE" | "NON_DETERMINABILE";

export interface Evidence {
  kind: "company" | "regulatory";
  ref: string;
  document_id: string;
  document_title: string;
  document_version: string | null;
  version_id: string | null;
  chunk_id: string;
  citation: string;
  quote: string;
  grounded: boolean;
  score: number | null;
  evidence_kind?: "diretta" | "indiretta" | "dichiarazione" | null;
  ambiguous?: boolean;
}

export interface FindingElement {
  name: string;
  status: "FOUND" | "PARTIAL" | "MISSING" | "UNDETERMINED";
  evidence_refs: string[];
  note: string;
  catalog_element_id: string | null;
  supported: boolean;
  cited: boolean;
  in_scope?: boolean;
  requirement_quote?: string | null;
  evidence_object?: string | null;
  object_match?: boolean;
  evidence_kinds?: string[];
  ambiguous_only?: boolean;
}

export interface Finding {
  id: string;
  position: number;
  requirement_pk: string;
  requirement_id: string;
  variant: string;
  title: string;
  requirement_text: string;
  elements_source: "validated" | "draft" | "none";
  outcome: "ok" | "failed";
  status: AssessmentStatus;
  llm_status: AssessmentStatus | null;
  confidence: number | null;
  llm_confidence: number | null;
  confidence_label: "alta" | "media" | "bassa" | null;
  relation: Relation | null;
  recommendations: string[];
  checks: FindingChecks;
  engine: EngineDecision | null;
  summary: string | null;
  reason: string | null;
  elements: FindingElement[];
  covered_elements: string[];
  missing_elements: string[];
  corrective_actions: string[];
  suggested_text: string | null;
  needs_human_review: boolean;
  review_reasons: string[];
  validation_issues: { type: string; [k: string]: unknown }[];
  retrieval_trace_id: number | null;
  retrieval: { best_company_score?: number; own_source_retrieved?: boolean };
  prompt: { prompt_id?: string; version?: string };
  llm: { model?: string; duration_ms?: number; duration_total_ms?: number; repaired?: boolean };
  error_code: string | null;
  error_message: string | null;
  company_evidence: Evidence[];
  regulatory_evidence: Evidence[];
  review_status: "pending" | "confirmed" | "overridden";
  reviewed_status: AssessmentStatus | null;
  effective_status: AssessmentStatus;
  review_note: string | null;
  reviewed_by: string | null;
  reviewed_at: string | null;
  created_at: string;
}

export interface ReportInfo {
  id: string;
  version: number;
  reason: "analysis_completed" | "human_review" | "manual";
  generator_version: string;
  created_at: string;
  html_url: string;
  csv_url: string;
}

export interface EngineDecision {
  version: string;
  llm_status: AssessmentStatus;
  engine_status: AssessmentStatus;
  final_status: AssessmentStatus;
  status_changed: boolean;
  coverage: Partial<Record<"COVERED" | "PARTIAL" | "UNVERIFIED" | "MISSING" | "NOT_ASSESSED", number>>;
  rules: string[];
  confidence_caps: string[];
  elements: { name: string; catalog_element_id: string | null; model_status: string | null; coverage: string }[];
}

export type AnalysisMode = "DOCUMENT_ANALYSIS" | "CORPUS_ANALYSIS";
export type Relation = "PRIMARIO" | "SECONDARIO" | "CORRELATO" | "FUORI_AMBITO";

export interface FindingChecks {
  relation_reason?: string;
  llm_relation?: Relation;
  expected_documents?: { code: string; title: string; doc_type: string | null }[];
  catalog_listed?: boolean;
  mode?: AnalysisMode;
  analysis_date?: string | null;
  cause?: string | null;
  approval?: { required: boolean; act: string; approver: string | null; competent: boolean | null;
    date: string | null; coverage: string; reason: string } | null;
  temporal?: { requirement_temporal: boolean; problem: boolean; reasons: string[] };
  ambiguous_evidence?: boolean;
  limitations?: { ref: string; citation: string; text: string }[];
}
