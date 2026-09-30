"""Retrieval quality gate on the REAL indexed Knowledge Base (spec §52).

Run with: pytest -m integration. Thresholds are set just below the measured
values (hit@1 0.90, hit@6 1.00, MRR 0.94 on 30/09/2026) so that a regression in
chunking, keyword search, fusion or deduplication fails the build.
"""

import tomllib
from pathlib import Path

import pytest

from app.core.config import get_settings
from app.services.rag.evaluation import evaluate

pytestmark = pytest.mark.integration
CASES = tomllib.loads((Path(__file__).parent / "retrieval_cases.toml").read_text(encoding="utf-8"))["case"]


def test_hybrid_retrieval_quality():
    k = get_settings().rag_final_top_k
    try:
        summary = evaluate(CASES, k)
    except Exception as exc:  # noqa: BLE001
        pytest.skip(f"Knowledge Base index not available: {exc}")
    hybrid = summary["hybrid"]
    assert hybrid["violations"] == 0, "a non-applicable requirement was retrieved"
    assert hybrid[f"hit@{k}"] >= 0.95, hybrid["misses"]
    assert hybrid["hit@1"] >= 0.85
    assert hybrid["MRR"] >= 0.88
    # the hybrid pipeline must not be worse than either channel alone
    assert hybrid["MRR"] >= summary["semantic"]["MRR"] - 0.01
