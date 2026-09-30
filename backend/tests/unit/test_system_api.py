from datetime import UTC, datetime

import httpx
from fastapi.testclient import TestClient
from sqlalchemy import create_engine

from app.core.config import Settings
from app.core.dependencies import get_system_status_service
from app.core.errors import QdrantUnavailableError
from app.main import app
from app.services.llm.ollama_client import OllamaClient
from app.services.rag.vector_store import CollectionInfo, QdrantVectorStore
from app.services.system.status import SystemStatusService


class FakeVectorStore(QdrantVectorStore):
    """In-memory Qdrant with controllable health/collection state."""

    def __init__(self, up=True, points=0):
        super().__init__(location=":memory:")
        self.up, self.points = up, points

    def health(self):
        if not self.up:
            raise QdrantUnavailableError("down")
        return "1.19.1"

    def collection_info(self, name):
        return CollectionInfo(name=name, exists=self.points > 0, points_count=self.points, vector_size=1024)


def ollama(models=("qwen3.5:9b", "qwen3-embedding:0.6b"), up=True) -> OllamaClient:
    def handler(request):
        if not up:
            raise httpx.ConnectError("refused", request=request)
        if request.url.path == "/api/version":
            return httpx.Response(200, json={"version": "0.35.0"})
        return httpx.Response(200, json={"models": [{"name": m} for m in models]})

    return OllamaClient("http://o.test", transport=httpx.MockTransport(handler), max_retries=0)


def status_with(**kw):
    svc = SystemStatusService(
        Settings(_env_file=None),
        create_engine("sqlite:///:memory:"),
        kw.get("ollama", ollama()),
        kw.get("vs", FakeVectorStore()),
    )
    app.dependency_overrides[get_system_status_service] = lambda: svc
    try:
        return TestClient(app).get("/api/system/status")
    finally:
        app.dependency_overrides.clear()


def test_health():
    r = TestClient(app).get("/api/health")
    assert r.status_code == 200
    assert r.json()["status"] == "ok"
    assert "X-Request-ID" in r.headers


def test_status_all_up_but_kb_empty_is_degraded():
    body = status_with().json()
    assert body["backend"] == "ok"
    assert body["database"] == "ok"
    assert body["ollama"] == "ok"
    assert body["qdrant"] == "ok"
    assert body["llm_model"] == "available"
    assert body["embedding_model"] == "available"
    assert body["knowledge_base"] == "not_configured"
    assert body["overall"] == "degraded"


def test_status_ready_when_kb_indexed():
    body = status_with(vs=FakeVectorStore(points=42)).json()
    assert body["knowledge_base"] == "ready"
    assert body["overall"] == "ok"
    datetime.fromisoformat(body["checked_at"]).astimezone(UTC)


def test_status_reports_missing_model():
    body = status_with(ollama=ollama(models=("qwen3.5:9b",))).json()
    assert body["embedding_model"] == "not_installed"
    assert "ollama pull" in body["details"]["embedding_model"]["message"]


def test_status_when_services_down():
    body = status_with(ollama=ollama(up=False), vs=FakeVectorStore(up=False)).json()
    assert body["ollama"] == "error"
    assert body["qdrant"] == "error"
    assert body["llm_model"] == "unknown"
    assert body["knowledge_base"] == "unknown"
    assert body["overall"] == "degraded"


def test_unknown_route_returns_structured_error():
    r = TestClient(app).get("/api/does-not-exist")
    assert r.status_code == 404
    assert r.json()["error"]["code"] == "NOT_FOUND"


def test_unhandled_exception_hides_traceback():
    def boom():
        raise RuntimeError("secret internal detail")

    app.dependency_overrides[get_system_status_service] = boom
    try:
        r = TestClient(app, raise_server_exceptions=False).get("/api/system/status")
    finally:
        app.dependency_overrides.clear()
    assert r.status_code == 500
    body = r.json()
    assert body["error"]["code"] == "INTERNAL_ERROR"
    assert "secret internal detail" not in r.text
    assert body["error"]["request_id"] != "-"


def test_validator_errors_are_reported_as_422_not_500(client):
    # A field_validator raising ValueError puts the exception object in the error context.
    r = client.post("/api/analyses", json={"entity_type": "importante", "documents": [
        {"document_id": "x"}, {"document_id": "x"}]})
    assert r.status_code == 422
    body = r.json()["error"]
    assert body["code"] == "VALIDATION_ERROR" and "più volte" in body["details"][0]["msg"]
