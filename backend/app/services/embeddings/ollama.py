"""EmbeddingProvider backed by Ollama's /api/embed endpoint."""

from __future__ import annotations

import logging

from app.core.config import Settings
from app.core.errors import AppError, EmbeddingError
from app.services.embeddings.base import EmbeddingProvider
from app.services.llm.ollama_client import OllamaClient

logger = logging.getLogger(__name__)

# Qwen3-Embedding is instruction-aware on the query side only; documents are
# embedded as-is. See the model card on ollama.com/library/qwen3-embedding.
DEFAULT_QUERY_INSTRUCTION = (
    "Given a question or requirement about NIS2 cybersecurity compliance, "
    "retrieve the regulatory passages that answer or define it"
)


class OllamaEmbeddingProvider(EmbeddingProvider):
    def __init__(
        self,
        client: OllamaClient,
        settings: Settings,
        query_instruction: str | None = DEFAULT_QUERY_INSTRUCTION,
    ) -> None:
        self._client = client
        self._settings = settings
        self._query_instruction = query_instruction
        self._dimension: int | None = None

    @property
    def model_name(self) -> str:
        return self._settings.embedding_model

    def is_available(self) -> bool:
        try:
            return self._client.has_model(self.model_name)
        except AppError:
            return False

    def _embed(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        batch = max(1, self._settings.embedding_batch_size)
        out: list[list[float]] = []
        for i in range(0, len(texts), batch):
            vectors = self._client.embed(
                model=self.model_name,
                inputs=texts[i : i + batch],
                keep_alive=self._settings.llm_keep_alive,
                num_ctx=self._settings.embedding_num_ctx,
                timeout_s=self._settings.embedding_request_timeout_s,
            )
            out.extend(vectors)
        dims = {len(v) for v in out}
        if len(dims) != 1:
            raise EmbeddingError(f"Inconsistent embedding dimensions returned: {sorted(dims)}")
        dim = dims.pop()
        if self._dimension is None:
            self._dimension = dim
        elif dim != self._dimension:
            raise EmbeddingError(
                f"Embedding dimension changed from {self._dimension} to {dim}; "
                "the model was probably replaced. Rebuild the index."
            )
        return out

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return self._embed(texts)

    def embed_query(self, text: str) -> list[float]:
        query = f"Instruct: {self._query_instruction}\nQuery: {text}" if self._query_instruction else text
        return self._embed([query])[0]

    def embed_queries(self, texts: list[str], *, instruction: str | None = None) -> list[list[float]]:
        task = instruction or self._query_instruction
        return self._embed([f"Instruct: {task}\nQuery: {t}" if task else t for t in texts])

    def dimension(self) -> int:
        if self._dimension is None:
            self._embed(["dimension probe"])
            logger.info("Embedding model %s dimension=%s", self.model_name, self._dimension)
        assert self._dimension is not None
        return self._dimension
