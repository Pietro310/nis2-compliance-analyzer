"""Structured LLM output validated with Pydantic (spec §27, §38).

* The JSON schema of the Pydantic model is passed to the runtime (constrained output).
* The answer is validated; if it is malformed, ONE controlled repair attempt is made
  (the model sees its answer and the validation errors). If it is still invalid a
  StructuredOutputError is raised: the caller records the failure, never guesses.
* Heavy inferences are serialised by a process-wide semaphore sized by
  MAX_CONCURRENT_LLM_JOBS (default 1 on a 16 GB machine).
* Chain-of-thought is not requested nor stored (think=false); only the structured
  answer and call metadata are kept.
"""

from __future__ import annotations

import json
import logging
import threading
import time
from dataclasses import dataclass, field
from typing import Any

from pydantic import BaseModel, ValidationError

from app.core.errors import AppError, ErrorCode
from app.services.llm.base import ChatMessage, LLMProvider

logger = logging.getLogger(__name__)

_semaphore: threading.BoundedSemaphore | None = None
_semaphore_lock = threading.Lock()


def llm_slot(max_concurrent: int) -> threading.BoundedSemaphore:
    global _semaphore
    with _semaphore_lock:
        if _semaphore is None:
            _semaphore = threading.BoundedSemaphore(max(1, max_concurrent))
        return _semaphore


class StructuredOutputError(AppError):
    code = ErrorCode.ANALYSIS_FAILED
    http_status = 502


@dataclass
class StructuredResult[T]:
    value: T
    raw: str
    attempts: int
    duration_ms: float
    model: str
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    errors: list[str] = field(default_factory=list)

    @property
    def repaired(self) -> bool:
        return self.attempts > 1

    def meta(self) -> dict[str, Any]:
        return {"model": self.model, "attempts": self.attempts, "repaired": self.repaired,
                "duration_ms": round(self.duration_ms), "prompt_tokens": self.prompt_tokens,
                "completion_tokens": self.completion_tokens, "validation_errors": self.errors}


def _errors(exc: Exception) -> list[str]:
    if isinstance(exc, ValidationError):
        return [f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in exc.errors()][:10]
    return [str(exc)[:300]]


def run_structured[T: BaseModel](
    provider: LLMProvider,
    messages: list[ChatMessage],
    model_cls: type[T],
    *,
    max_concurrent: int = 1,
    max_repairs: int = 1,
) -> StructuredResult[T]:
    schema = model_cls.model_json_schema()
    history = list(messages)
    errors: list[str] = []
    started = time.perf_counter()
    prompt_tokens = completion_tokens = 0
    last_raw = ""
    for attempt in range(1, max_repairs + 2):
        with llm_slot(max_concurrent):
            result = provider.complete(history, json_schema=schema)
        prompt_tokens += result.prompt_tokens or 0
        completion_tokens += result.completion_tokens or 0
        last_raw = result.content
        try:
            value = model_cls.model_validate(json.loads(result.content))
            return StructuredResult(value=value, raw=result.content, attempts=attempt,
                                    duration_ms=(time.perf_counter() - started) * 1000, model=result.model,
                                    prompt_tokens=prompt_tokens, completion_tokens=completion_tokens, errors=errors)
        except (json.JSONDecodeError, ValidationError) as exc:
            errs = _errors(exc)
            errors.extend(errs)
            logger.warning("Invalid structured output (attempt %d): %s", attempt, errs)
            history = [*history, ChatMessage("assistant", result.content), ChatMessage(
                "user",
                "La risposta non rispetta lo schema JSON richiesto. Errori: " + "; ".join(errs)
                + ". Rispondi di nuovo SOLO con un oggetto JSON valido conforme allo schema, senza testo aggiuntivo.",
            )]
    raise StructuredOutputError(
        "Il modello non ha prodotto un output strutturato valido dopo un tentativo di correzione.",
        details={"errors": errors, "raw_excerpt": last_raw[:500]},
    )
