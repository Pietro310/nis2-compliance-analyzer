"""Indexing against the REAL Ollama embedding model and Qdrant server.

Uses its own alias/collections (it_test_kb*) and a temporary database: the
application's Knowledge Base index is never touched. Run with: pytest -m integration
"""

from __future__ import annotations

import re
import shutil
from collections import Counter

import pytest
from qdrant_client import models as qm
from sqlalchemy.orm import sessionmaker

from app.core.config import PROJECT_ROOT, Settings
from app.core.database import Base, create_db_engine
from app.core.dependencies import assemble_kb_service, get_parser_registry
from app.schemas.knowledge import KnowledgeSourceCreate
from app.services.embeddings.ollama import OllamaEmbeddingProvider
from app.services.jobs import InlineJobRunner
from app.services.knowledge.storage import FileStorage
from app.services.llm.ollama_client import OllamaClient
from app.services.rag.vector_store import QdrantVectorStore

pytestmark = pytest.mark.integration
KB = PROJECT_ROOT / "knowledge-base"
ALIAS = "it_test_kb"


@pytest.fixture
def live(tmp_path):
    base = Settings()
    settings = Settings(data_dir=tmp_path / "data", database_url=f"sqlite:///{tmp_path / 'it.db'}",
                        qdrant_collection=ALIAS)
    settings.ensure_directories()
    engine = create_db_engine(settings.database_url)
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    store = QdrantVectorStore(base.qdrant_url)
    embedder = OllamaEmbeddingProvider(OllamaClient(base.ollama_base_url), base)
    inline = InlineJobRunner()
    session = factory()
    service = assemble_kb_service(session, settings=settings, storage=FileStorage(settings), factory=factory,
                                  registry=get_parser_registry(), embedder=embedder, vector_store=store,
                                  runner=inline, index_runner=inline)
    try:
        yield service, store
    finally:
        session.close()
        if store.resolve_alias(ALIAS):
            store.client.update_collection_aliases(change_aliases_operations=[
                qm.DeleteAliasOperation(delete_alias=qm.DeleteAlias(alias_name=ALIAS))])
        for c in store.client.get_collections().collections:
            if c.name.startswith(f"{ALIAS}__"):
                store.drop_collection(c.name)
        engine.dispose()
        shutil.rmtree(tmp_path, ignore_errors=True)


def _import(service, filename, document_id):
    path = KB / filename
    if not path.exists():
        pytest.skip(f"{filename} not available")
    meta = KnowledgeSourceCreate(
        document_id=document_id, title=filename, version="1", source_type="technical_specification",
        document_type="security_measures", authority_level="authoritative", entity_types=["importante"],
    )
    with path.open("rb") as fh:
        return service.create_source(meta, fh, filename, "application/pdf")


def test_real_embedding_and_qdrant_indexing(live):
    service, store = live
    result = _import(service, "Allegato-1-importanti.pdf", "IT-ALL1")
    assert result.status == "INDEXED", result.latest_version.status_message
    status = service.index_status()
    assert status.active.embedding_dimension == 1024  # measured from qwen3-embedding:0.6b
    assert status.points_count == result.current_version.chunk_count > 0

    # Every ACN measure of Annex 1 becomes (at least) one chunk tagged with its code.
    chunks = service.chunks(result.current_version.id, limit=200).chunks
    reqs = Counter(c.requirement_id for c in chunks if c.requirement_id)
    assert len(reqs) == 37
    assert all(re.match(r"^[A-Z]{2}\.[A-Z]{2,3}-\d{2}$", r) for r in reqs)
    assert max(c.token_estimate for c in chunks) <= 900

    # Semantic sanity: a query about privileged account review lands on access-control measures.
    embedder = service.indexer._embedder
    hits = store.client.query_points(ALIAS, query=embedder.embed_query("revisione degli account privilegiati"),
                                     limit=3, with_payload=True).points
    assert any((h.payload.get("requirement_family") or "").startswith("PR.AA") for h in hits)
