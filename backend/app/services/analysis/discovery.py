"""Candidate requirement discovery (spec §20): which catalog requirements a document addresses.

Deterministic and explainable — no LLM verdict is involved:

1. applicability: active requirements whose entity types include the analysis profile;
2. semantic match: each requirement (category + measure outcome + point text) is embedded
   as a query ("find the company passages that address this requirement") and compared
   with every evidence chunk of the documents (cosine similarity);
3. topic match: the requirement's policy domains are compared with the topics found in
   the documents by the classifier (only topics grounded by a verbatim quote);
4. a requirement is a candidate when its best match reaches ANALYSIS_CANDIDATE_MIN_SCORE,
   or when a topic matches and the best match reaches ANALYSIS_CANDIDATE_DOMAIN_MIN_SCORE.

Every applicable requirement is stored with its score, reasons and best passages, so the
user can see why a requirement was (not) proposed and change the selection.

Requirement vectors go to the shared embedding cache (they are catalog data); company
chunk vectors never do: they live only with the document and are deleted with it.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from typing import Any

import numpy as np
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.models.index import EmbeddingCacheEntry
from app.models.requirements import Requirement
from app.services.analysis.classification import DOMAIN_LETTER_RE
from app.services.embeddings.base import EmbeddingProvider
from app.services.rag.indexer import _pack, _unpack

DISCOVERY_VERSION = "1.0.0"
TOP_MATCHES = 3
SNIPPET_CHARS = 280
DOMAIN_BONUS = 0.03  # ranking only: never turns a weak match into a candidate by itself
REQUIREMENT_INSTRUCTION = (
    "Given a NIS2 cybersecurity requirement, retrieve the passages of a company policy or "
    "procedure that address it"
)


def requirement_query(r: Requirement) -> str:
    parts = [r.category_name or "", r.measure_description or "", r.description]
    return " ".join(p.strip() for p in parts if p and p.strip())


def requirement_letters(r: Requirement) -> set[str]:
    return {m.group(1) for d in r.policy_domains or [] if (m := DOMAIN_LETTER_RE.match(d))}


@dataclass
class ChunkRef:
    chunk_id: str
    document_id: str
    filename: str
    citation: str
    text: str
    vector: list[float]


@dataclass
class Discovered:
    requirement: Requirement
    score: float
    domain_match: bool
    candidate: bool
    reasons: list[str]
    matches: list[dict[str, Any]] = field(default_factory=list)
    expected: list[dict[str, Any]] = field(default_factory=list)  # catalog documents serving the requirement
    primary: bool = False  # the catalog assigns it to an analysed document

    @property
    def sort_key(self) -> tuple[bool, float]:
        return (not self.candidate, -(self.score + (DOMAIN_BONUS if self.domain_match else 0.0)))


class CandidateDiscovery:
    def __init__(self, session: Session, settings: Settings, embedder: EmbeddingProvider) -> None:
        self.session = session
        self.settings = settings
        self.embedder = embedder

    @staticmethod
    def applicable(session: Session, entity_type: str) -> list[Requirement]:
        rows = session.scalars(select(Requirement).where(Requirement.active.is_(True)))
        return [r for r in rows if entity_type in (r.entity_types or [])]

    def run(self, requirements: list[Requirement], chunks: list[ChunkRef], topic_letters: set[str]) -> list[Discovered]:
        if not requirements:
            return []
        s = self.settings
        req_vectors = self.requirement_vectors(requirements)
        if chunks:
            doc_m = _normalised(np.asarray([c.vector for c in chunks], dtype=np.float32))
            req_m = _normalised(np.asarray(req_vectors, dtype=np.float32))
            sims = req_m @ doc_m.T  # (requirements, chunks)
        else:
            sims = np.zeros((len(requirements), 0), dtype=np.float32)

        out: list[Discovered] = []
        for i, req in enumerate(requirements):
            row = sims[i]
            order = np.argsort(-row)[:TOP_MATCHES] if row.size else []
            best = float(row[order[0]]) if row.size else 0.0
            letters = requirement_letters(req)
            shared = sorted(letters & topic_letters)
            domain_match = bool(shared)
            reasons: list[str] = []
            if best >= s.analysis_candidate_min_score:
                candidate = True
                reasons.append(f"corrispondenza semantica {best:.2f} ≥ soglia {s.analysis_candidate_min_score:.2f}")
            elif domain_match and best >= s.analysis_candidate_domain_min_score:
                candidate = True
                reasons.append(f"corrispondenza semantica {best:.2f} ≥ soglia per tema "
                               f"{s.analysis_candidate_domain_min_score:.2f}")
            else:
                candidate = False
                reasons.append(f"corrispondenza semantica {best:.2f} sotto soglia")
            if domain_match:
                reasons.append("tema del documento: " + ", ".join(f"{x})" for x in shared))
            matches = [{
                "chunk_id": chunks[j].chunk_id, "document_id": chunks[j].document_id,
                "filename": chunks[j].filename, "citation": chunks[j].citation,
                "score": round(float(row[j]), 4), "snippet": _snippet(chunks[j].text),
            } for j in order]
            out.append(Discovered(req, round(best, 4), domain_match, candidate, reasons, matches))
        out.sort(key=lambda d: (*d.sort_key, d.requirement.measure_code, d.requirement.point or 0))
        return out

    # ------------------------------------------------------------------ helpers
    def requirement_vectors(self, requirements: list[Requirement]) -> list[list[float]]:
        return cached_embeddings(self.session, self.embedder, [requirement_query(r) for r in requirements],
                                 instruction=REQUIREMENT_INSTRUCTION)


def cached_embeddings(
    session: Session, embedder: EmbeddingProvider, texts: list[str], *, instruction: str | None = None,
) -> list[list[float]]:
    """Embeddings of catalog-side texts (requirements, catalog documents) through the shared cache.

    With `instruction` the texts are embedded as queries, otherwise as documents. Never use it for
    company content: company vectors must not outlive the analysis they belong to."""
    model = embedder.model_name
    prefix = f"query|{instruction}|" if instruction else "doc|"
    keys = [hashlib.sha256(f"{prefix}{t}".encode()).hexdigest() for t in texts]
    cached = {e.text_sha256: _unpack(e.vector) for e in session.scalars(select(EmbeddingCacheEntry).where(
        EmbeddingCacheEntry.model == model, EmbeddingCacheEntry.text_sha256.in_(set(keys))))}
    missing = [(k, t) for k, t in dict(zip(keys, texts, strict=True)).items() if k not in cached]
    if missing:
        batch = [t for _, t in missing]
        vectors = (embedder.embed_queries(batch, instruction=instruction) if instruction
                   else embedder.embed_documents(batch))
        for (k, _), v in zip(missing, vectors, strict=True):
            cached[k] = v
            session.merge(EmbeddingCacheEntry(model=model, text_sha256=k, dimension=len(v), vector=_pack(v)))
        session.flush()
    return [cached[k] for k in keys]


def _normalised(m: np.ndarray) -> np.ndarray:
    norms = np.linalg.norm(m, axis=1, keepdims=True)
    norms[norms == 0] = 1.0
    return m / norms


def _snippet(text: str) -> str:
    text = " ".join(text.split())
    return text if len(text) <= SNIPPET_CHARS else text[:SNIPPET_CHARS].rsplit(" ", 1)[0] + " …"
