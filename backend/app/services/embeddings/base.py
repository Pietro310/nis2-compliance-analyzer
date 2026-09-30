"""Embedding provider abstraction."""

from __future__ import annotations

from abc import ABC, abstractmethod


class EmbeddingProvider(ABC):
    @property
    @abstractmethod
    def model_name(self) -> str: ...

    @abstractmethod
    def is_available(self) -> bool: ...

    @abstractmethod
    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        """Embed passages to be stored in the vector index (batched internally)."""

    @abstractmethod
    def embed_query(self, text: str) -> list[float]:
        """Embed a retrieval query (may apply a query-side instruction)."""

    @abstractmethod
    def dimension(self) -> int:
        """Vector size, measured from the model's real output (never hardcoded)."""
