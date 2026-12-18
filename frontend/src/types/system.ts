// Mirrors backend/app/schemas/system.py — keep in sync.

export type ComponentState = "ok" | "error";
export type ModelState = "available" | "not_installed" | "unknown";
export type KnowledgeBaseState = "ready" | "not_configured" | "stale" | "unknown";
export type OverallState = "ok" | "degraded" | "down";

export interface ComponentDetail {
  status: string;
  message: string | null;
  info: Record<string, unknown>;
}

export interface SystemStatus {
  backend: ComponentState;
  database: ComponentState;
  qdrant: ComponentState;
  ollama: ComponentState;
  llm_model: ModelState;
  embedding_model: ModelState;
  knowledge_base: KnowledgeBaseState;
  overall: OverallState;
  checked_at: string;
  details: Record<string, ComponentDetail>;
}
