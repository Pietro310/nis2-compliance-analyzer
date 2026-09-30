"""Single entry point for every HTTP call to the local Ollama server.

No other module talks to Ollama directly: the LLM provider and the embedding
provider both go through `OllamaClient`, so timeouts, retries, error mapping
and duration logging are handled in one place.

Ollama API reference: https://github.com/ollama/ollama/blob/main/docs/api.md
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from typing import Any

import httpx

from app.core.errors import LLMRequestError, ModelNotInstalledError, OllamaUnavailableError

logger = logging.getLogger(__name__)


def normalize_model_name(name: str) -> str:
    """Ollama treats `model` and `model:latest` as the same model."""
    return name if ":" in name else f"{name}:latest"


@dataclass(frozen=True)
class OllamaModelInfo:
    name: str
    size_bytes: int | None
    digest: str | None
    parameter_size: str | None
    quantization: str | None
    family: str | None


class OllamaClient:
    def __init__(
        self,
        base_url: str,
        *,
        connect_timeout_s: float = 5.0,
        max_retries: int = 2,
        retry_backoff_s: float = 1.0,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.connect_timeout_s = connect_timeout_s
        self.max_retries = max_retries
        self.retry_backoff_s = retry_backoff_s
        self._client = httpx.Client(base_url=self.base_url, transport=transport)

    def close(self) -> None:
        self._client.close()

    # ------------------------------------------------------------------ core
    def _request(
        self,
        method: str,
        path: str,
        *,
        json: dict[str, Any] | None = None,
        timeout_s: float,
        retry: bool = True,
        model: str | None = None,
    ) -> dict[str, Any]:
        """Perform a request with controlled retries on transport errors only.

        HTTP 4xx are never retried (they will not fix themselves). A 404 that
        mentions the model is mapped to MODEL_NOT_INSTALLED.
        """
        timeout = httpx.Timeout(timeout_s, connect=self.connect_timeout_s)
        attempts = 1 + (self.max_retries if retry else 0)
        last_exc: Exception | None = None

        for attempt in range(1, attempts + 1):
            started = time.perf_counter()
            try:
                resp = self._client.request(method, path, json=json, timeout=timeout)
            except (httpx.ConnectError, httpx.ConnectTimeout, httpx.RemoteProtocolError) as exc:
                last_exc = exc
                logger.warning(
                    "Ollama %s %s transport error (attempt %d/%d): %s",
                    method, path, attempt, attempts, exc,
                )
                if attempt < attempts:
                    time.sleep(self.retry_backoff_s * attempt)
                continue
            except httpx.ReadTimeout as exc:
                # A read timeout on generation usually means the model is too
                # slow for the configured timeout: retrying would just double
                # the wait, so fail fast.
                raise LLMRequestError(
                    f"Ollama did not answer within {timeout_s:.0f}s ({path}).",
                    details={"model": model},
                ) from exc

            elapsed_ms = (time.perf_counter() - started) * 1000
            logger.info(
                "Ollama %s %s model=%s status=%d duration_ms=%.0f",
                method, path, model or "-", resp.status_code, elapsed_ms,
            )

            if resp.status_code == 404 and model:
                raise ModelNotInstalledError(
                    f"Model '{model}' is not installed in Ollama. Run: ollama pull {model}",
                    details={"model": model},
                )
            if resp.status_code >= 500 and attempt < attempts:
                last_exc = LLMRequestError(f"Ollama HTTP {resp.status_code}: {resp.text[:300]}")
                time.sleep(self.retry_backoff_s * attempt)
                continue
            if resp.status_code >= 400:
                raise LLMRequestError(
                    f"Ollama HTTP {resp.status_code} on {path}: {resp.text[:300]}",
                    details={"model": model, "status": resp.status_code},
                )
            try:
                return resp.json()
            except ValueError as exc:
                raise LLMRequestError(f"Ollama returned non-JSON response on {path}.") from exc

        if isinstance(last_exc, LLMRequestError):
            raise last_exc
        raise OllamaUnavailableError(
            f"Ollama is not reachable at {self.base_url}. Is `ollama serve` running?",
            details={"base_url": self.base_url},
        ) from last_exc

    # ------------------------------------------------------------- endpoints
    def version(self, timeout_s: float = 3.0) -> str:
        return str(self._request("GET", "/api/version", timeout_s=timeout_s, retry=False)["version"])

    def list_models(self, timeout_s: float = 3.0) -> list[OllamaModelInfo]:
        data = self._request("GET", "/api/tags", timeout_s=timeout_s, retry=False)
        models = []
        for m in data.get("models", []):
            details = m.get("details") or {}
            models.append(
                OllamaModelInfo(
                    name=m.get("name") or m.get("model", ""),
                    size_bytes=m.get("size"),
                    digest=m.get("digest"),
                    parameter_size=details.get("parameter_size"),
                    quantization=details.get("quantization_level"),
                    family=details.get("family"),
                )
            )
        return models

    def has_model(self, model: str, timeout_s: float = 3.0) -> bool:
        wanted = normalize_model_name(model)
        return any(normalize_model_name(m.name) == wanted for m in self.list_models(timeout_s))

    def chat(
        self,
        *,
        model: str,
        messages: list[dict[str, str]],
        format: dict[str, Any] | str | None = None,
        options: dict[str, Any] | None = None,
        think: bool | None = None,
        keep_alive: str | None = None,
        timeout_s: float,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {"model": model, "messages": messages, "stream": False}
        if format is not None:
            payload["format"] = format
        if options:
            payload["options"] = options
        if think is not None:
            payload["think"] = think
        if keep_alive is not None:
            payload["keep_alive"] = keep_alive
        return self._request("POST", "/api/chat", json=payload, timeout_s=timeout_s, model=model)

    def embed(
        self,
        *,
        model: str,
        inputs: list[str],
        keep_alive: str | None = None,
        num_ctx: int | None = None,
        timeout_s: float,
    ) -> list[list[float]]:
        # truncate=false: an input longer than the context window is an ERROR,
        # never silently truncated (a truncated chunk would be embedded wrongly).
        payload: dict[str, Any] = {"model": model, "input": inputs, "truncate": False}
        if keep_alive is not None:
            payload["keep_alive"] = keep_alive
        if num_ctx is not None:
            payload["options"] = {"num_ctx": num_ctx}
        data = self._request("POST", "/api/embed", json=payload, timeout_s=timeout_s, model=model)
        embeddings = data.get("embeddings")
        if not isinstance(embeddings, list) or len(embeddings) != len(inputs):
            raise LLMRequestError(
                "Ollama /api/embed returned an unexpected payload.",
                details={"model": model, "expected": len(inputs)},
            )
        return embeddings
