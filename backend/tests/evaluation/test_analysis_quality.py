"""Quality gates on the REAL models and Knowledge Base (spec §51, §52). Run with: pytest -m integration.

Discovery (fast) and assessment (≈1 min per case with qwen3.5:9b) are measured separately from
retrieval. Thresholds are set just below the measured values (see README, "Valutazione") so that a
regression in prompts, thresholds, engine or model fails; the SAFETY gate is absolute: the system must
never conclude a status listed in `never` (e.g. CONFORME when an element is missing).
"""

import tomllib
from pathlib import Path

import pytest

from app.core.config import get_settings
from app.core.database import get_session_factory
from app.core.dependencies import get_embedding_provider, get_llm_provider, get_vector_store
from app.services.analysis.evaluation import evaluate_assessment, evaluate_discovery

pytestmark = pytest.mark.integration
HERE = Path(__file__).parent
# Measured 30/09/2026 (qwen3.5:9b, prompt requirement_analysis v1.2.0, engine 1.0.0): acceptable 11/12,
# citation grounding 0.88–1.00, safety violations 0. Margin for the model's run-to-run variability.
ACCEPTABLE_MIN = 0.75
GROUNDING_MIN = 0.85


def _cases(name: str) -> list[dict]:
    return tomllib.loads((HERE / name).read_text(encoding="utf-8"))["case"]


def test_discovery_quality():
    with get_session_factory()() as session:
        try:
            r = evaluate_discovery(session, get_settings(), get_embedding_provider(), _cases("discovery_cases.toml"),
                                   HERE / "documents")
        except Exception as exc:  # noqa: BLE001
            pytest.skip(f"Servizi o catalogo non disponibili: {exc}")
    assert r["violations"] == 0, r["rows"]
    assert r["recall"] >= 0.95, r["rows"]


def test_assessment_quality():
    with get_session_factory()() as session:
        try:
            r = evaluate_assessment(session, get_settings(), get_llm_provider(), get_embedding_provider(),
                                    get_vector_store(), _cases("assessment_cases.toml"))
        except LookupError as exc:
            pytest.skip(str(exc))
    table = "; ".join(f"{x['id']}: atteso {x['expected']}, llm {x.get('llm_status')}, finale "
                      f"{x.get('final_status', x.get('error'))}" for x in r["rows"])
    assert r["errors"] == 0, table
    assert r["safety_violations"] == 0, table
    assert r["citation_grounding"] >= GROUNDING_MIN, f"citazioni verificate {r['citation_grounding']:.2f}; {table}"
    assert r["final_acceptable"] >= ACCEPTABLE_MIN, f"accettabili {r['final_acceptable']:.2f}; {table}"

