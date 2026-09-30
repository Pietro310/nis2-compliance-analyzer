import type {
  AuditEvent, ChunksPage, ExtractedContent, IndexStatus, KnowledgeSource, KnowledgeSourceCreate, KnowledgeSourceDetail,
  KnowledgeStats, KnowledgeVersion, SourceMetadataInput, VersionMetadataInput,
} from "../types/knowledge";
import { apiDelete, apiGet, apiPatch, apiPostForm, apiPostJson } from "./apiClient";

const enc = encodeURIComponent;

function uploadForm(file: File, metadata: unknown): FormData {
  const form = new FormData();
  form.append("file", file);
  form.append("metadata", JSON.stringify(metadata));
  return form;
}

export const knowledgeService = {
  list: (signal?: AbortSignal) => apiGet<KnowledgeSource[]>("/kb/documents", signal),
  get: (documentId: string, signal?: AbortSignal) =>
    apiGet<KnowledgeSourceDetail>(`/kb/documents/${enc(documentId)}`, signal),
  stats: (signal?: AbortSignal) => apiGet<KnowledgeStats>("/kb/stats", signal),
  events: (documentId: string, signal?: AbortSignal) =>
    apiGet<AuditEvent[]>(`/kb/documents/${enc(documentId)}/events`, signal),
  content: (versionId: string, offset: number, limit: number, signal?: AbortSignal) =>
    apiGet<ExtractedContent>(`/kb/versions/${enc(versionId)}/content?offset=${offset}&limit=${limit}`, signal),

  create: (file: File, metadata: KnowledgeSourceCreate) =>
    apiPostForm<KnowledgeSourceDetail>("/kb/documents", uploadForm(file, metadata)),
  addVersion: (documentId: string, file: File, metadata: VersionMetadataInput) =>
    apiPostForm<KnowledgeSourceDetail>(`/kb/documents/${enc(documentId)}/versions`, uploadForm(file, metadata)),
  update: (documentId: string, patch: Partial<SourceMetadataInput> & { active?: boolean }) =>
    apiPatch<KnowledgeSourceDetail>(`/kb/documents/${enc(documentId)}`, patch),
  updateVersion: (versionId: string, patch: Partial<VersionMetadataInput>) =>
    apiPatch<KnowledgeVersion>(`/kb/versions/${enc(versionId)}`, patch),
  reparse: (versionId: string) => apiPostJson<KnowledgeVersion>(`/kb/versions/${enc(versionId)}/parse`),
  remove: (documentId: string) => apiDelete(`/kb/documents/${enc(documentId)}`),

  chunks: (versionId: string, offset: number, limit: number, signal?: AbortSignal) =>
    apiGet<ChunksPage>(`/kb/versions/${enc(versionId)}/chunks?offset=${offset}&limit=${limit}`, signal),
  index: (documentId: string) => apiPostJson<KnowledgeSourceDetail>(`/kb/documents/${enc(documentId)}/index`),
  indexStatus: (signal?: AbortSignal) => apiGet<IndexStatus>("/kb/index", signal),
  rebuildIndex: () => apiPostJson<IndexStatus>("/kb/reindex"),
};
