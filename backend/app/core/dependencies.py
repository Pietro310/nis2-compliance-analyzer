"""Composition root: builds the long-lived service singletons.

Swapping an implementation (another LLM runtime, embedding model or vector
DB) means changing only the factory functions in this module.
Tests override these via `app.dependency_overrides`.
"""

from __future__ import annotations

from collections.abc import Callable
from functools import lru_cache
from typing import Annotated

from fastapi import Depends
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import Settings, get_settings
from app.core.database import get_db, get_engine, get_session_factory
from app.services.analysis.pipeline import AnalysisPipeline
from app.services.analysis.service import AnalysisService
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
from app.services.rag.indexer import KnowledgeIndexer
from app.services.rag.retrieval import RetrievalEngine
from app.services.rag.vector_store import QdrantVectorStore, VectorStore
from app.services.requirements.service import RequirementsService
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


@lru_cache
def get_index_runner() -> JobRunner:
    # One worker: indexing and rebuilds are serialised (Ollama + Qdrant writes).
    return ThreadJobRunner(max_workers=1)


def assemble_kb_service(
    session: Session,
    *,
    settings: Settings,
    storage: FileStorage,
    factory: sessionmaker[Session] | Callable[[], Session],
    registry: ParserRegistry,
    embedder: EmbeddingProvider,
    vector_store: VectorStore,
    runner: JobRunner,
    index_runner: JobRunner,
) -> KnowledgeBaseService:
    """Wire parse -> index chaining. Shared by the API, startup hooks and CLI scripts."""
    indexer = KnowledgeIndexer(factory, storage, embedder, vector_store, settings)

    def on_parsed(version_id: str) -> None:
        index_runner.submit(f"kb-index:{version_id}", indexer.index_version, version_id)

    pipeline = KnowledgeParsePipeline(factory, storage, registry, on_parsed=on_parsed)
    return KnowledgeBaseService(session, settings, storage, runner, pipeline, indexer, index_runner)


def get_kb_service(
    session: Annotated[Session, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
    storage: Annotated[FileStorage, Depends(get_file_storage)],
    runner: Annotated[JobRunner, Depends(get_job_runner)],
    index_runner: Annotated[JobRunner, Depends(get_index_runner)],
    factory: Annotated[sessionmaker[Session], Depends(get_session_factory)],
    registry: Annotated[ParserRegistry, Depends(get_parser_registry)],
    embedder: Annotated[EmbeddingProvider, Depends(get_embedding_provider)],
    vector_store: Annotated[VectorStore, Depends(get_vector_store)],
) -> KnowledgeBaseService:
    return assemble_kb_service(session, settings=settings, storage=storage, factory=factory, registry=registry,
                               embedder=embedder, vector_store=vector_store, runner=runner,
                               index_runner=index_runner)


def build_kb_service(
    session: Session, *, runner: JobRunner | None = None, index_runner: JobRunner | None = None
) -> KnowledgeBaseService:
    """Service outside a request (startup hooks, CLI scripts)."""
    settings = get_settings()
    return assemble_kb_service(
        session, settings=settings, storage=FileStorage(settings), factory=get_session_factory(),
        registry=get_parser_registry(), embedder=get_embedding_provider(), vector_store=get_vector_store(),
        runner=runner or get_job_runner(), index_runner=index_runner or get_index_runner(),
    )


def get_retrieval_engine(
    session: Annotated[Session, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
    embedder: Annotated[EmbeddingProvider, Depends(get_embedding_provider)],
    vector_store: Annotated[VectorStore, Depends(get_vector_store)],
) -> RetrievalEngine:
    return RetrievalEngine(session, settings, embedder, vector_store)


@lru_cache
def get_llm_runner() -> JobRunner:
    # Heavy LLM work: one worker; inferences are additionally serialised by MAX_CONCURRENT_LLM_JOBS.
    return ThreadJobRunner(max_workers=1)


def get_requirements_service(
    session: Annotated[Session, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
    storage: Annotated[FileStorage, Depends(get_file_storage)],
    llm: Annotated[LLMProvider, Depends(get_llm_provider)],
    llm_runner: Annotated[JobRunner, Depends(get_llm_runner)],
    factory: Annotated[sessionmaker[Session], Depends(get_session_factory)],
) -> RequirementsService:
    return RequirementsService(session, settings, storage, llm, llm_runner, factory)


@lru_cache
def get_analysis_runner() -> JobRunner:
    # One analysis at a time (spec §38); its LLM calls also share the MAX_CONCURRENT_LLM_JOBS slot.
    return ThreadJobRunner(max_workers=1)


def get_analysis_service(
    session: Annotated[Session, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
    storage: Annotated[FileStorage, Depends(get_file_storage)],
    runner: Annotated[JobRunner, Depends(get_analysis_runner)],
    factory: Annotated[sessionmaker[Session], Depends(get_session_factory)],
    registry: Annotated[ParserRegistry, Depends(get_parser_registry)],
    embedder: Annotated[EmbeddingProvider, Depends(get_embedding_provider)],
    llm: Annotated[LLMProvider, Depends(get_llm_provider)],
    vector_store: Annotated[VectorStore, Depends(get_vector_store)],
) -> AnalysisService:
    pipeline = AnalysisPipeline(factory, settings, storage, registry, embedder, llm, vector_store)
    return AnalysisService(session, settings, storage, runner, pipeline.run, llm.model_name, embedder.model_name)


def build_analysis_service(session: Session) -> AnalysisService:
    """Service outside a request (startup hooks)."""
    settings = get_settings()
    storage = FileStorage(settings)
    llm, embedder = get_llm_provider(), get_embedding_provider()
    pipeline = AnalysisPipeline(get_session_factory(), settings, storage, get_parser_registry(), embedder, llm,
                                get_vector_store())
    return AnalysisService(session, settings, storage, get_analysis_runner(), pipeline.run, llm.model_name,
                           embedder.model_name)
