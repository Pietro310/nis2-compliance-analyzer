"""Centralised application configuration.

All tunables come from environment variables / the `.env` file at the project
root. Nothing model- or infrastructure-specific is hardcoded elsewhere in the
code base: services receive a `Settings` instance and read what they need.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# backend/app/core/config.py -> project root is three levels above `app/`.
BACKEND_DIR = Path(__file__).resolve().parents[2]
PROJECT_ROOT = BACKEND_DIR.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(PROJECT_ROOT / ".env", BACKEND_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # --- Application -------------------------------------------------------
    app_env: Literal["development", "test", "production"] = "development"
    app_name: str = "NIS2 Document Compliance Analysis Engine"
    app_version: str = "0.1.0"
    log_level: str = "INFO"
    api_host: str = "127.0.0.1"
    api_port: int = 8000
    cors_origins: list[str] = Field(
        default_factory=lambda: ["http://localhost:5173", "http://127.0.0.1:5173"]
    )
    # Exposes RAG debug endpoints/data. Never enable for end users.
    debug_rag: bool = False

    # --- Ollama (local LLM + embeddings) -----------------------------------
    ollama_base_url: str = "http://localhost:11434"
    llm_model: str = "qwen3.5:9b"
    embedding_model: str = "qwen3-embedding:0.6b"
    ollama_connect_timeout_s: float = 5.0
    llm_request_timeout_s: float = 600.0
    embedding_request_timeout_s: float = 120.0
    ollama_max_retries: int = 2
    # Prompt v2 of the requirement analysis uses up to ~6k input tokens + ~2k of structured answer: 12k leaves
    # margin so Ollama never silently shifts (truncates) the context.
    llm_num_ctx: int = 12288
    llm_temperature: float = 0.1
    # Fixed sampling seed: same input + model + machine => same answer (reproducible analyses and
    # stable quality gates). None = random seed.
    llm_seed: int | None = 42
    llm_keep_alive: str = "10m"
    # Qwen3.x "thinking" mode. Off by default: we want structured output, not
    # chain-of-thought (which we would not store anyway).
    llm_think: bool = False
    embedding_batch_size: int = 16

    # --- Qdrant ------------------------------------------------------------
    qdrant_url: str = "http://localhost:6333"
    qdrant_collection: str = "nis2_knowledge_base"
    qdrant_api_key: str | None = None
    qdrant_timeout_s: float = 10.0

    # --- Database ----------------------------------------------------------
    database_url: str = "sqlite:///./data/app.db"

    # --- Storage -----------------------------------------------------------
    data_dir: Path = PROJECT_ROOT / "data"

    # --- Limits / concurrency ------------------------------------------------
    max_upload_size_mb: int = 50
    max_concurrent_llm_jobs: int = 1
    # Worker threads for light background jobs (parsing). LLM work has its own limit.
    kb_parse_workers: int = 2

    # --- RAG / chunking ------------------------------------------------------
    # Candidate pools per channel before fusion/dedup. The KB holds each measure in ~4 copies
    # (annex 1/2 PDF + XLSX), so small pools cover few distinct requirements: measured on the
    # golden set, 30 raises hybrid hit@1 from 0.85 to 0.90 (no gain beyond).
    rag_semantic_top_k: int = 30
    rag_keyword_top_k: int = 30
    rag_final_top_k: int = 6
    # Token budget of the regulatory context passed to the LLM (qwen3.5:9b runs with an 8k window:
    # this leaves room for the company evidence, instructions and the structured answer).
    rag_context_max_tokens: int = 2500
    chunk_target_tokens: int = 750
    chunk_overlap_tokens: int = 100
    chunk_max_tokens: int = 900  # hard ceiling for a chunk (a single block is split beyond it)
    # Token estimate = characters / chars_per_token. Measured on the KB with the
    # qwen3-embedding tokenizer: median 3.4, worst 2.3 (tables/codes); 3.0 is conservative.
    chars_per_token: float = 3.0
    # Context window for embedding requests; inputs longer than this make Ollama
    # fail loudly (truncate=false) instead of silently truncating.
    embedding_num_ctx: int = 4096
    index_upsert_batch: int = 64

    # --- Company document analysis (Phase 7) ------------------------------------
    # Company documents are chunked finer than the KB: a chunk is the unit of evidence.
    analysis_chunk_target_tokens: int = 350
    analysis_chunk_overlap_tokens: int = 50
    analysis_chunk_max_tokens: int = 450
    # Budget of the document excerpt shown to the classifier (outline + section openings):
    # the whole document is never sent to the model (spec §20).
    analysis_classification_max_tokens: int = 3000
    # Candidate requirement discovery: a requirement is a candidate when its best semantic
    # match in the documents reaches `min_score`, or when a topic found in the document
    # (policy domain, grounded by a quote) is one of its domains and the match reaches
    # `domain_min_score`. Scores are cosine similarities of qwen3-embedding vectors.
    # Calibrated on sample company documents (access-control policy, incident procedure,
    # unrelated canteen rules): pertinent requirements score 0.62–0.76, generic ones
    # 0.50–0.60, the unrelated document ≤ 0.32. Recalibrate if the embedding model changes.
    analysis_candidate_min_score: float = 0.62
    analysis_candidate_domain_min_score: float = 0.55
    # Requirement-by-requirement analysis (Phase 8). Budgets fit qwen3.5:9b with LLM_NUM_CTX=8192:
    # instructions ~900 + requirement ~300 + regulatory sources (RAG_CONTEXT_MAX_TOKENS 2500)
    # + company evidence + structured answer ~900.
    analysis_evidence_top_k: int = 6
    analysis_evidence_max_tokens: int = 2200
    # Below this similarity the best company passage is weak evidence: the finding needs human review.
    analysis_evidence_min_score: float = 0.55
    # Keep the original uploaded files after the analysis (extracted content and
    # evidence are always kept until the analysis is deleted). Spec §43.
    retain_uploaded_documents: bool = True
    # Uploads never attached to an analysis are removed at startup after this delay.
    orphan_upload_ttl_hours: int = 24

    # --- Health check ----------------------------------------------------------
    status_check_timeout_s: float = 3.0

    @field_validator("data_dir", mode="after")
    @classmethod
    def _resolve_data_dir(cls, v: Path) -> Path:
        return v if v.is_absolute() else (PROJECT_ROOT / v).resolve()

    @field_validator("database_url", mode="after")
    @classmethod
    def _resolve_sqlite_path(cls, v: str) -> str:
        """Make relative SQLite paths relative to the project root, not the CWD."""
        prefix = "sqlite:///"
        if v.startswith(prefix) and not v.startswith("sqlite:////") and ":memory:" not in v:
            rel = v[len(prefix):]
            return f"{prefix}{(PROJECT_ROOT / rel).resolve()}"
        return v

    @field_validator("ollama_base_url", "qdrant_url", mode="after")
    @classmethod
    def _strip_trailing_slash(cls, v: str) -> str:
        return v.rstrip("/")

    # Derived paths -----------------------------------------------------------
    @property
    def knowledge_base_dir(self) -> Path:
        return self.data_dir / "knowledge_base"

    @property
    def uploads_dir(self) -> Path:
        return self.data_dir / "uploads"

    @property
    def processed_dir(self) -> Path:
        return self.data_dir / "processed"

    @property
    def reports_dir(self) -> Path:
        return self.data_dir / "reports"

    @property
    def temp_dir(self) -> Path:
        return self.data_dir / "temp"

    @property
    def data_subdirs(self) -> list[Path]:
        return [
            self.knowledge_base_dir,
            self.uploads_dir,
            self.processed_dir,
            self.reports_dir,
            self.temp_dir,
        ]

    @property
    def max_upload_size_bytes(self) -> int:
        return self.max_upload_size_mb * 1024 * 1024

    def ensure_directories(self) -> None:
        for d in self.data_subdirs:
            d.mkdir(parents=True, exist_ok=True)


@lru_cache
def get_settings() -> Settings:
    return Settings()
