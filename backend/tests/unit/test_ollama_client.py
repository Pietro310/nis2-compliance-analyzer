import json

import httpx
import pytest

from app.core.config import Settings
from app.core.errors import LLMRequestError, ModelNotInstalledError, OllamaUnavailableError
from app.services.embeddings.ollama import OllamaEmbeddingProvider
from app.services.llm.base import ChatMessage
from app.services.llm.ollama_client import OllamaClient, normalize_model_name
from app.services.llm.ollama_provider import OllamaLLMProvider

TAGS = {
    "models": [
        {"name": "qwen3.5:9b", "size": 1, "details": {"parameter_size": "9B"}},
        {"name": "qwen3-embedding:0.6b", "size": 1, "details": {}},
    ]
}


def make_client(handler, **kw) -> OllamaClient:
    return OllamaClient("http://ollama.test", transport=httpx.MockTransport(handler), retry_backoff_s=0, **kw)


def test_normalize_model_name():
    assert normalize_model_name("llama3") == "llama3:latest"
    assert normalize_model_name("qwen3.5:9b") == "qwen3.5:9b"


def test_has_model():
    c = make_client(lambda r: httpx.Response(200, json=TAGS))
    assert c.has_model("qwen3.5:9b")
    assert not c.has_model("qwen3.5:27b")


def test_unreachable_raises_ollama_unavailable_after_retries():
    calls = {"n": 0}

    def handler(request):
        calls["n"] += 1
        raise httpx.ConnectError("refused", request=request)

    c = make_client(handler, max_retries=2)
    with pytest.raises(OllamaUnavailableError):
        c.chat(model="m", messages=[], timeout_s=1)
    assert calls["n"] == 3  # 1 attempt + 2 retries


def test_health_calls_are_not_retried():
    calls = {"n": 0}

    def handler(request):
        calls["n"] += 1
        raise httpx.ConnectError("refused", request=request)

    with pytest.raises(OllamaUnavailableError):
        make_client(handler, max_retries=2).version()
    assert calls["n"] == 1


def test_missing_model_maps_to_model_not_installed():
    c = make_client(lambda r: httpx.Response(404, json={"error": "model 'x' not found"}))
    with pytest.raises(ModelNotInstalledError):
        c.chat(model="x", messages=[], timeout_s=1)


def test_client_errors_are_not_retried():
    calls = {"n": 0}

    def handler(request):
        calls["n"] += 1
        return httpx.Response(400, json={"error": "bad"})

    with pytest.raises(LLMRequestError):
        make_client(handler, max_retries=2).chat(model="m", messages=[], timeout_s=1)
    assert calls["n"] == 1


def test_llm_provider_sends_schema_and_config_options():
    seen = {}

    def handler(request):
        seen.update(json.loads(request.content))
        return httpx.Response(
            200,
            json={"model": "qwen3.5:9b", "message": {"role": "assistant", "content": "{}"},
                  "total_duration": 2_000_000, "prompt_eval_count": 5, "eval_count": 2},
        )

    s = Settings(_env_file=None, llm_num_ctx=4096, llm_think=False)
    p = OllamaLLMProvider(make_client(handler), s)
    schema = {"type": "object"}
    res = p.complete([ChatMessage("user", "hi")], json_schema=schema)
    assert seen["model"] == s.llm_model
    assert seen["format"] == schema
    assert seen["options"]["num_ctx"] == 4096
    assert seen["think"] is False
    assert seen["stream"] is False
    assert res.content == "{}" and res.duration_ms == 2.0 and res.prompt_tokens == 5


def test_embedding_provider_batches_and_measures_dimension():
    batches = []

    def handler(request):
        inputs = json.loads(request.content)["input"]
        batches.append(len(inputs))
        return httpx.Response(200, json={"embeddings": [[0.1, 0.2, 0.3] for _ in inputs]})

    s = Settings(_env_file=None, embedding_batch_size=2)
    p = OllamaEmbeddingProvider(make_client(handler), s)
    vecs = p.embed_documents(["a", "b", "c", "d", "e"])
    assert len(vecs) == 5
    assert batches == [2, 2, 1]
    assert p.dimension() == 3  # measured, not configured


def test_embed_query_applies_instruction_documents_do_not():
    seen = []

    def handler(request):
        inputs = json.loads(request.content)["input"]
        seen.extend(inputs)
        return httpx.Response(200, json={"embeddings": [[1.0] for _ in inputs]})

    p = OllamaEmbeddingProvider(make_client(handler), Settings(_env_file=None), query_instruction="Find X")
    p.embed_documents(["doc text"])
    p.embed_query("what is X")
    assert seen[0] == "doc text"
    assert seen[1] == "Instruct: Find X\nQuery: what is X"


def test_provider_sends_fixed_seed_and_temperature():
    from app.core.config import Settings
    from app.services.llm.base import ChatMessage
    from app.services.llm.ollama_provider import OllamaLLMProvider

    class Client:
        def chat(self, **kw):
            self.kw = kw
            return {"message": {"content": "{}"}, "model": "m", "total_duration": 1}

    client = Client()
    OllamaLLMProvider(client, Settings(_env_file=None, llm_seed=7)).complete([ChatMessage("user", "x")])  # type: ignore[arg-type]
    assert client.kw["options"]["seed"] == 7 and client.kw["options"]["temperature"] == 0.1
    OllamaLLMProvider(client, Settings(_env_file=None, llm_seed=None)).complete([ChatMessage("user", "x")])  # type: ignore[arg-type]
    assert "seed" not in client.kw["options"]
