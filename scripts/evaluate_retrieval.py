#!/usr/bin/env python3
"""Evaluate RETRIEVAL quality on the golden cases (spec §52), separately from the LLM.

    backend/.venv/bin/python scripts/evaluate_retrieval.py [--cases FILE] [--verbose]

For each case the engine runs three times: semantic only, keyword only, and the
full hybrid pipeline (semantic + keyword + requirement lookup, RRF, dedup).
Metrics (a result is relevant if its requirement_id is in `expected_requirements`):
  hit@1, hit@3, hit@k  share of cases with a relevant result in the first 1 / 3 / k
  MRR                  mean of 1/rank of the first relevant result
  violations           results whose requirement_id is in `must_not`
Requires the indexed Knowledge Base (Ollama + Qdrant running). Nothing is persisted.
"""

from __future__ import annotations

import argparse
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app.core.config import get_settings  # noqa: E402
from app.services.rag.evaluation import evaluate  # noqa: E402

DEFAULT_CASES = ROOT / "backend" / "tests" / "evaluation" / "retrieval_cases.toml"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--cases", type=Path, default=DEFAULT_CASES)
    ap.add_argument("--verbose", action="store_true")
    ap.add_argument("--semantic-k", type=int, help="override RAG_SEMANTIC_TOP_K (candidate pool)")
    ap.add_argument("--keyword-k", type=int, help="override RAG_KEYWORD_TOP_K (candidate pool)")
    args = ap.parse_args()
    cases = tomllib.loads(args.cases.read_text(encoding="utf-8"))["case"]
    k = get_settings().rag_final_top_k
    settings = get_settings()
    sk, kk = args.semantic_k or settings.rag_semantic_top_k, args.keyword_k or settings.rag_keyword_top_k
    print(f"{len(cases)} casi, k={k}, bacino semantico={sk}, bacino keyword={kk}\n")
    summary = evaluate(cases, k, args.verbose, sk, kk)
    print(f"\n{'canale':<10} {'hit@1':>6} {'hit@3':>6} {f'hit@{k}':>6} {'MRR':>6} {'doc@k':>6} {'violaz.':>8}  mancati")
    for mode, m in summary.items():
        print(f"{mode:<10} {m['hit@1']:>6.2f} {m['hit@3']:>6.2f} {m[f'hit@{k}']:>6.2f} {m['MRR']:>6.2f} "
              f"{m[f'doc_hit@{k}']:>6.2f} {int(m['violations']):>8}  {', '.join(m['misses']) or '-'}")  # type: ignore[arg-type]
    return 0


if __name__ == "__main__":
    sys.exit(main())
