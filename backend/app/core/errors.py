"""Structured application errors.

Every error that can reach the API client carries a stable `ErrorCode`.
The client receives only the code and a human-readable message; the full
exception (with traceback) is written to the backend log, never to the user.
"""

from __future__ import annotations

from enum import StrEnum
from typing import Any


class ErrorCode(StrEnum):
    OLLAMA_UNAVAILABLE = "OLLAMA_UNAVAILABLE"
    MODEL_NOT_INSTALLED = "MODEL_NOT_INSTALLED"
    LLM_REQUEST_FAILED = "LLM_REQUEST_FAILED"
    EMBEDDING_FAILED = "EMBEDDING_FAILED"
    QDRANT_UNAVAILABLE = "QDRANT_UNAVAILABLE"
    DATABASE_ERROR = "DATABASE_ERROR"
    UNSUPPORTED_FILE = "UNSUPPORTED_FILE"
    FILE_TOO_LARGE = "FILE_TOO_LARGE"
    PASSWORD_PROTECTED_FILE = "PASSWORD_PROTECTED_FILE"
    OCR_REQUIRED = "OCR_REQUIRED"
    KB_NOT_READY = "KB_NOT_READY"
    PARSING_FAILED = "PARSING_FAILED"
    INDEXING_FAILED = "INDEXING_FAILED"
    ANALYSIS_FAILED = "ANALYSIS_FAILED"
    VALIDATION_ERROR = "VALIDATION_ERROR"
    NOT_FOUND = "NOT_FOUND"
    DUPLICATE_DOCUMENT = "DUPLICATE_DOCUMENT"
    CONFLICT = "CONFLICT"
    INVALID_STATE = "INVALID_STATE"
    INTERNAL_ERROR = "INTERNAL_ERROR"


class AppError(Exception):
    """Base class for errors that are safe to expose (code + message) to clients."""

    code: ErrorCode = ErrorCode.INTERNAL_ERROR
    http_status: int = 500

    def __init__(
        self,
        message: str,
        *,
        code: ErrorCode | None = None,
        http_status: int | None = None,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        if code is not None:
            self.code = code
        if http_status is not None:
            self.http_status = http_status
        self.details = details or {}

    def to_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {"code": str(self.code), "message": self.message}
        if self.details:
            payload["details"] = self.details
        return payload


class OllamaUnavailableError(AppError):
    code = ErrorCode.OLLAMA_UNAVAILABLE
    http_status = 503


class ModelNotInstalledError(AppError):
    code = ErrorCode.MODEL_NOT_INSTALLED
    http_status = 503


class LLMRequestError(AppError):
    code = ErrorCode.LLM_REQUEST_FAILED
    http_status = 502


class EmbeddingError(AppError):
    code = ErrorCode.EMBEDDING_FAILED
    http_status = 502


class QdrantUnavailableError(AppError):
    code = ErrorCode.QDRANT_UNAVAILABLE
    http_status = 503


class UnsupportedFileError(AppError):
    code = ErrorCode.UNSUPPORTED_FILE
    http_status = 415


class PasswordProtectedError(AppError):
    code = ErrorCode.PASSWORD_PROTECTED_FILE
    http_status = 422


class ParsingError(AppError):
    code = ErrorCode.PARSING_FAILED
    http_status = 422


class FileTooLargeError(AppError):
    code = ErrorCode.FILE_TOO_LARGE
    http_status = 413


class NotFoundError(AppError):
    code = ErrorCode.NOT_FOUND
    http_status = 404


class ConflictError(AppError):
    code = ErrorCode.CONFLICT
    http_status = 409


class DuplicateDocumentError(AppError):
    code = ErrorCode.DUPLICATE_DOCUMENT
    http_status = 409


class InvalidStateError(AppError):
    code = ErrorCode.INVALID_STATE
    http_status = 409


class ValidationFailedError(AppError):
    code = ErrorCode.VALIDATION_ERROR
    http_status = 422
