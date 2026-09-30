"""Hybrid Retrieval Engine (spec §15, §16, §53).

    query
      -> normalisation
      -> identifier detection (GV.OC-04, IS-1, art. 21)
      -> metadata filters (ONE definition, applied to every channel)
      -> channel A: semantic search (Qdrant, query embedding)
      -> channel B: keyword search (SQLite FTS5 / BM25)
      -> channel C: exact requirement lookup (chunks whose requirement_id is named in the query)
      -> Reciprocal Rank Fusion + authority weighting
      -> deduplication (same requirement across sources, near-duplicate text)
      -> context building (numbered sources, token budget)

Every step is recorded in a debug trace (spec §53): what each channel returned
with scores, which filters were applied, what was removed and why, and the
exact context that would be passed to the LLM.

Ranking formula (documented, tunable):
    rrf(chunk)   = Σ_channels 1 / (RRF_K + rank_in_channel)          RRF_K = 60
    final(chunk) = rrf(chunk) × AUTHORITY_WEIGHT[authority_rank]
Authority weights prefer binding texts without letting authority override
relevance: authoritative 1.10 · official 1.00 · internal (validated) 0.90 · reference 0.85.
"""

from __future__ import annotations

import logging
import math
import re
import time
from datetime import date
from typing import Any

from pydantic import BaseModel, Field
from qdrant_client import models as qm
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.errors import AppError, InvalidStateError
from app.models.enums import AuthorityLevel, EntityType, SourceType
from app.models.index import KnowledgeChunk
from app.models.retrieval import RetrievalTrace
from app.services.embeddings.base import EmbeddingProvider
from app.services.rag.chunker import CODE_RE
from app.services.rag.keyword_index import KeywordIndex, build_fts_query
from app.services.rag.vector_store import QdrantVectorStore, VectorStore

logger = logging.getLogger(__name__)

RRF_K = 60
AUTHORITY_WEIGHT = {4: 1.10, 3: 1.00, 2: 0.90, 1: 0.85}
NEAR_DUPLICATE_JACCARD = 0.85
REQUIREMENT_CODE_RE = re.compile(r"^[A-Z]{2}\.[A-Z]{2,3}-\d{2}$|^IS-\d{1,2}$")


# ----------------------------------------------------------------------- models
class RetrievalFilters(BaseModel):
    """Metadata filters (spec §16). Empty lists = no constraint."""

    entity_type: EntityType | None = None  # applicability: essenziale / importante
    sectors: list[str] = Field(default_factory=list)
    document_ids: list[str] = Field(default_factory=list)
    source_types: list[SourceType] = Field(default_factory=list)
    document_types: list[str] = Field(default_factory=list)
    authority_levels: list[AuthorityLevel] = Field(default_factory=list)
    requirement_ids: list[str] = Field(default_factory=list)
    requirement_families: list[str] = Field(default_factory=list)
    version_ids: list[str] = Field(default_factory=list)
    in_force_on: date | None = None  # default: today
    # Diagnostics only: normally excluded sources.
    include_inactive: bool = False
    include_unvalidated: bool = False


class RetrievalRequest(BaseModel):
    query: str = Field(min_length=1, max_length=2000)
    filters: RetrievalFilters = Field(default_factory=RetrievalFilters)
    top_k: int | None = Field(default=None, ge=1, le=50)
    semantic_k: int | None = Field(default=None, ge=1, le=100)
    keyword_k: int | None = Field(default=None, ge=1, le=100)
    channels: list[str] = Field(default_factory=lambda: ["semantic", "keyword", "requirement"])
    dedup: bool = True


class ChannelHit(BaseModel):
    rank: int
    chunk_id: str
    score: float
    document_id: str
    requirement_id: str | None
    citation: str
    snippet: str


class RetrievedChunk(BaseModel):
    source_ref: str  # "S1", "S2" … as referenced in the LLM context
    chunk_id: str
    document_id: str
    document_title: str
    document_version: str
    version_id: str
    authority_level: str
    source_type: str
    entity_types: list[str]
    citation: str
    section_path: list[str]
    requirement_id: str | None
    requirement_family: str | None
    identifiers: list[str]
    text: str
    matched_by: list[str]
    ranks: dict[str, int]
    rrf_score: float
    authority_weight: float
    final_score: float


class RemovedChunk(BaseModel):
    chunk_id: str
    document_id: str
    requirement_id: str | None
    reason: str
    kept_chunk_id: str


class RetrievalResult(BaseModel):
    query: str
    normalized_query: str
    detected_identifiers: list[str]
    filters: RetrievalFilters
    results: list[RetrievedChunk]
    context: str
    context_token_estimate: int
    trace_id: int | None = None
    debug: dict[str, Any] | None = None


# ----------------------------------------------------------------------- filters
def _today(f: RetrievalFilters) -> date:
    return f.in_force_on or date.today()


def payload_matches(payload: dict[str, Any], f: RetrievalFilters) -> bool:
    """Python evaluation of the filters (keyword channel, in-force dates on every channel)."""
    if not f.include_inactive and payload.get("active") is not True:
        return False
    if not f.include_unvalidated and payload.get("usable_as_reference") is not True:
        return False
    if f.entity_type and f.entity_type.value not in (payload.get("entity_types") or []):
        return False
    sectors = payload.get("sectors") or []
    if f.sectors and sectors and not set(sectors) & set(f.sectors):  # no sectors = applies to all
        return False
    checks = [
        (f.document_ids, payload.get("document_id")),
        ([s.value for s in f.source_types], payload.get("source_type")),
        (f.document_types, payload.get("document_type")),
        ([a.value for a in f.authority_levels], payload.get("authority_level")),
        (f.requirement_ids, payload.get("requirement_id")),
        (f.requirement_families, payload.get("requirement_family")),
        (f.version_ids, payload.get("version_id")),
    ]
    if any(allowed and value not in allowed for allowed, value in checks):
        return False
    today = _today(f).isoformat()
    eff, exp = payload.get("effective_date"), payload.get("expiration_date")
    return not ((eff and eff > today) or (exp and exp <= today))


def qdrant_filter(f: RetrievalFilters) -> qm.Filter:
    """Same constraints as payload_matches, pushed down to Qdrant (dates are post-filtered)."""
    must: list[Any] = []
    if not f.include_inactive:
        must.append(qm.FieldCondition(key="active", match=qm.MatchValue(value=True)))
    if not f.include_unvalidated:
        must.append(qm.FieldCondition(key="usable_as_reference", match=qm.MatchValue(value=True)))
    if f.entity_type:
        must.append(qm.FieldCondition(key="entity_types", match=qm.MatchAny(any=[f.entity_type.value])))
    for key, values in (
        ("document_id", f.document_ids),
        ("source_type", [s.value for s in f.source_types]),
        ("document_type", f.document_types),
        ("authority_level", [a.value for a in f.authority_levels]),
        ("requirement_id", f.requirement_ids),
        ("requirement_family", f.requirement_families),
        ("version_id", f.version_ids),
    ):
        if values:
            must.append(qm.FieldCondition(key=key, match=qm.MatchAny(any=list(values))))
    if f.sectors:
        must.append(qm.Filter(should=[
            qm.IsEmptyCondition(is_empty=qm.PayloadField(key="sectors")),
            qm.FieldCondition(key="sectors", match=qm.MatchAny(any=f.sectors)),
        ]))
    return qm.Filter(must=must)


def normalize_query(q: str) -> str:
    return " ".join(q.replace(" ", " ").split())


def _words(text: str) -> set[str]:
    return set(re.findall(r"\w{3,}", text.lower()))


def _tokens(text: str, chars_per_token: float) -> int:
    return max(1, math.ceil(len(text) / chars_per_token))


# ----------------------------------------------------------------------- engine
class RetrievalEngine:
    def __init__(
        self,
        session: Session,
        settings: Settings,
        embedder: EmbeddingProvider,
        vector_store: VectorStore,
    ) -> None:
        self.session = session
        self.settings = settings
        self.embedder = embedder
        self.store = vector_store
        self.alias = settings.qdrant_collection

    def search(
        self, request: RetrievalRequest, *, purpose: str = "debug", analysis_id: str | None = None,
        persist: bool = True,
    ) -> RetrievalResult:
        started = time.perf_counter()
        timings: dict[str, float] = {}
        f = request.filters
        s = self.settings
        top_k = request.top_k or s.rag_final_top_k
        semantic_k = request.semantic_k or s.rag_semantic_top_k
        keyword_k = request.keyword_k or s.rag_keyword_top_k

        query = normalize_query(request.query)
        fts_query, identifiers, terms = build_fts_query(query)
        requirement_codes = [i for i in identifiers if REQUIREMENT_CODE_RE.match(i)]

        index_info = self.store.collection_info(self.alias)
        if not index_info.exists or index_info.points_count == 0:
            raise InvalidStateError("Knowledge Base non indicizzata: impossibile eseguire il retrieval.",
                                    details={"code": "KB_NOT_READY"})

        payloads: dict[str, dict[str, Any]] = {}
        channels: dict[str, list[ChannelHit]] = {}

        # A. semantic --------------------------------------------------------------
        if "semantic" in request.channels:
            t = time.perf_counter()
            vector = self.embedder.embed_query(query)
            timings["embed_query_ms"] = (time.perf_counter() - t) * 1000
            t = time.perf_counter()
            points = self._qdrant().query_points(
                self.alias, query=vector, query_filter=qdrant_filter(f), limit=semantic_k + 10, with_payload=True,
            ).points
            hits = [(str(p.id), float(p.score), p.payload or {}) for p in points if payload_matches(p.payload or {}, f)]
            channels["semantic"] = self._hits(hits[:semantic_k], payloads)
            timings["semantic_ms"] = (time.perf_counter() - t) * 1000

        # B. keyword ----------------------------------------------------------------
        if "keyword" in request.channels and fts_query and KeywordIndex.available(self.session):
            t = time.perf_counter()
            raw = KeywordIndex.search(self.session, fts_query, keyword_k * 4)
            rows = self._chunk_payloads([cid for cid, _ in raw])
            kw_hits = [(cid, -bm25, rows[cid]) for cid, bm25 in raw if cid in rows and payload_matches(rows[cid], f)]
            channels["keyword"] = self._hits(kw_hits[:keyword_k], payloads)
            timings["keyword_ms"] = (time.perf_counter() - t) * 1000

        # C. exact requirement lookup ---------------------------------------------------
        if "requirement" in request.channels and requirement_codes:
            t = time.perf_counter()
            req_filter = f.model_copy(update={"requirement_ids": requirement_codes})
            found, _ = self._qdrant().scroll(self.alias, scroll_filter=qdrant_filter(req_filter), limit=50,
                                             with_payload=True)
            req_hits = [(str(p.id), 1.0, p.payload or {}) for p in found
                        if payload_matches(p.payload or {}, req_filter)]
            req_hits.sort(key=lambda h: (-int(h[2].get("authority_rank") or 0), h[2].get("chunk_index") or 0))
            channels["requirement"] = self._hits(req_hits, payloads)
            timings["requirement_ms"] = (time.perf_counter() - t) * 1000

        # Fusion ----------------------------------------------------------------------
        fused: dict[str, dict[str, Any]] = {}
        for name, hits in channels.items():
            for h in hits:
                entry = fused.setdefault(h.chunk_id, {"ranks": {}, "rrf": 0.0})
                entry["ranks"][name] = h.rank
                entry["rrf"] += 1.0 / (RRF_K + h.rank)
        ranked: list[RetrievedChunk] = []
        for cid, e in fused.items():
            p = payloads[cid]
            weight = AUTHORITY_WEIGHT.get(int(p.get("authority_rank") or 1), 0.85)
            ranked.append(self._to_chunk(cid, p, e["ranks"], e["rrf"], weight))
        ranked.sort(key=lambda c: (-c.final_score, c.document_id, c.chunk_id))
        fused_list = [c.model_copy() for c in ranked]

        # Deduplication ---------------------------------------------------------------------
        removed: list[RemovedChunk] = []
        if request.dedup:
            ranked, removed = self._dedup(ranked)

        # Context building ------------------------------------------------------------------
        final, context, ctx_tokens, budget_dropped = self._context(ranked, top_k)
        duration = (time.perf_counter() - started) * 1000

        debug = {
            "fts_query": fts_query,
            "keyword_terms": terms,
            "requirement_codes": requirement_codes,
            "qdrant_filter": qdrant_filter(f).model_dump(mode="json", exclude_none=True),
            "channels": {k: [h.model_dump() for h in v] for k, v in channels.items()},
            "fused": [c.model_dump(exclude={"text"}) for c in fused_list],
            "removed": [r.model_dump() for r in removed],
            "dropped_by_budget": budget_dropped,
            "parameters": {"top_k": top_k, "semantic_k": semantic_k, "keyword_k": keyword_k, "rrf_k": RRF_K,
                           "authority_weight": AUTHORITY_WEIGHT,
                           "context_max_tokens": s.rag_context_max_tokens},
            "index": {"alias": self.alias, "collection": index_info.physical_name,
                      "points": index_info.points_count, "embedding_model": self.embedder.model_name},
            "timings_ms": {k: round(v, 1) for k, v in timings.items()} | {"total_ms": round(duration, 1)},
        }
        result = RetrievalResult(
            query=request.query, normalized_query=query, detected_identifiers=identifiers, filters=f,
            results=final, context=context, context_token_estimate=ctx_tokens, debug=debug,
        )
        if persist:
            trace = RetrievalTrace(
                purpose=purpose, analysis_id=analysis_id, query=request.query,
                filters=f.model_dump(mode="json"), embedding_model=self.embedder.model_name,
                index_collection=index_info.physical_name, result_chunk_ids=[c.chunk_id for c in final],
                trace=debug | {"results": [c.model_dump(exclude={"text"}) for c in final], "context": context},
                duration_ms=round(duration, 1),
            )
            self.session.add(trace)
            self.session.commit()
            result.trace_id = trace.id
        return result

    # ------------------------------------------------------------------ helpers
    def _qdrant(self):  # type: ignore[no-untyped-def]
        if not isinstance(self.store, QdrantVectorStore):
            raise AppError("Il retrieval richiede un vector store Qdrant.")
        return self.store.client

    def _chunk_payloads(self, chunk_ids: list[str]) -> dict[str, dict[str, Any]]:
        if not chunk_ids:
            return {}
        rows = self.session.scalars(select(KnowledgeChunk).where(KnowledgeChunk.id.in_(chunk_ids)))
        return {r.id: r.payload for r in rows}

    @staticmethod
    def _hits(hits: list[tuple[str, float, dict[str, Any]]], payloads: dict[str, dict[str, Any]]) -> list[ChannelHit]:
        out = []
        for rank, (cid, score, p) in enumerate(hits, start=1):
            payloads.setdefault(cid, p)
            out.append(ChannelHit(rank=rank, chunk_id=cid, score=round(score, 4), document_id=p.get("document_id", ""),
                                  requirement_id=p.get("requirement_id"), citation=p.get("citation", ""),
                                  snippet=(p.get("text") or "")[:160]))
        return out

    @staticmethod
    def _to_chunk(cid: str, p: dict[str, Any], ranks: dict[str, int], rrf: float, weight: float) -> RetrievedChunk:
        return RetrievedChunk(
            source_ref="", chunk_id=cid, document_id=p.get("document_id", ""),
            document_title=p.get("document_title", ""), document_version=p.get("document_version", ""),
            version_id=p.get("version_id", ""), authority_level=p.get("authority_level", ""),
            source_type=p.get("source_type", ""), entity_types=p.get("entity_types") or [],
            citation=p.get("citation", ""), section_path=p.get("section_path") or [],
            requirement_id=p.get("requirement_id"), requirement_family=p.get("requirement_family"),
            identifiers=p.get("identifiers") or [], text=p.get("text", ""), matched_by=sorted(ranks),
            ranks=ranks, rrf_score=round(rrf, 6), authority_weight=weight, final_score=round(rrf * weight, 6),
        )

    @staticmethod
    def _dedup(ranked: list[RetrievedChunk]) -> tuple[list[RetrievedChunk], list[RemovedChunk]]:
        """1) Same requirement + same applicability in several sources (e.g. PDF annex and its XLSX):
        keep the most authoritative source (then the best score).
        2) Near-duplicate text (word Jaccard >= 0.85): keep the better ranked chunk."""
        rank_of = {"authoritative": 4, "official": 3, "internal": 2, "reference": 1}
        best: dict[tuple[str, tuple[str, ...]], RetrievedChunk] = {}
        for c in ranked:
            if c.requirement_id and CODE_RE.match(c.requirement_id):
                key = (c.requirement_id, tuple(sorted(c.entity_types)))
                cur = best.get(key)
                if cur is None or (rank_of.get(c.authority_level, 0), c.final_score) > (
                        rank_of.get(cur.authority_level, 0), cur.final_score):
                    best[key] = c
        removed: list[RemovedChunk] = []
        kept: list[RetrievedChunk] = []
        for c in ranked:
            if c.requirement_id and CODE_RE.match(c.requirement_id):
                winner = best[(c.requirement_id, tuple(sorted(c.entity_types)))]
                if winner.document_id != c.document_id:
                    removed.append(RemovedChunk(
                        chunk_id=c.chunk_id, document_id=c.document_id, requirement_id=c.requirement_id,
                        reason=f"stesso requisito già coperto dalla fonte più autorevole {winner.document_id}",
                        kept_chunk_id=winner.chunk_id))
                    continue
            words = _words(c.text)
            dup = next((k for k in kept if words and len(words & _words(k.text)) / len(words | _words(k.text))
                        >= NEAR_DUPLICATE_JACCARD), None)
            if dup is not None:
                removed.append(RemovedChunk(chunk_id=c.chunk_id, document_id=c.document_id,
                                            requirement_id=c.requirement_id,
                                            reason="testo quasi identico a un risultato migliore",
                                            kept_chunk_id=dup.chunk_id))
                continue
            kept.append(c)
        return kept, removed

    def _context(self, ranked: list[RetrievedChunk], top_k: int) -> tuple[list[RetrievedChunk], str, int, list[str]]:
        """Numbered sources within the token budget. Each source states document, version, authority and
        citation, so the model can cite [S1]… and the application can map citations back to chunks."""
        budget = self.settings.rag_context_max_tokens
        cpt = self.settings.chars_per_token
        final: list[RetrievedChunk] = []
        blocks: list[str] = []
        used = 0
        dropped: list[str] = []
        for c in ranked:
            if len(final) >= top_k:
                break
            ref = f"S{len(final) + 1}"
            block = (f"[{ref}] {c.document_title} (v{c.document_version}; autorevolezza: {c.authority_level}; "
                     f"id: {c.document_id})\nRiferimento: {c.citation}\n{c.text}")
            cost = _tokens(block, cpt)
            if final and used + cost > budget:
                dropped.append(c.chunk_id)
                continue
            final.append(c.model_copy(update={"source_ref": ref}))
            blocks.append(block)
            used += cost
        return final, "\n\n---\n\n".join(blocks), used, dropped
