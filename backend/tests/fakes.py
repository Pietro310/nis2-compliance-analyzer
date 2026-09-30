"""Deterministic test doubles for external services."""

from __future__ import annotations

import hashlib
import math

from app.core.errors import OllamaUnavailableError
from app.services.embeddings.base import EmbeddingProvider


class FakeEmbedder(EmbeddingProvider):
    """Hash-based vectors: same text -> same vector; counts calls to verify caching."""

    def __init__(self, model: str = "fake-embed:1", dim: int = 16) -> None:
        self._model = model
        self._dim = dim
        self.embedded_texts: list[str] = []
        self.fail = False

    @property
    def model_name(self) -> str:
        return self._model

    def is_available(self) -> bool:
        return not self.fail

    def _vec(self, text: str) -> list[float]:
        digest = hashlib.sha256(text.encode()).digest()
        v = [(b - 128) / 128 for b in digest[: self._dim]]
        norm = math.sqrt(sum(x * x for x in v)) or 1.0
        return [x / norm for x in v]

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        if self.fail:
            raise OllamaUnavailableError("Ollama non raggiungibile (test)")
        self.embedded_texts.extend(texts)
        return [self._vec(t) for t in texts]

    def embed_query(self, text: str) -> list[float]:
        return self._vec(text)

    def dimension(self) -> int:
        return self._dim
