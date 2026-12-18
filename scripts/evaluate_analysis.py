#!/usr/bin/env python3
"""Evaluate the ANALYSIS quality on golden cases (spec §51, §52), separately from retrieval.

    backend/.venv/bin/python scripts/evaluate_analysis.py --discovery    # requirement discovery (≈10 s)
    backend/.venv/bin/python scripts/evaluate_analysis.py --assessment   # LLM + engine (≈1 min per case)
    backend/.venv/bin/python scripts/evaluate_analysis.py --all [--only CASE_ID ...] [--quiet]

Requires the indexed Knowledge Base, the imported catalog and Ollama. Nothing is written to the
application database; each run is saved to data/evaluations/<timestamp>-<suite>.json so results can
be compared over time (e.g. after changing a prompt, the model or a threshold).
"""

from __future__ import annotations

import argparse
import json
import sys
import tomllib
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app.core.config import get_settings  # noqa: E402
from app.core.database import get_session_factory  # noqa: E402
from app.core.dependencies import get_embedding_provider, get_llm_provider, get_vector_store  # noqa: E402
from app.services.analysis.evaluation import (  # noqa: E402
    evaluate_assessment,
    evaluate_discovery,
    evaluate_regression,
)

EVAL_DIR = ROOT / "backend" / "tests" / "evaluation"


def _cases(name: str, only: list[str]) -> list[dict]:
    cases = tomllib.loads((EVAL_DIR / name).read_text(encoding="utf-8"))["case"]
    return [c for c in cases if not only or c["id"] in only]


def _save(suite: str, summary: dict) -> Path:
    s = get_settings()
    out_dir = s.data_dir / "evaluations"
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"{datetime.now():%Y%m%d-%H%M%S}-{suite}.json"
    meta = {"suite": suite, "llm_model": s.llm_model, "embedding_model": s.embedding_model,
            "llm_temperature": s.llm_temperature, "llm_seed": s.llm_seed,
            "candidate_min_score": s.analysis_candidate_min_score,
            "candidate_domain_min_score": s.analysis_candidate_domain_min_score}
    path.write_text(json.dumps({"meta": meta, **summary}, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--discovery", action="store_true")
    ap.add_argument("--assessment", action="store_true")
    ap.add_argument("--regression", action="store_true", help="fallacious documents, full pipeline (≈1 min/requisito)")
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--only", nargs="*", default=[], help="run only these case ids")
    ap.add_argument("--quiet", action="store_true")
    args = ap.parse_args()
    if not (args.discovery or args.assessment or args.regression or args.all):
        ap.error("indicare --discovery, --assessment, --regression o --all")
    settings = get_settings()
    embedder = get_embedding_provider()
    verbose = not args.quiet
    with get_session_factory()() as session:
        if args.discovery or args.all:
            cases = _cases("discovery_cases.toml", args.only)
            print(f"Individuazione requisiti: {len(cases)} casi (soglie {settings.analysis_candidate_min_score}"
                  f"/{settings.analysis_candidate_domain_min_score}, {settings.embedding_model})")
            d = evaluate_discovery(session, settings, embedder, cases, EVAL_DIR / "documents", verbose)
            print(f"recall={d['recall']:.2f}  violazioni={d['violations']}  → {_save('discovery', d)}\n")
        if args.assessment or args.all:
            cases = _cases("assessment_cases.toml", args.only)
            print(f"Valutazione esiti: {len(cases)} casi ({settings.llm_model})")
            a = evaluate_assessment(session, settings, get_llm_provider(), embedder, get_vector_store(), cases,
                                    verbose)
            print(f"\naccuratezza LLM={a['llm_accuracy']:.2f}  accuratezza finale={a['final_accuracy']:.2f}  "
                  f"accettabili={a['final_acceptable']:.2f}  violazioni di sicurezza={a['safety_violations']} "
                  f"(LLM da solo: {a['llm_safety_violations']})\ncitazioni verificate={a['citation_grounding']:.2f}  "
                  f"casi con possibili dati inventati={a['invented_data_cases']}  correzioni del motore="
                  f"{a['engine_corrections']}  errori={a['errors']}  durata media={a['avg_duration_s']} s"
                  f"\n→ {_save('assessment', a)}")
        if args.regression or args.all:
            cases = _cases("regression_cases.toml", args.only)
            print(f"\nRegressione documenti fallaci: {len(cases)} casi ({settings.llm_model}, copia del database)")
            r = evaluate_regression(settings, get_llm_provider(), embedder, get_vector_store(), cases,
                                    EVAL_DIR / "fallacious", verbose)
            print(f"\ncontrolli superati {r['passed']}/{r['checks']} ({r['pass_rate']:.2f})  "
                  f"violazioni di sicurezza={r['safety_violations']}\n→ {_save('regression', r)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
