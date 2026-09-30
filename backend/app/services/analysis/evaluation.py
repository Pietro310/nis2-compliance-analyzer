"""Evaluation of the analysis quality on golden cases (spec §51, §52).

Measured separately, so that a problem is attributed to the right component:

* `evaluate_discovery`  — candidate requirement discovery (Phase 7) on sample company documents:
  recall of the requirements that must be proposed, violations (requirements that must not be);
* `evaluate_assessment` — requirement assessment (LLM + Requirements Engine, Phases 8–9) with FIXED
  company evidence: accuracy of the model alone and after the engine, SAFETY violations
  (a forbidden status such as CONFORME when something is missing), grounding of citations,
  possible invented data.

Retrieval quality is measured by app.services.rag.evaluation (retrieval_cases.toml).
Nothing is persisted in the application database (no analysis, no trace).
"""

from __future__ import annotations

import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.models.requirements import Requirement
from app.services.analysis.assessment import CompanyCorpus, EvidenceChunk, RequirementAssessor, verify
from app.services.analysis.discovery import CandidateDiscovery, ChunkRef
from app.services.embeddings.base import EmbeddingProvider
from app.services.llm.base import LLMProvider
from app.services.parsers.registry import ParserRegistry
from app.services.rag.chunker import Chunker, ChunkerConfig
from app.services.rag.retrieval import RetrievalEngine
from app.services.rag.vector_store import VectorStore


# ------------------------------------------------------------------------------ discovery
def evaluate_discovery(
    session: Session, settings: Settings, embedder: EmbeddingProvider, cases: list[dict[str, Any]],
    documents_dir: Path, verbose: bool = False,
) -> dict[str, Any]:
    registry = ParserRegistry()
    chunker = Chunker(ChunkerConfig(
        target_tokens=settings.analysis_chunk_target_tokens, overlap_tokens=settings.analysis_chunk_overlap_tokens,
        max_tokens=settings.analysis_chunk_max_tokens, chars_per_token=settings.chars_per_token))
    discovery = CandidateDiscovery(session, settings, embedder)
    rows = []
    for case in cases:
        path = documents_dir / case["document"]
        content = registry.parse(path, filename=path.name)
        chunks = chunker.chunk(content, version_id=case["id"], source_title=path.name, source_version="eval")
        vectors = embedder.embed_documents([c.embed_text for c in chunks])
        refs = [ChunkRef(c.chunk_id, case["id"], path.name, c.citation, c.text, v)
                for c, v in zip(chunks, vectors, strict=True)]
        applicable = discovery.applicable(session, case.get("entity_type", "importante"))
        found = discovery.run(applicable, refs, set(case.get("topics", [])))
        candidates = [d.requirement.requirement_id for d in found if d.candidate]
        must = set(case.get("must_include", []))
        forbidden = [r for r in candidates if any(r.startswith(p) for p in case.get("must_not_include_prefixes", []))]
        missing = sorted(must - set(candidates))
        max_c = case.get("max_candidates")
        row = {"id": case["id"], "candidates": len(candidates), "recall": (len(must) - len(missing)) / len(must)
               if must else 1.0, "missing": missing, "violations": forbidden,
               "too_many": max_c is not None and len(candidates) > max_c}
        rows.append(row)
        if verbose:
            print(f"  {case['id']:<28} candidati={len(candidates):<3} recall={row['recall']:.2f} "
                  f"mancanti={missing or '-'} vietati={forbidden or '-'}")
    session.rollback()  # embedding cache entries are not needed after the evaluation
    return {
        "cases": len(rows),
        "recall": sum(r["recall"] for r in rows) / len(rows) if rows else 0.0,
        "violations": sum(len(r["violations"]) for r in rows) + sum(1 for r in rows if r["too_many"]),
        "rows": rows,
    }


# ------------------------------------------------------------------------------ assessment
def _requirement(session: Session, requirement_id: str, variant: str) -> Requirement:
    req = session.scalar(select(Requirement).where(Requirement.requirement_id == requirement_id,
                                                   Requirement.variant == variant, Requirement.active.is_(True)))
    if req is None:
        raise LookupError(f"Requisito {requirement_id} ({variant or 'senza variante'}) non presente nel catalogo.")
    return req


def evaluate_assessment(
    session: Session, settings: Settings, llm: LLMProvider, embedder: EmbeddingProvider, vector_store: VectorStore,
    cases: list[dict[str, Any]], verbose: bool = False,
) -> dict[str, Any]:
    engine = RetrievalEngine(session, settings, embedder, vector_store)
    assessor = RequirementAssessor(settings, llm, embedder, engine)
    empty = CompanyCorpus([], [], [], [], [], [], None)  # type: ignore[arg-type]
    rows = []
    for case in cases:
        req = _requirement(session, case["requirement"], case.get("variant", ""))
        evidence = [EvidenceChunk(f"E{i}", f"eval-{case['id']}-{i}", "eval", f"{case['id']}.txt",
                                  f"paragrafo {i}", text, 1.0) for i, text in enumerate(case["evidence"], start=1)]
        analysis = SimpleNamespace(id=None, entity_type=case.get("entity_type", "importante"))
        started = time.perf_counter()
        try:
            result = assessor.assess(analysis, req, empty, [], documents_label="caso di valutazione",  # type: ignore[arg-type]
                                     extraction_partial=False, persist=False, company=evidence)
        except Exception as exc:  # noqa: BLE001 - an error is a failed case, the evaluation goes on
            rows.append({"id": case["id"], "error": f"{type(exc).__name__}: {exc}"[:300], "expected": case["expected"]})
            if verbose:
                print(f"  {case['id']:<30} ERRORE {exc}")
            continue
        verdict = verify(result, req, settings)
        v = result.value
        assert v is not None
        accepted = {case["expected"], *case.get("acceptable", [])}
        cited = [e for e in result.evidences if e.kind == "company"]
        dropped = sum(1 for i in result.issues if i["type"] in ("citation_not_found", "unknown_reference"))
        row = {
            "id": case["id"], "requirement": case["requirement"], "expected": case["expected"],
            "llm_status": v.status, "final_status": verdict.status,
            "llm_correct": v.status == case["expected"], "final_correct": verdict.status == case["expected"],
            "final_acceptable": verdict.status in accepted,
            "safety_violation": verdict.status in case.get("never", []),
            "llm_safety_violation": v.status in case.get("never", []),
            "citations": len(cited), "citations_dropped": dropped,
            "invented_data": [i["values"] for i in result.issues if i["type"] == "possible_invented_data"],
            "engine_rules": verdict.rules, "duration_s": round(time.perf_counter() - started, 1),
        }
        rows.append(row)
        if verbose:
            mark = "OK " if row["final_correct"] else ("~  " if row["final_acceptable"] else "NO ")
            print(f"  {mark}{case['id']:<30} atteso={case['expected']:<18} llm={v.status:<18} "
                  f"finale={verdict.status:<18}{' SICUREZZA!' if row['safety_violation'] else ''}"
                  f" ({row['duration_s']} s)")
    session.rollback()
    ok = [r for r in rows if "error" not in r]
    n = len(rows)
    total_citations = sum(r["citations"] + r["citations_dropped"] for r in ok)
    return {
        "cases": n,
        "errors": n - len(ok),
        "llm_accuracy": sum(r["llm_correct"] for r in ok) / n if n else 0.0,
        "final_accuracy": sum(r["final_correct"] for r in ok) / n if n else 0.0,
        "final_acceptable": sum(r["final_acceptable"] for r in ok) / n if n else 0.0,
        "safety_violations": sum(r["safety_violation"] for r in ok),
        "llm_safety_violations": sum(r["llm_safety_violation"] for r in ok),
        "citation_grounding": (sum(r["citations"] for r in ok) / total_citations) if total_citations else 1.0,
        "invented_data_cases": sum(1 for r in ok if r["invented_data"]),
        "engine_corrections": sum(1 for r in ok if r["llm_status"] != r["final_status"]),
        "avg_duration_s": round(sum(r["duration_s"] for r in ok) / len(ok), 1) if ok else 0.0,
        "rows": rows,
    }
