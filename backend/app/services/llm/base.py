"""LLM provider abstraction.

Business logic depends on `LLMProvider`, never on Ollama directly, so the
model/runtime can be swapped via configuration.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class ChatMessage:
    role: str  # "system" | "user" | "assistant"
    content: str


@dataclass(frozen=True)
class LLMResult:
    content: str
    model: str
    duration_ms: float
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    raw_metadata: dict[str, Any] = field(default_factory=dict)


class LLMProvider(ABC):
    @property
    @abstractmethod
    def model_name(self) -> str: ...

    @abstractmethod
    def is_available(self) -> bool:
        """True if the runtime is reachable and the configured model is installed."""

    @abstractmethod
    def complete(
        self,
        messages: list[ChatMessage],
        *,
        json_schema: dict[str, Any] | None = None,
        temperature: float | None = None,
    ) -> LLMResult:
        """Run a chat completion.

        When `json_schema` is given the runtime is asked to constrain the output
        to that JSON schema. Validation of the result against the Pydantic model
        (and the single controlled repair/retry) is the caller's job.
        """
