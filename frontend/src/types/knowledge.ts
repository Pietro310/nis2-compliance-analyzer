// Mirrors backend/app/schemas/knowledge.py and app/models/enums.py — keep in sync.

export type KnowledgeStatus =
  | "UPLOADED" | "PARSING" | "PARSED" | "INDEXING" | "INDEXED" | "FAILED" | "OCR_REQUIRED" | "DISABLED";

export type SourceType =
  | "legislation" | "authority_act" | "technical_specification" | "guideline" | "faq"
  | "standard" | "template" | "internal_mapping" | "other";

export type AuthorityLevel = "authoritative" | "official" | "internal" | "reference";
export type EntityType = "essenziale" | "importante";

export interface KnowledgeVersion {
  id: string;
  version: string;
  is_current: boolean;
  filename: string;
  file_format: string;
  mime_type: string | null;
  size_bytes: number;
  checksum_sha256: string;
  publication_date: string | null;
  effective_date: string | null;
  expiration_date: string | null;
  notes: string | null;
  status: KnowledgeStatus;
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
  created_at: string;
  parsed_at: string | null;
  indexed_at: string | null;
  in_force: boolean;
}

export interface KnowledgeSource {
  document_id: string;
  title: string;
  issuer: string | null;
  source_type: SourceType;
  document_type: string;
  authority_level: AuthorityLevel;
  entity_types: EntityType[];
  sectors: string[];
  tags: string[];
  description: string | null;
  active: boolean;
  human_validated: boolean;
  index_exclusions: string[];
  created_at: string;
  updated_at: string;
  status: KnowledgeStatus;
  current_version: KnowledgeVersion | null;
  latest_version: KnowledgeVersion | null;
  version_count: number;
  notices: string[];
}

export interface KnowledgeSourceDetail extends KnowledgeSource {
  versions: KnowledgeVersion[];
}

/** Source-level metadata as edited in forms. */
export interface SourceMetadataInput {
  title: string;
  issuer: string | null;
  source_type: SourceType;
  document_type: string;
  authority_level: AuthorityLevel;
  entity_types: EntityType[];
  sectors: string[];
  tags: string[];
  description: string | null;
  human_validated: boolean;
  index_exclusions: string[];
}

export interface VersionMetadataInput {
  version: string;
  publication_date: string | null;
  effective_date: string | null;
  expiration_date: string | null;
  notes: string | null;
}

export interface KnowledgeSourceCreate extends SourceMetadataInput, VersionMetadataInput {
  document_id: string | null;
}

export interface KnowledgeStats {
  sources_total: number;
  sources_active: number;
  sources_by_status: Record<string, number>;
  sources_usable: number;
  sources_needing_attention: number;
  total_blocks: number;
  total_chunks: number;
  kb_fingerprint: string | null;
  last_update: string | null;
}

export interface AuditEvent {
  id: number;
  created_at: string;
  event_type: string;
  entity_type: string;
  entity_id: string;
  actor: string;
  request_id: string | null;
  details: Record<string, unknown>;
}

export interface ExtractedSection {
  id: string;
  title: string;
  number: string | null;
  level: number;
  path: string[];
  location: string;
}

export interface ExtractedBlock {
  id: string;
  type: string;
  text: string;
  level: number | null;
  number: string | null;
  identifiers: string[];
  location: string;
  location_detail: Record<string, unknown>;
  section_path: string[];
}

export interface ExtractedContent {
  version_id: string;
  extraction_status: string;
  warnings: string[];
  metadata: Record<string, unknown>;
  sections: ExtractedSection[];
  blocks: ExtractedBlock[];
  total_blocks: number;
  offset: number;
  limit: number;
}

export const PENDING_STATUSES: KnowledgeStatus[] = ["UPLOADED", "PARSING", "INDEXING"];

export interface VectorIndexInfo {
  collection_name: string;
  index_version: number;
  embedding_model: string;
  embedding_dimension: number;
  distance: string;
  chunker_version: string;
  status: string;
  status_message: string | null;
  chunk_count: number;
  created_at: string;
  activated_at: string | null;
}

export interface IndexStatus {
  alias: string;
  configured_embedding_model: string;
  active: VectorIndexInfo | null;
  building: VectorIndexInfo | null;
  last_failed: VectorIndexInfo | null;
  stale: boolean;
  stale_reason: string | null;
  outdated_reason: string | null;
  points_count: number;
  collection_exists: boolean;
  qdrant_error: string | null;
}

export interface KbChunk {
  chunk_id: string;
  chunk_index: number;
  text: string;
  context_header: string;
  token_estimate: number;
  text_sha256: string;
  citation: string;
  section_path: string[];
  requirement_id: string | null;
  requirement_family: string | null;
  identifiers: string[];
  chunker_version: string;
}

export interface ChunksPage {
  version_id: string;
  total: number;
  offset: number;
  limit: number;
  chunks: KbChunk[];
}
