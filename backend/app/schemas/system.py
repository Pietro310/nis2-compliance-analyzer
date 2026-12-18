from __future__ import annotations

from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel, Field


class ComponentState(StrEnum):
    OK = "ok"
    ERROR = "error"


class ModelState(StrEnum):
    AVAILABLE = "available"
    NOT_INSTALLED = "not_installed"
    UNKNOWN = "unknown"  # Ollama unreachable: cannot tell


class KnowledgeBaseState(StrEnum):
    READY = "ready"
    NOT_CONFIGURED = "not_configured"  # collection missing or empty
    STALE = "stale"  # built with another embedding model / chunker: rebuild required
    UNKNOWN = "unknown"  # Qdrant unreachable: cannot tell


class OverallState(StrEnum):
    OK = "ok"  # everything needed for a full analysis is available
    DEGRADED = "degraded"  # backend works, but some dependency is missing
    DOWN = "down"  # the backend cannot serve requests (e.g. DB broken)


class HealthResponse(BaseModel):
    status: str = "ok"
    service: str
    version: str


class ComponentDetail(BaseModel):
    status: str
    message: str | None = None
    info: dict[str, object] = Field(default_factory=dict)


class SystemStatus(BaseModel):
    backend: ComponentState
    database: ComponentState
    qdrant: ComponentState
    ollama: ComponentState
    llm_model: ModelState
    embedding_model: ModelState
    knowledge_base: KnowledgeBaseState
    overall: OverallState
    checked_at: datetime
    details: dict[str, ComponentDetail]
