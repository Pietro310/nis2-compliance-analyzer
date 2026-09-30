"""Vector store abstraction + Qdrant implementation.

Phase 1 exposes only health/introspection. Collection creation (with the
vector size measured from the embedding model), upserts and search are added
in the ingestion/retrieval phases on top of this same interface.
"""

from __future__ import annotations

import logging
from abc import ABC, abstractmethod
from dataclasses import dataclass

from qdrant_client import QdrantClient

from app.core.errors import QdrantUnavailableError

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class CollectionInfo:
    name: str
    exists: bool
    points_count: int = 0
    vector_size: int | None = None
    distance: str | None = None
    status: str | None = None


class VectorStore(ABC):
    @abstractmethod
    def health(self) -> str:
        """Return the server version string, or raise QdrantUnavailableError."""

    @abstractmethod
    def collection_info(self, name: str) -> CollectionInfo: ...


class QdrantVectorStore(VectorStore):
    def __init__(self, url: str, *, api_key: str | None = None, timeout_s: float = 10.0) -> None:
        self.url = url
        # REST only (no gRPC) to keep the setup simple; the client sends no telemetry.
        self._client = QdrantClient(url=url, api_key=api_key, timeout=int(timeout_s), prefer_grpc=False)

    @property
    def client(self) -> QdrantClient:
        return self._client

    def close(self) -> None:
        self._client.close()

    def health(self) -> str:
        try:
            info = self._client.info()
        except Exception as exc:
            raise QdrantUnavailableError(
                f"Qdrant is not reachable at {self.url}. Is the container running?",
                details={"url": self.url},
            ) from exc
        return info.version

    def collection_info(self, name: str) -> CollectionInfo:
        try:
            if not self._client.collection_exists(name):
                return CollectionInfo(name=name, exists=False)
            info = self._client.get_collection(name)
        except Exception as exc:
            raise QdrantUnavailableError(f"Qdrant error reading collection '{name}': {exc}") from exc

        vectors = info.config.params.vectors
        size = distance = None
        # Single unnamed vector config vs. named vectors dict.
        if hasattr(vectors, "size"):
            size, distance = vectors.size, str(vectors.distance)
        elif isinstance(vectors, dict) and vectors:
            first = next(iter(vectors.values()))
            size, distance = first.size, str(first.distance)
        return CollectionInfo(
            name=name,
            exists=True,
            points_count=info.points_count or 0,
            vector_size=size,
            distance=distance,
            status=str(info.status),
        )
