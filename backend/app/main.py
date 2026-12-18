"""FastAPI application factory."""

from __future__ import annotations

import logging
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.api.router import api_router
from app.core.config import get_settings
from app.core.errors import AppError, ErrorCode
from app.core.logging import configure_logging, request_id_var

logger = logging.getLogger(__name__)


def _error(
    status: int, code: ErrorCode | str, message: str, request_id: str, **extra: object
) -> JSONResponse:
    body = {"error": {"code": str(code), "message": message, "request_id": request_id, **extra}}
    return JSONResponse(status_code=status, content=body, headers={"X-Request-ID": request_id})


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    settings = get_settings()
    settings.ensure_directories()
    logger.info(
        "Starting %s v%s (env=%s) llm=%s embedding=%s qdrant=%s",
        settings.app_name, settings.app_version, settings.app_env,
        settings.llm_model, settings.embedding_model, settings.qdrant_url,
    )
    from app.core import dependencies
    from app.core.database import get_session_factory

    # The job queue is in-process: re-queue work interrupted by a restart.
    try:
        with get_session_factory()() as session:
            dependencies.build_kb_service(session).resume_pending()
    except Exception:  # noqa: BLE001 - e.g. migrations not applied yet; reported by /system/status
        logger.warning("Could not resume pending Knowledge Base jobs", exc_info=True)
    try:
        from app.services.job_store import JobStore

        interrupted = JobStore(get_session_factory()).fail_interrupted()
        if interrupted:
            logger.warning("%d background jobs interrupted by the restart marked FAILED", interrupted)
    except Exception:  # noqa: BLE001
        logger.warning("Could not check interrupted jobs", exc_info=True)
    try:
        with get_session_factory()() as session:
            service = dependencies.build_analysis_service(session)
            interrupted = service.fail_interrupted()
            orphans = service.cleanup_orphans()
        if interrupted or orphans:
            logger.warning("Analyses interrupted by the restart: %d marked FAILED; expired uploads removed: %d",
                           interrupted, orphans)
    except Exception:  # noqa: BLE001
        logger.warning("Could not check interrupted analyses", exc_info=True)
    yield
    for runner in (dependencies.get_job_runner, dependencies.get_index_runner, dependencies.get_llm_runner,
                   dependencies.get_analysis_runner):
        if runner.cache_info().currsize:
            runner().shutdown()
    # Close long-lived HTTP clients if they were created.
    for factory in (dependencies.get_ollama_client, dependencies.get_vector_store):
        if factory.cache_info().currsize:
            factory().close()


def _rid(request: Request) -> str:
    return getattr(request.state, "request_id", None) or request_id_var.get()


def create_app() -> FastAPI:
    settings = get_settings()
    configure_logging(settings.log_level)

    app = FastAPI(
        title=settings.app_name,
        version=settings.app_version,
        lifespan=lifespan,
        # Interactive docs only outside production.
        docs_url="/api/docs" if settings.app_env != "production" else None,
        redoc_url=None,
        openapi_url="/api/openapi.json" if settings.app_env != "production" else None,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=False,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
        allow_headers=["*"],
        expose_headers=["X-Request-ID"],
    )

    @app.middleware("http")
    async def request_id_middleware(request: Request, call_next):  # type: ignore[no-untyped-def]
        rid = request.headers.get("X-Request-ID") or uuid.uuid4().hex[:12]
        request.state.request_id = rid
        token = request_id_var.set(rid)
        try:
            response = await call_next(request)
        finally:
            request_id_var.reset(token)
        response.headers["X-Request-ID"] = rid
        return response

    @app.exception_handler(AppError)
    async def app_error_handler(req: Request, exc: AppError) -> JSONResponse:
        logger.warning("AppError %s: %s details=%s", exc.code, exc.message, exc.details)
        return _error(exc.http_status, exc.code, exc.message, _rid(req),
                      **({"details": exc.details} if exc.details else {}))

    @app.exception_handler(RequestValidationError)
    async def validation_handler(req: Request, exc: RequestValidationError) -> JSONResponse:
        # Only loc/msg/type: `ctx` may hold exception objects and `input` may echo large payloads.
        errors = [{"loc": list(e.get("loc", ())), "msg": e.get("msg", ""), "type": e.get("type", "")}
                  for e in exc.errors()]
        return _error(422, ErrorCode.VALIDATION_ERROR, "Invalid request.", _rid(req), details=errors)

    @app.exception_handler(StarletteHTTPException)
    async def http_handler(req: Request, exc: StarletteHTTPException) -> JSONResponse:
        code = ErrorCode.NOT_FOUND if exc.status_code == 404 else ErrorCode.INTERNAL_ERROR
        return _error(exc.status_code, code, str(exc.detail), _rid(req))

    @app.exception_handler(Exception)
    async def unhandled_handler(req: Request, exc: Exception) -> JSONResponse:
        # Full traceback goes to the log only; the client gets a generic message.
        rid = _rid(req)
        token = request_id_var.set(rid)
        try:
            logger.exception("Unhandled error on %s %s", req.method, req.url.path)
        finally:
            request_id_var.reset(token)
        return _error(500, ErrorCode.INTERNAL_ERROR,
                      "Errore interno. Consultare i log del backend con il request_id indicato.", rid)

    app.include_router(api_router)
    return app


app = create_app()
