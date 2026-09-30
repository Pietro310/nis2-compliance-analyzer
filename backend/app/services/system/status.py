"""Aggregated system health check used by GET /api/system/status.

Each check is independent and cheap: it only reads state (no model loading,
no embedding call), so the endpoint stays fast even on a cold machine.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime

from sqlalchemy import Engine, text

from app.core.config import Settings
from app.core.database import check_database
from app.core.errors import AppError
from app.schemas.system import (
    ComponentDetail,
    ComponentState,
    KnowledgeBaseState,
    ModelState,
    OverallState,
    SystemStatus,
)
from app.services.llm.ollama_client import OllamaClient, normalize_model_name
from app.services.rag.vector_store import VectorStore

logger = logging.getLogger(__name__)


class SystemStatusService:
    def __init__(
        self,
        settings: Settings,
        engine: Engine,
        ollama: OllamaClient,
        vector_store: VectorStore,
    ) -> None:
        self._settings = settings
        self._engine = engine
        self._ollama = ollama
        self._vector_store = vector_store

    def check(self) -> SystemStatus:
        s = self._settings
        timeout = s.status_check_timeout_s
        details: dict[str, ComponentDetail] = {
            "backend": ComponentDetail(
                status="ok", info={"version": s.app_version, "env": s.app_env}
            )
        }

        # --- Database --------------------------------------------------------
        db_ok, revision, db_err = check_database(self._engine)
        database = ComponentState.OK if db_ok else ComponentState.ERROR
        details["database"] = ComponentDetail(
            status=database,
            message=db_err
            or (None if revision else "Database reachable; migrations not applied yet."),
            info={
                "dialect": self._engine.dialect.name,
                "alembic_revision": revision,
            },
        )

        # --- Ollama + models --------------------------------------------------
        llm_state = emb_state = ModelState.UNKNOWN
        try:
            version = self._ollama.version(timeout_s=timeout)
            installed = {
                normalize_model_name(m.name): m for m in self._ollama.list_models(timeout_s=timeout)
            }
            ollama = ComponentState.OK
            details["ollama"] = ComponentDetail(
                status="ok",
                info={"base_url": s.ollama_base_url, "version": version, "models": sorted(installed)},
            )
            llm_state, details["llm_model"] = self._model_detail(s.llm_model, installed)
            emb_state, details["embedding_model"] = self._model_detail(s.embedding_model, installed)
        except AppError as exc:
            logger.warning("Ollama status check failed: %s", exc.message)
            ollama = ComponentState.ERROR
            details["ollama"] = ComponentDetail(
                status="error", message=exc.message, info={"base_url": s.ollama_base_url}
            )
            for key, model in (("llm_model", s.llm_model), ("embedding_model", s.embedding_model)):
                details[key] = ComponentDetail(
                    status=ModelState.UNKNOWN,
                    message="Ollama unreachable.",
                    info={"model": model},
                )

        # --- Qdrant + knowledge base -----------------------------------------
        kb_state = KnowledgeBaseState.UNKNOWN
        try:
            q_version = self._vector_store.health()
            qdrant = ComponentState.OK
            details["qdrant"] = ComponentDetail(
                status="ok", info={"url": s.qdrant_url, "version": q_version}
            )
            coll = self._vector_store.collection_info(s.qdrant_collection)
            if coll.exists and coll.points_count > 0:
                kb_state = KnowledgeBaseState.READY
                kb_msg = None
            else:
                kb_state = KnowledgeBaseState.NOT_CONFIGURED
                kb_msg = "Knowledge Base non configurata: caricare e indicizzare le fonti."
            details["knowledge_base"] = ComponentDetail(
                status=kb_state,
                message=kb_msg,
                info={
                    "collection": coll.name,
                    "exists": coll.exists,
                    "points_count": coll.points_count,
                    "vector_size": coll.vector_size,
                    "distance": coll.distance,
                },
            )
        except AppError as exc:
            logger.warning("Qdrant status check failed: %s", exc.message)
            qdrant = ComponentState.ERROR
            details["qdrant"] = ComponentDetail(
                status="error", message=exc.message, info={"url": s.qdrant_url}
            )
            details["knowledge_base"] = ComponentDetail(
                status=kb_state, message="Qdrant unreachable.", info={"collection": s.qdrant_collection}
            )

        # Sources registered in the application database (independent of Qdrant).
        kb_detail = details["knowledge_base"]
        kb_detail.info.update(self._kb_registry_counts())
        active_model = kb_detail.info.get("index_embedding_model")
        if kb_state is KnowledgeBaseState.READY and active_model and active_model != s.embedding_model:
            kb_state = KnowledgeBaseState.STALE
            kb_detail.status = kb_state
            kb_detail.message = (
                f"Indice creato con '{active_model}' ma il modello configurato è '{s.embedding_model}': "
                "ricostruire l'indice."
            )
        if kb_state is KnowledgeBaseState.NOT_CONFIGURED and kb_detail.info.get("sources_registered"):
            kb_detail.message = (
                f"{kb_detail.info['sources_registered']} fonti registrate, "
                "nessuna ancora indicizzata."
            )

        if database is ComponentState.ERROR:
            overall = OverallState.DOWN
        elif (
            ollama is ComponentState.OK
            and qdrant is ComponentState.OK
            and llm_state is ModelState.AVAILABLE
            and emb_state is ModelState.AVAILABLE
            and kb_state is KnowledgeBaseState.READY
        ):
            overall = OverallState.OK
        else:
            overall = OverallState.DEGRADED

        return SystemStatus(
            backend=ComponentState.OK,
            database=database,
            qdrant=qdrant,
            ollama=ollama,
            llm_model=llm_state,
            embedding_model=emb_state,
            knowledge_base=kb_state,
            overall=overall,
            checked_at=datetime.now(UTC),
            details=details,
        )

    def _kb_registry_counts(self) -> dict[str, object]:
        try:
            with self._engine.connect() as conn:
                registered = conn.execute(text("SELECT COUNT(*) FROM knowledge_documents")).scalar() or 0
                processed = conn.execute(text(
                    "SELECT COUNT(*) FROM knowledge_documents d JOIN knowledge_versions v "
                    "ON v.document_pk = d.id AND v.is_current = :cur WHERE d.active = :act "
                    "AND v.status = 'INDEXED'"
                ), {"cur": True, "act": True}).scalar() or 0
                index = conn.execute(text(
                    "SELECT embedding_model, embedding_dimension, index_version FROM vector_indexes "
                    "WHERE alias = :alias AND status = 'ACTIVE'"
                ), {"alias": self._settings.qdrant_collection}).first()
            counts: dict[str, object] = {"sources_registered": registered, "sources_indexed": processed}
            if index is not None:
                counts |= {"index_embedding_model": index[0], "index_dimension": index[1], "index_version": index[2]}
            return counts
        except Exception:  # noqa: BLE001 - tables missing until migrations are applied
            return {"sources_registered": None, "registry_error": "migrations not applied"}

    @staticmethod
    def _model_detail(model: str, installed: dict) -> tuple[ModelState, ComponentDetail]:
        info = installed.get(normalize_model_name(model))
        if info is None:
            return ModelState.NOT_INSTALLED, ComponentDetail(
                status=ModelState.NOT_INSTALLED,
                message=f"Model not installed. Run: ollama pull {model}",
                info={"model": model},
            )
        return ModelState.AVAILABLE, ComponentDetail(
            status=ModelState.AVAILABLE,
            info={
                "model": model,
                "size_bytes": info.size_bytes,
                "parameter_size": info.parameter_size,
                "quantization": info.quantization,
                "family": info.family,
            },
        )
