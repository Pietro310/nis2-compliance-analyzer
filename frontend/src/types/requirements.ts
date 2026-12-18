// Mirrors backend/app/schemas/requirements.py — keep in sync.

export type ElementsStatus = "none" | "draft" | "validated" | "needs_revalidation";
export type Severity = "low" | "medium" | "high" | "critical";

export interface RequirementElement {
  id: string;
  name: string;
  description: string;
  evidence_quote: string | null;
  origin: "ai" | "human";
  created_at: string | null;
  grounded: boolean;
}

export interface RequirementSummary {
  id: string;
  requirement_id: string;
  variant: string;
  kind: "security_measure" | "significant_incident";
  measure_code: string;
  point: number | null;
  function_code: string | null;
  category_code: string | null;
  category_name: string | null;
  title: string;
  entity_types: string[];
  policy_domains: string[];
  source_document_id: string | null;
  source_citation: string | null;
  elements_status: ElementsStatus;
  mandatory_count: number;
  evidence_count: number;
  severity: Severity | null;
  active: boolean;
}

export interface RequirementDetail extends RequirementSummary {
  catalog_documents?: { code: string; title: string; doc_type: string | null; board_approval: boolean | null;
    review: string | null; entity_types: string[] }[];
  function_name: string | null;
  description: string;
  measure_description: string | null;
  source_version: string | null;
  source_section: string | null;
  source_page: number | null;
  source_chunk_id: string | null;
  structured_sources: { document_id: string; version: string; entity_type: string; citation: string }[];
  mandatory_elements: RequirementElement[];
  expected_evidence: RequirementElement[];
  elements_proposal: {
    proposed_at: string;
    prompt: { prompt_id: string; version: string; sha256: string };
    llm: { model: string; attempts: number; duration_ms: number };
    rejected: { field: string; name: string; description: string; evidence_quote: string; reason: string }[];
  } | null;
  validated_by: string | null;
  validated_at: string | null;
  validation_note: string | null;
  status_note: string | null;
}

export interface ElementInput {
  id?: string;
  name: string;
  description: string;
  evidence_quote?: string | null;
}

export interface CatalogStats {
  total: number;
  active: number;
  by_kind: Record<string, number>;
  by_elements_status: Record<string, number>;
  by_function: Record<string, number>;
  applicable_essenziale: number;
  applicable_importante: number;
  last_import_at: string | null;
  sources_changed_since_import: string[];
}

export interface CatalogImport {
  created: number;
  updated: number;
  unchanged: number;
  deactivated: number;
  needs_revalidation: number;
  warnings: string[];
}

export interface Job {
  id: string;
  kind: string;
  status: "QUEUED" | "RUNNING" | "COMPLETED" | "FAILED" | "CANCELLED";
  total: number;
  done: number;
  failed: number;
  message: string | null;
  result: { errors?: string[] };
  cancel_requested: boolean;
  created_at: string;
  finished_at: string | null;
}
