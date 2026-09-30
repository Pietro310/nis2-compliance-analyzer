"""Vector store abstraction + Qdrant implementation.

The application addresses the index through an ALIAS (QDRANT_COLLECTION); the
physical collections behind it are versioned (`<alias>__v<n>`), which lets a
rebuild with a different embedding model be built side by side and swapped in
atomically, so vectors from different models are never mixed (spec §45).
"""

from __future__ import annotations

import logging
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any

from qdrant_client import QdrantClient
from qdrant_client import models as qm

from app.core.errors import QdrantUnavailableError

logger = logging.getLogger(__name__)

# Payload fields used in filters get an index (spec §12).
KEYWORD_FIELDS = (
    "document_id", "version_id", "authority_level", "document_type", "source_type", "entity_types",
    "sectors", "tags", "requirement_id", "requirement_family", "identifiers", "issuer", "embedding_model",
)
BOOL_FIELDS = ("active", "usable_as_reference")
INTEGER_FIELDS = ("authority_rank", "index_version", "chunk_index")


@dataclass(frozen=True)
class CollectionInfo:
    name: str
    exists: bool
    points_count: int = 0
    vector_size: int | None = None
    distance: str | None = None
    status: str | None = None
    physical_name: str | None = None  # when `name` is an alias


@dataclass(frozen=True)
class VectorPoint:
    id: str
    vector: list[float]
    payload: dict[str, Any]


class VectorStore(ABC):
    @abstractmethod
    def health(self) -> str:
        """Return the server version string, or raise QdrantUnavailableError."""

    @abstractmethod
    def collection_info(self, name: str) -> CollectionInfo: ...

    @abstractmethod
    def resolve_alias(self, alias: str) -> str | None: ...

    @abstractmethod
    def create_collection(self, name: str, dimension: int, distance: str = "Cosine") -> None: ...

    @abstractmethod
    def point_alias_to(self, alias: str, collection: str) -> None:
        """Atomically (re)point `alias` to `collection`."""

    @abstractmethod
    def drop_collection(self, name: str) -> None: ...

    @abstractmethod
    def upsert(self, collection: str, points: list[VectorPoint]) -> None: ...

    @abstractmethod
    def delete_where(self, collection: str, field: str, value: str) -> None: ...

    @abstractmethod
    def delete_ids(self, collection: str, ids: list[str]) -> None: ...

    @abstractmethod
    def set_payload_where(self, collection: str, field: str, value: str, payload: dict[str, Any]) -> None: ...

    @abstractmethod
    def count(self, collection: str, field: str | None = None, value: str | None = None) -> int: ...

    @abstractmethod
    def ids_where(self, collection: str, field: str, value: str) -> list[str]: ...


class QdrantVectorStore(VectorStore):
    def __init__(
        self,
        url: str | None = None,
        *,
        api_key: str | None = None,
        timeout_s: float = 10.0,
        location: str | None = None,
    ) -> None:
        """`location=":memory:"` runs an embedded in-process Qdrant (tests only)."""
        self.url = url or location or "?"
        if location:
            self._client = QdrantClient(location=location)
        else:
            # REST only (no gRPC) to keep the setup simple; the client sends no telemetry.
            self._client = QdrantClient(url=url, api_key=api_key, timeout=int(timeout_s), prefer_grpc=False)

    @property
    def client(self) -> QdrantClient:
        return self._client

    def close(self) -> None:
        self._client.close()

    def _wrap(self, what: str, exc: Exception) -> QdrantUnavailableError:
        return QdrantUnavailableError(f"Errore Qdrant ({what}): {exc}", details={"url": self.url})

    # ----------------------------------------------------------------- read
    def health(self) -> str:
        try:
            info = self._client.info()
        except Exception as exc:
            raise QdrantUnavailableError(
                f"Qdrant is not reachable at {self.url}. Is the container running?",
                details={"url": self.url},
            ) from exc
        return info.version

    def resolve_alias(self, alias: str) -> str | None:
        try:
            aliases = self._client.get_aliases().aliases
        except Exception as exc:
            raise self._wrap("alias", exc) from exc
        return next((a.collection_name for a in aliases if a.alias_name == alias), None)

    def collection_info(self, name: str) -> CollectionInfo:
        physical = self.resolve_alias(name)
        target = physical or name
        try:
            if not self._client.collection_exists(target):
                return CollectionInfo(name=name, exists=False)
            info = self._client.get_collection(target)
        except Exception as exc:
            raise self._wrap(f"collection '{name}'", exc) from exc

        vectors = info.config.params.vectors
        size = distance = None
        if hasattr(vectors, "size"):
            size, distance = vectors.size, str(vectors.distance.value if hasattr(vectors.distance, "value")
                                               else vectors.distance)
        elif isinstance(vectors, dict) and vectors:
            first = next(iter(vectors.values()))
            size, distance = first.size, str(first.distance)
        return CollectionInfo(
            name=name,
            exists=True,
            points_count=info.points_count or 0,
            vector_size=size,
            distance=distance,
            status=str(info.status.value if hasattr(info.status, "value") else info.status),
            physical_name=physical,
        )

    def count(self, collection: str, field: str | None = None, value: str | None = None) -> int:
        flt = self._match(field, value) if field else None
        try:
            return self._client.count(collection, count_filter=flt, exact=True).count
        except Exception as exc:
            raise self._wrap("count", exc) from exc

    def ids_where(self, collection: str, field: str, value: str) -> list[str]:
        ids: list[str] = []
        offset = None
        try:
            while True:
                points, offset = self._client.scroll(
                    collection, scroll_filter=self._match(field, value), limit=256, offset=offset,
                    with_payload=False, with_vectors=False,
                )
                ids.extend(str(p.id) for p in points)
                if offset is None:
                    return ids
        except Exception as exc:
            raise self._wrap("scroll", exc) from exc

    # ---------------------------------------------------------------- write
    def create_collection(self, name: str, dimension: int, distance: str = "Cosine") -> None:
        try:
            self._client.create_collection(
                name, vectors_config=qm.VectorParams(size=dimension, distance=qm.Distance(distance))
            )
            for f in KEYWORD_FIELDS:
                self._client.create_payload_index(name, f, field_schema=qm.PayloadSchemaType.KEYWORD)
            for f in BOOL_FIELDS:
                self._client.create_payload_index(name, f, field_schema=qm.PayloadSchemaType.BOOL)
            for f in INTEGER_FIELDS:
                self._client.create_payload_index(name, f, field_schema=qm.PayloadSchemaType.INTEGER)
        except Exception as exc:
            raise self._wrap(f"create '{name}'", exc) from exc
        logger.info("Created Qdrant collection %s (dim=%d, %s)", name, dimension, distance)

    def point_alias_to(self, alias: str, collection: str) -> None:
        ops: list[Any] = []
        if self.resolve_alias(alias) is not None:
            ops.append(qm.DeleteAliasOperation(delete_alias=qm.DeleteAlias(alias_name=alias)))
        ops.append(qm.CreateAliasOperation(create_alias=qm.CreateAlias(collection_name=collection, alias_name=alias)))
        try:
            self._client.update_collection_aliases(change_aliases_operations=ops)  # single atomic request
        except Exception as exc:
            raise self._wrap("alias swap", exc) from exc
        logger.info("Alias %s -> %s", alias, collection)

    def drop_collection(self, name: str) -> None:
        try:
            if self._client.collection_exists(name):
                self._client.delete_collection(name)
        except Exception as exc:
            raise self._wrap(f"drop '{name}'", exc) from exc

    def upsert(self, collection: str, points: list[VectorPoint]) -> None:
        if not points:
            return
        try:
            self._client.upsert(
                collection,
                points=[qm.PointStruct(id=p.id, vector=p.vector, payload=p.payload) for p in points],
                wait=True,
            )
        except Exception as exc:
            raise self._wrap("upsert", exc) from exc

    def delete_where(self, collection: str, field: str, value: str) -> None:
        try:
            self._client.delete(collection, points_selector=qm.FilterSelector(filter=self._match(field, value)),
                                wait=True)
        except Exception as exc:
            raise self._wrap("delete", exc) from exc

    def delete_ids(self, collection: str, ids: list[str]) -> None:
        if not ids:
            return
        try:
            self._client.delete(collection, points_selector=qm.PointIdsList(points=ids), wait=True)
        except Exception as exc:
            raise self._wrap("delete", exc) from exc

    def set_payload_where(self, collection: str, field: str, value: str, payload: dict[str, Any]) -> None:
        try:
            self._client.set_payload(collection, payload=payload, points=self._match(field, value), wait=True)
        except Exception as exc:
            raise self._wrap("set_payload", exc) from exc

    @staticmethod
    def _match(field: str | None, value: str | None) -> qm.Filter:
        return qm.Filter(must=[qm.FieldCondition(key=field, match=qm.MatchValue(value=value))])
