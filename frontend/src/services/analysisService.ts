import type {
  AnalysisCreate, AnalysisDetail, AnalysisReadiness, AnalysisRequirement, AnalysisSummary, CompanyDocument,
} from "../types/analysis";
import type { AuditEvent } from "../types/knowledge";
import { apiDelete, apiGet, apiPatch, apiPostForm, apiPostJson } from "./apiClient";

export const analysisService = {
  readiness: (signal?: AbortSignal) => apiGet<AnalysisReadiness>("/analyses/readiness", signal),
  upload: (file: File) => {
    const form = new FormData();
    form.append("file", file);
    return apiPostForm<CompanyDocument>("/documents/upload", form);
  },
  deleteDocument: (id: string) => apiDelete(`/documents/${id}`),
  create: (body: AnalysisCreate) => apiPostJson<AnalysisDetail>("/analyses", body),
  list: (signal?: AbortSignal) => apiGet<AnalysisSummary[]>("/analyses", signal),
  get: (id: string, signal?: AbortSignal) => apiGet<AnalysisDetail>(`/analyses/${id}`, signal),
  requirements: (id: string, signal?: AbortSignal) =>
    apiGet<AnalysisRequirement[]>(`/analyses/${id}/requirements`, signal),
  updateSelection: (id: string, changes: { id: number; selected: boolean }[]) =>
    apiPatch<AnalysisRequirement[]>(`/analyses/${id}/requirements`, { changes }),
  events: (id: string, signal?: AbortSignal) => apiGet<AuditEvent[]>(`/analyses/${id}/events`, signal),
  cancel: (id: string) => apiPostJson<AnalysisDetail>(`/analyses/${id}/cancel`),
  retry: (id: string) => apiPostJson<AnalysisDetail>(`/analyses/${id}/retry`),
  remove: (id: string) => apiDelete(`/analyses/${id}`),
};
