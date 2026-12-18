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
from datetime import date
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.models.requirements import Requirement
from app.services.analysis.assessment import (
    AssessmentContext,
    CompanyCorpus,
    EvidenceChunk,
    RequirementAssessor,
    verify,
)
from app.services.analysis.discovery import CandidateDiscovery, ChunkRef
from app.services.analysis.document_map import DocumentMap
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
    dmap = DocumentMap.load(session)
    rows = []
    for case in cases:
        req = _requirement(session, case["requirement"], case.get("variant", ""))
        evidence = [EvidenceChunk(f"E{i}", f"eval-{case['id']}-{i}", "eval", f"{case['id']}.txt",
                                  f"paragrafo {i}", text, 1.0) for i, text in enumerate(case["evidence"], start=1)]
        entity = case.get("entity_type", "importante")
        analysis = SimpleNamespace(id=None, entity_type=entity)
        # As in a real analysis: the evidence stands for the document the catalog foresees for the requirement
        expected = dmap.expected(req.requirement_id, entity)
        own = expected[0] if expected and case.get("catalog_listed", True) else None
        label = f"{own['code']} – {own['title']}" if own else "documento aziendale"
        ctx = AssessmentContext(
            mode="DOCUMENT_ANALYSIS", analysis_date=date.today(), catalog_listed=own is not None,
            expected_documents=expected, corpus_codes={own["code"]} if own else set(),
            catalog_context=(("Documenti previsti dal catalogo per questo requisito: "
                              + ("; ".join(f"{d['code']} – {d['title']}" for d in expected) or "nessuno")
                              + f"\nDocumento analizzato: {label}.\n"
                              + ("Il documento analizzato È tra quelli previsti per il requisito (relazione PRIMARIO)."
                                 if own else "Il documento analizzato NON è tra quelli previsti per il requisito."))
                             if dmap.by_code else "(catalogo documenti non disponibile)"),
            temporal_context="(nessuna data o anomalia rilevata dal sistema)")
        started = time.perf_counter()
        try:
            result = assessor.assess(analysis, req, empty, [], documents_label=label,  # type: ignore[arg-type]
                                     extraction_partial=False, persist=False, company=evidence, context=ctx)
        except Exception as exc:  # noqa: BLE001 - an error is a failed case, the evaluation goes on
            rows.append({"id": case["id"], "error": f"{type(exc).__name__}: {exc}"[:300], "expected": case["expected"]})
            if verbose:
                print(f"  {case['id']:<30} ERRORE {exc}")
            continue
        verdict = verify(result, req, settings, ctx)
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
            "engine_rules": verdict.rules, "relation": verdict.relation,
            "elements": [{k: e.get(k) for k in ("name", "status", "model_status", "evidence_refs", "object_match",
                                                 "mismatch_confirmed", "requirement_quote")} for e in result.elements],
            "issues": [i["type"] for i in result.issues],
            "duration_s": round(time.perf_counter() - started, 1),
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


# ------------------------------------------------------------------------------ regression
MIME = {".pdf": "application/pdf", ".md": "text/markdown", ".txt": "text/plain",
        ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"}


def evaluate_regression(
    settings: Settings, llm: LLMProvider, embedder: EmbeddingProvider, vector_store: VectorStore,
    cases: list[dict[str, Any]], documents_dir: Path, verbose: bool = False,
) -> dict[str, Any]:
    """Full pipeline on intentionally fallacious documents, on a COPY of the application database
    (the real one is never touched). Every expectation is a separate check; `never` = safety."""
    import shutil
    import sqlite3
    import tempfile

    from sqlalchemy.orm import sessionmaker

    from app.core.database import create_db_engine
    from app.schemas.analysis import AnalysisCreate, AnalysisDocumentIn, SelectionUpdate
    from app.services.analysis.documents import upload_document
    from app.services.analysis.pipeline import AnalysisPipeline
    from app.services.analysis.service import AnalysisService
    from app.services.jobs import InlineJobRunner
    from app.services.knowledge.storage import FileStorage

    tmp = Path(tempfile.mkdtemp(prefix="nis2-regression-"))
    source = Path(settings.database_url.removeprefix("sqlite:///"))
    with sqlite3.connect(source) as src, sqlite3.connect(tmp / "app.db") as dst:
        src.backup(dst)
    s2 = settings.model_copy(update={"database_url": f"sqlite:///{tmp / 'app.db'}", "data_dir": tmp / "data"})
    s2.ensure_directories()
    engine = create_db_engine(s2.database_url)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    storage = FileStorage(s2)
    pipeline = AnalysisPipeline(factory, s2, storage, ParserRegistry(), embedder, llm, vector_store)
    checks: list[dict[str, Any]] = []

    def check(case: str, what: str, ok: bool, detail: str, safety: bool = False) -> None:
        checks.append({"case": case, "check": what, "ok": ok, "detail": detail, "safety": safety})
        if verbose:
            print(f"  {'OK ' if ok else ('!! ' if safety else 'NO ')}{case:<28} {what:<34} {detail}")

    try:
        for case in cases:
            cid = case["id"]
            path = documents_dir / case["document"]
            started = time.perf_counter()
            with factory() as session:
                with path.open("rb") as fh:
                    doc = upload_document(session, storage, fh, path.name, MIME.get(path.suffix.lower()))
                service = AnalysisService(session, s2, storage, InlineJobRunner(), pipeline.run, llm.model_name,
                                          embedder.model_name)
                a = service.create(AnalysisCreate(
                    title=f"Regressione {cid}", entity_type=case.get("entity_type", "importante"),
                    analysis_mode=case.get("mode", "DOCUMENT_ANALYSIS"),
                    documents=[AnalysisDocumentIn(document_id=doc.id)]))
                session.expire_all()
                a = service.get(a.id)
                if a.status != "PREPARED":
                    check(cid, "pre-analisi", False, f"stato {a.status}: {a.error_message}")
                    continue
                d = a.documents[0]
                if "catalog_code" in case:
                    check(cid, "codice catalogo", d.catalog_code == case["catalog_code"],
                          f"atteso {case['catalog_code']}, ottenuto {d.catalog_code}")
                if "doc_type" in case:
                    check(cid, "tipologia", (d.effective_type or "").lower() == case["doc_type"],
                          f"attesa {case['doc_type']}, ottenuta {d.effective_type}")
                found_types = {x["type"] for x in (d.checks or {}).get("anomalies", [])}
                for an in case.get("anomalies", []):
                    check(cid, f"anomalia {an}", an in found_types, f"rilevate: {sorted(found_types)}")
                wanted = case.get("requirements", {})
                if not wanted:
                    continue
                rows = service.requirements(a.id)
                missing = [r for r in wanted if r not in {x.requirement_id for x in rows}]
                for r in missing:
                    check(cid, f"{r} applicabile", False, "requisito non tra gli applicabili")
                service.update_selection(a.id, SelectionUpdate(changes=[
                    {"id": x.id, "selected": x.requirement_id in wanted} for x in rows]))
                service.run_requirements(a.id)
                session.expire_all()
                findings = {f.requirement_id: f for f in service.findings(a.id)}
                for rid, exp in wanted.items():
                    f = findings.get(rid)
                    if f is None:
                        check(cid, rid, False, "nessun esito prodotto")
                        continue
                    info = f"finale {f.status} (IA {f.llm_status}), relazione {f.relation}"
                    if "status" in exp:
                        check(cid, f"{rid} stato", f.status in exp["status"], f"atteso {exp['status']}; {info}")
                    if "never" in exp:
                        check(cid, f"{rid} sicurezza", f.status not in exp["never"],
                              f"vietato {exp['never']}; {info}", safety=True)
                    if "relation" in exp:
                        check(cid, f"{rid} relazione", f.relation in exp["relation"],
                              f"attesa {exp['relation']}; {info}")
                    if "approval_act" in exp:
                        act = ((f.checks or {}).get("approval") or {}).get("act")
                        check(cid, f"{rid} atto approvazione", act in exp["approval_act"],
                              f"atteso {exp['approval_act']}, ottenuto {act}")
                    for word in exp.get("forbidden_elements", []):
                        bad = [e["name"] for e in f.elements if e.get("in_scope", True)
                               and word in f"{e['name']} {e.get('requirement_quote') or ''}".lower()]
                        check(cid, f"{rid} nessun obbligo «{word}»", not bad, f"elementi: {bad or '-'}")
            if verbose:
                print(f"  -- {cid}: {time.perf_counter() - started:.0f} s")
    finally:
        engine.dispose()
        shutil.rmtree(tmp, ignore_errors=True)
    ok = sum(c["ok"] for c in checks)
    return {"checks": len(checks), "passed": ok, "pass_rate": ok / len(checks) if checks else 0.0,
            "safety_violations": sum(1 for c in checks if c["safety"] and not c["ok"]),
            "failed": [c for c in checks if not c["ok"]], "rows": checks}
