import type {
  AnalysisCreate, AnalysisDetail, AnalysisReadiness, AnalysisRequirement, AnalysisSummary, CompanyDocument, Finding, ReportInfo, AssessmentStatus, CatalogDocument,
} from "../types/analysis";
import type { AuditEvent } from "../types/knowledge";
import { apiDelete, apiGet, apiPatch, apiPostForm, apiPostJson } from "./apiClient";

export const analysisService = {
  catalogDocuments: (signal?: AbortSignal) => apiGet<CatalogDocument[]>("/analyses/catalog-documents", signal),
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
  run: (id: string) => apiPostJson<AnalysisDetail>(`/analyses/${id}/run`),
  findings: (id: string, signal?: AbortSignal) => apiGet<Finding[]>(`/analyses/${id}/findings`, signal),
  review: (id: string, findingId: string, body: { decision: "confirm" | "override" | "reset";
    status?: AssessmentStatus; note?: string }) => apiPatch<Finding>(`/analyses/${id}/findings/${findingId}`, body),
  generateReport: (id: string) => apiPostJson<ReportInfo>(`/analyses/${id}/report`),
  reports: (id: string, signal?: AbortSignal) => apiGet<ReportInfo[]>(`/analyses/${id}/reports`, signal),
  events: (id: string, signal?: AbortSignal) => apiGet<AuditEvent[]>(`/analyses/${id}/events`, signal),
  cancel: (id: string) => apiPostJson<AnalysisDetail>(`/analyses/${id}/cancel`),
  retry: (id: string) => apiPostJson<AnalysisDetail>(`/analyses/${id}/retry`),
  remove: (id: string) => apiDelete(`/analyses/${id}`),
};
