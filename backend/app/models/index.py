"""Vector index registry, chunk store and embedding cache (Phase 4).

* `VectorIndex`: one row per physical Qdrant collection. The application always
  queries the alias (QDRANT_COLLECTION); a rebuild creates a new physical
  collection and moves the alias atomically. The row records the embedding
  model and the MEASURED vector dimension, so vectors produced by different
  models can never be mixed (spec §45).
* `KnowledgeChunk`: the chunks of every indexed version, with their payload.
  Qdrant holds only the vectors of the versions in use; SQLite keeps the text
  of every chunk ever produced (traceability, keyword search in Phase 5).
* `EmbeddingCacheEntry`: vector cache keyed by (model, SHA-256 of the text),
  so unchanged content is never embedded twice (spec §13).
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import JSON, ForeignKey, Integer, LargeBinary, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base, UTCDateTime
from app.models.knowledge import utcnow


class VectorIndex(Base):
    __tablename__ = "vector_indexes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    alias: Mapped[str] = mapped_column(String(100), index=True)
    collection_name: Mapped[str] = mapped_column(String(120), unique=True)
    index_version: Mapped[int] = mapped_column(Integer)
    embedding_model: Mapped[str] = mapped_column(String(120))
    embedding_dimension: Mapped[int] = mapped_column(Integer)
    distance: Mapped[str] = mapped_column(String(20))
    chunker_version: Mapped[str] = mapped_column(String(20))
    # BUILDING -> ACTIVE -> RETIRED, or FAILED
    status: Mapped[str] = mapped_column(String(20), index=True)
    status_message: Mapped[str | None] = mapped_column(Text)
    chunk_count: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    activated_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    retired_at: Mapped[datetime | None] = mapped_column(UTCDateTime)


class KnowledgeChunk(Base):
    __tablename__ = "kb_chunks"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)  # = Qdrant point id
    version_id: Mapped[str] = mapped_column(ForeignKey("knowledge_versions.id", ondelete="CASCADE"), index=True)
    document_id: Mapped[str] = mapped_column(String(64), index=True)
    chunk_index: Mapped[int] = mapped_column(Integer)
    text: Mapped[str] = mapped_column(Text)
    context_header: Mapped[str] = mapped_column(Text)
    token_estimate: Mapped[int] = mapped_column(Integer)
    text_sha256: Mapped[str] = mapped_column(String(64), index=True)
    payload: Mapped[dict[str, Any]] = mapped_column(JSON)
    chunker_version: Mapped[str] = mapped_column(String(20))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class EmbeddingCacheEntry(Base):
    __tablename__ = "embedding_cache"

    model: Mapped[str] = mapped_column(String(120), primary_key=True)
    text_sha256: Mapped[str] = mapped_column(String(64), primary_key=True)
    dimension: Mapped[int] = mapped_column(Integer)
    vector: Mapped[bytes] = mapped_column(LargeBinary)  # float32 little-endian
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
