"""LLMProvider implementation backed by the local Ollama server."""

from __future__ import annotations

from typing import Any

from app.core.config import Settings
from app.core.errors import AppError, LLMRequestError
from app.services.llm.base import ChatMessage, LLMProvider, LLMResult
from app.services.llm.ollama_client import OllamaClient


class OllamaLLMProvider(LLMProvider):
    def __init__(self, client: OllamaClient, settings: Settings) -> None:
        self._client = client
        self._settings = settings

    @property
    def model_name(self) -> str:
        return self._settings.llm_model

    def is_available(self) -> bool:
        try:
            return self._client.has_model(self.model_name)
        except AppError:
            return False

    def complete(
        self,
        messages: list[ChatMessage],
        *,
        json_schema: dict[str, Any] | None = None,
        temperature: float | None = None,
    ) -> LLMResult:
        s = self._settings
        options = {
            "num_ctx": s.llm_num_ctx,
            "temperature": s.llm_temperature if temperature is None else temperature,
        }
        if s.llm_seed is not None:
            options["seed"] = s.llm_seed
        data = self._client.chat(
            model=self.model_name,
            messages=[{"role": m.role, "content": m.content} for m in messages],
            format=json_schema,
            options=options,
            think=s.llm_think,
            keep_alive=s.llm_keep_alive,
            timeout_s=s.llm_request_timeout_s,
        )
        message = data.get("message") or {}
        content = message.get("content")
        if not isinstance(content, str):
            raise LLMRequestError("Ollama chat response has no message content.")
        # Ollama reports durations in nanoseconds.
        total_ns = data.get("total_duration") or 0
        return LLMResult(
            content=content,
            model=data.get("model", self.model_name),
            duration_ms=total_ns / 1e6,
            prompt_tokens=data.get("prompt_eval_count"),
            completion_tokens=data.get("eval_count"),
            raw_metadata={
                k: data.get(k)
                for k in ("done_reason", "load_duration", "prompt_eval_duration", "eval_duration")
            },
        )
