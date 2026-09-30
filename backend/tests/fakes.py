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

    def embed_queries(self, texts: list[str], *, instruction: str | None = None) -> list[list[float]]:
        return [self._vec(t) for t in texts]

    def dimension(self) -> int:
        return self._dim


class FakeLLM:
    """Scripted LLM: returns the queued answers in order (strings or callables of the messages)."""

    model_name = "fake-llm:1"

    def __init__(self, answers=None):
        self.answers = list(answers or [])
        self.calls: list[list] = []

    def is_available(self) -> bool:
        return True

    def complete(self, messages, *, json_schema=None, temperature=None):
        from app.services.llm.base import LLMResult

        self.calls.append(messages)
        answer = self.answers.pop(0) if self.answers else "{}"
        content = answer(messages) if callable(answer) else answer
        return LLMResult(content=content, model=self.model_name, duration_ms=1.0, prompt_tokens=10,
                         completion_tokens=5)


class BagOfWordsEmbedder(FakeEmbedder):
    """Word-overlap vectors: texts sharing words are similar (meaningful cosine in discovery tests)."""

    def __init__(self, model: str = "fake-bow:1", dim: int = 512) -> None:
        super().__init__(model=model, dim=dim)

    def _vec(self, text: str) -> list[float]:
        import re

        v = [0.0] * self._dim
        for word in re.findall(r"\w{4,}", text.lower()):
            v[int(hashlib.sha1(word.encode()).hexdigest(), 16) % self._dim] += 1.0
        norm = math.sqrt(sum(x * x for x in v)) or 1.0
        return [x / norm for x in v]
