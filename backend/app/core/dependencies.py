"""Composition root: builds the long-lived service singletons.

Swapping an implementation (another LLM runtime, embedding model or vector
DB) means changing only the factory functions in this module.
Tests override these via `app.dependency_overrides`.
"""

from __future__ import annotations

from functools import lru_cache

from app.core.config import get_settings
from app.core.database import get_engine
from app.services.embeddings.base import EmbeddingProvider
from app.services.embeddings.ollama import OllamaEmbeddingProvider
from app.services.llm.base import LLMProvider
from app.services.llm.ollama_client import OllamaClient
from app.services.llm.ollama_provider import OllamaLLMProvider
from app.services.rag.vector_store import QdrantVectorStore, VectorStore
from app.services.system.status import SystemStatusService


@lru_cache
def get_ollama_client() -> OllamaClient:
    s = get_settings()
    return OllamaClient(
        s.ollama_base_url,
        connect_timeout_s=s.ollama_connect_timeout_s,
        max_retries=s.ollama_max_retries,
    )


@lru_cache
def get_llm_provider() -> LLMProvider:
    return OllamaLLMProvider(get_ollama_client(), get_settings())


@lru_cache
def get_embedding_provider() -> EmbeddingProvider:
    return OllamaEmbeddingProvider(get_ollama_client(), get_settings())


@lru_cache
def get_vector_store() -> VectorStore:
    s = get_settings()
    return QdrantVectorStore(s.qdrant_url, api_key=s.qdrant_api_key, timeout_s=s.qdrant_timeout_s)


def get_system_status_service() -> SystemStatusService:
    return SystemStatusService(get_settings(), get_engine(), get_ollama_client(), get_vector_store())
