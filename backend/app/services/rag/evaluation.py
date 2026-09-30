"""Retrieval evaluation on golden cases (spec §52): measured separately from the LLM.

A result is relevant when its requirement_id is in the case's `expected_requirements` (and, when
the case lists `expected_documents`, it comes from one of them).
Metrics: hit@1, hit@3, hit@k (share of cases with a relevant result in the first n),
MRR (mean reciprocal rank of the first relevant result), violations (results whose
requirement_id is in `must_not` or whose document is in `must_not_documents`), and
doc_hit@k (share of the cases with `expected_documents` whose relevant result comes from an
expected source).
"""

from __future__ import annotations

from app.core.config import get_settings
from app.core.database import get_session_factory
from app.core.dependencies import get_embedding_provider, get_vector_store
from app.services.rag.retrieval import RetrievalEngine, RetrievalFilters, RetrievalRequest

MODES = {"semantic": ["semantic"], "keyword": ["keyword"], "hybrid": ["semantic", "keyword", "requirement"]}


def evaluate(
    cases: list[dict], k: int, verbose: bool = False, semantic_k: int | None = None, keyword_k: int | None = None
) -> dict[str, dict[str, float]]:
    settings = get_settings()
    summary: dict[str, dict[str, float]] = {}
    with get_session_factory()() as session:
        engine = RetrievalEngine(session, settings, get_embedding_provider(), get_vector_store())
        per_case: dict[str, list[tuple[str, int | None, int]]] = {m: [] for m in MODES}
        doc_cases: dict[str, list[bool]] = {m: [] for m in MODES}
        for case in cases:
            filters = RetrievalFilters(entity_type=case.get("entity_type"))
            expected, must_not = set(case["expected_requirements"]), set(case.get("must_not", []))
            docs, bad_docs = set(case.get("expected_documents", [])), set(case.get("must_not_documents", []))
            for mode, channels in MODES.items():
                res = engine.search(RetrievalRequest(query=case["query"], filters=filters, top_k=k,
                                                     semantic_k=semantic_k, keyword_k=keyword_k,
                                                     channels=channels, dedup=mode == "hybrid"), persist=False)
                reqs = [r.requirement_id for r in res.results]
                first = next((i for i, r in enumerate(reqs, start=1) if r in expected), None)
                violations = sum(1 for r in reqs if r in must_not) + sum(
                    1 for r in res.results if r.document_id in bad_docs)
                if docs:
                    doc_cases[mode].append(any(r.requirement_id in expected and r.document_id in docs
                                               for r in res.results))
                per_case[mode].append((case["id"], first, violations))
                if verbose and mode == "hybrid":
                    shown = ", ".join(f"{r.requirement_id or '-'}({r.document_id.split('-')[-1]})" for r in res.results)
                    print(f"  {case['id']:<32} first={first}  [{shown}]")
        n = len(cases)
        for mode, rows in per_case.items():
            summary[mode] = {
                "hit@1": sum(1 for _, f, _ in rows if f == 1) / n,
                "hit@3": sum(1 for _, f, _ in rows if f and f <= 3) / n,
                f"hit@{k}": sum(1 for _, f, _ in rows if f) / n,
                "MRR": sum(1 / f for _, f, _ in rows if f) / n,
                "violations": sum(v for _, _, v in rows),
                "misses": [cid for cid, f, _ in rows if not f],  # type: ignore[dict-item]
                f"doc_hit@{k}": (sum(doc_cases[mode]) / len(doc_cases[mode])) if doc_cases[mode] else 1.0,
            }
    return summary
