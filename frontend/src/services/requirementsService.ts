import type {
  CatalogImport, CatalogStats, ElementInput, Job, RequirementDetail, RequirementSummary, Severity,
} from "../types/requirements";
import { apiGet, apiPatch, apiPostJson } from "./apiClient";

export interface RequirementFilters {
  entity_type?: string;
  function_code?: string;
  elements_status?: string;
  kind?: string;
  q?: string;
}

function qs(f: RequirementFilters): string {
  const p = new URLSearchParams();
  Object.entries(f).forEach(([k, v]) => { if (v) p.set(k, v); });
  const s = p.toString();
  return s ? `?${s}` : "";
}

export const requirementsService = {
  list: (f: RequirementFilters, signal?: AbortSignal) => apiGet<RequirementSummary[]>(`/requirements${qs(f)}`, signal),
  get: (id: string, signal?: AbortSignal) => apiGet<RequirementDetail>(`/requirements/${id}`, signal),
  stats: (signal?: AbortSignal) => apiGet<CatalogStats>("/requirements/stats", signal),
  importCatalog: () => apiPostJson<CatalogImport>("/requirements/import"),
  update: (id: string, patch: { severity?: Severity; clear_severity?: boolean; active?: boolean;
    mandatory_elements?: ElementInput[]; expected_evidence?: ElementInput[] }) =>
    apiPatch<RequirementDetail>(`/requirements/${id}`, patch),
  validate: (id: string, note: string | null) => apiPostJson<RequirementDetail>(`/requirements/${id}/validate`, { note }),
  propose: (body: { requirement_ids?: string[]; entity_type?: string; only_missing?: boolean; force?: boolean;
    limit?: number }) => apiPostJson<Job>("/requirements/propose", body),
  jobs: (kind: string, signal?: AbortSignal) => apiGet<Job[]>(`/jobs?kind=${encodeURIComponent(kind)}&limit=5`, signal),
  job: (id: string, signal?: AbortSignal) => apiGet<Job>(`/jobs/${id}`, signal),
  cancelJob: (id: string) => apiPostJson<Job>(`/jobs/${id}/cancel`),
};

export const PROPOSE_JOB = "requirements.propose_elements";
