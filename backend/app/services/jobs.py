"""In-process background job runner.

Long operations (parsing now, embedding/indexing and analyses later) run
outside the HTTP request: the API returns immediately and the client polls
the entity status. Heavy LLM work will get its own queue limited by
MAX_CONCURRENT_LLM_JOBS (Phase 7/8); this runner is for light I/O/CPU tasks.

Jobs must be idempotent and persist their own state, because an in-process
queue is lost on restart: pending work is re-queued at startup.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from typing import Any

logger = logging.getLogger(__name__)


class JobRunner:
    def submit(self, name: str, fn: Callable[..., Any], *args: Any) -> Future[Any] | None:
        raise NotImplementedError

    def shutdown(self) -> None:  # pragma: no cover - trivial
        pass


class ThreadJobRunner(JobRunner):
    def __init__(self, max_workers: int = 2) -> None:
        self._pool = ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="job")

    def submit(self, name: str, fn: Callable[..., Any], *args: Any) -> Future[Any]:
        def wrapped() -> Any:
            try:
                return fn(*args)
            except Exception:
                # Jobs record failures in their own entity; this is a last-resort log.
                logger.exception("Background job %s failed", name)
                return None

        logger.info("Queued job %s", name)
        return self._pool.submit(wrapped)

    def shutdown(self) -> None:
        self._pool.shutdown(wait=False, cancel_futures=True)


class InlineJobRunner(JobRunner):
    """Runs jobs synchronously (tests, CLI scripts)."""

    def submit(self, name: str, fn: Callable[..., Any], *args: Any) -> None:
        fn(*args)
        return None
