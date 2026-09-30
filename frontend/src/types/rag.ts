// Mirrors backend/app/services/rag/retrieval.py — keep in sync.
import type { EntityType } from "./knowledge";

export interface RetrievalFilters {
  entity_type?: EntityType | null;
  include_inactive?: boolean;
  include_unvalidated?: boolean;
  requirement_families?: string[];
  authority_levels?: string[];
}

export interface ChannelHit {
  rank: number;
  chunk_id: string;
  score: number;
  document_id: string;
  requirement_id: string | null;
  citation: string;
  snippet: string;
}

export interface RetrievedChunk {
  source_ref: string;
  chunk_id: string;
  document_id: string;
  document_title: string;
  document_version: string;
  authority_level: string;
  entity_types: string[];
  citation: string;
  requirement_id: string | null;
  requirement_family: string | null;
  text?: string;
  matched_by: string[];
  ranks: Record<string, number>;
  rrf_score: number;
  authority_weight: number;
  final_score: number;
}

export interface RemovedChunk {
  chunk_id: string;
  document_id: string;
  requirement_id: string | null;
  reason: string;
  kept_chunk_id: string;
}

export interface RetrievalDebug {
  fts_query: string | null;
  keyword_terms: string[];
  requirement_codes: string[];
  qdrant_filter: unknown;
  channels: Record<string, ChannelHit[]>;
  removed: RemovedChunk[];
  dropped_by_budget: string[];
  parameters: Record<string, unknown>;
  index: Record<string, unknown>;
  timings_ms: Record<string, number>;
  results?: RetrievedChunk[];
  context?: string;
}

export interface RetrievalResult {
  query: string;
  normalized_query: string;
  detected_identifiers: string[];
  results: RetrievedChunk[];
  context: string;
  context_token_estimate: number;
  trace_id: number | null;
  debug: RetrievalDebug | null;
}

export interface TraceSummary {
  id: number;
  created_at: string;
  purpose: string;
  analysis_id: string | null;
  query: string;
  result_count: number;
  duration_ms: number;
}

export interface TraceDetail extends TraceSummary {
  filters: RetrievalFilters;
  embedding_model: string | null;
  index_collection: string | null;
  trace: RetrievalDebug;
}
