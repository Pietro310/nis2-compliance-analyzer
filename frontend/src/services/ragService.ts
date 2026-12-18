import type { RetrievalFilters, RetrievalResult, TraceDetail, TraceSummary } from "../types/rag";
import { apiGet, apiPostJson } from "./apiClient";

export const ragService = {
  search: (query: string, filters: RetrievalFilters, topK?: number) =>
    apiPostJson<RetrievalResult>("/rag/search", { query, filters, top_k: topK }),
  traces: (signal?: AbortSignal) => apiGet<TraceSummary[]>("/rag/traces", signal),
  trace: (id: number) => apiGet<TraceDetail>(`/rag/traces/${id}`),
};
