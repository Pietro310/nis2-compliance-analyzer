"""Integration tests against the REAL local services.

Run with:  pytest -m integration
Requires `ollama serve` and the Qdrant container to be running.
"""

import pytest

from app.core.config import get_settings
from app.core.dependencies import (
    get_embedding_provider,
    get_llm_provider,
    get_ollama_client,
    get_vector_store,
)
from app.services.llm.base import ChatMessage

pytestmark = pytest.mark.integration


def test_ollama_reachable_and_models_installed():
    client = get_ollama_client()
    assert client.version()
    s = get_settings()
    assert client.has_model(s.llm_model), f"ollama pull {s.llm_model}"
    assert client.has_model(s.embedding_model), f"ollama pull {s.embedding_model}"


def test_embedding_dimension_is_measured():
    p = get_embedding_provider()
    vecs = p.embed_documents(["Gestione degli account privilegiati", "Piano di continuità operativa"])
    assert len(vecs) == 2
    assert p.dimension() == len(vecs[0]) > 0


def test_llm_structured_output_roundtrip():
    schema = {
        "type": "object",
        "properties": {"answer": {"type": "string", "enum": ["SI", "NO"]}},
        "required": ["answer"],
    }
    res = get_llm_provider().complete(
        [ChatMessage("user", "Rispondi in JSON. Il testo 'Il backup è giornaliero' indica una periodicità?")],
        json_schema=schema,
    )
    import json

    assert json.loads(res.content)["answer"] in {"SI", "NO"}


def test_qdrant_reachable():
    vs = get_vector_store()
    assert vs.health()
    info = vs.collection_info(get_settings().qdrant_collection)
    assert info.name == get_settings().qdrant_collection
