"""Composition root: builds the long-lived service singletons.

Swapping an implementation (another LLM runtime, embedding model or vector
DB) means changing only the factory functions in this module.
Tests override these via `app.dependency_overrides`.
"""

from __future__ import annotations

from functools import lru_cache
from typing import Annotated

from fastapi import Depends
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import Settings, get_settings
from app.core.database import get_db, get_engine, get_session_factory
from app.services.embeddings.base import EmbeddingProvider
from app.services.embeddings.ollama import OllamaEmbeddingProvider
from app.services.jobs import JobRunner, ThreadJobRunner
from app.services.knowledge.pipeline import KnowledgeParsePipeline
from app.services.knowledge.service import KnowledgeBaseService
from app.services.knowledge.storage import FileStorage
from app.services.llm.base import LLMProvider
from app.services.llm.ollama_client import OllamaClient
from app.services.llm.ollama_provider import OllamaLLMProvider
from app.services.parsers.registry import ParserRegistry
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


@lru_cache
def get_job_runner() -> JobRunner:
    return ThreadJobRunner(max_workers=get_settings().kb_parse_workers)


@lru_cache
def get_parser_registry() -> ParserRegistry:
    return ParserRegistry()


def get_file_storage(settings: Annotated[Settings, Depends(get_settings)]) -> FileStorage:
    return FileStorage(settings)


def get_kb_service(
    session: Annotated[Session, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
    storage: Annotated[FileStorage, Depends(get_file_storage)],
    runner: Annotated[JobRunner, Depends(get_job_runner)],
    factory: Annotated[sessionmaker[Session], Depends(get_session_factory)],
    registry: Annotated[ParserRegistry, Depends(get_parser_registry)],
) -> KnowledgeBaseService:
    pipeline = KnowledgeParsePipeline(factory, storage, registry)
    return KnowledgeBaseService(session, settings, storage, runner, pipeline)


def build_kb_service(session: Session) -> KnowledgeBaseService:
    """Service outside a request (startup hooks, CLI scripts)."""
    settings = get_settings()
    storage = FileStorage(settings)
    pipeline = KnowledgeParsePipeline(get_session_factory(), storage, get_parser_registry())
    return KnowledgeBaseService(session, settings, storage, get_job_runner(), pipeline)
