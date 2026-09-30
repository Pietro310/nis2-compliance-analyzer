"""Lexical (keyword) search over Knowledge Base chunks with SQLite FTS5 + BM25.

Complements semantic search where embeddings are weak: requirement codes
(GV.RR-02), article numbers, measure identifiers, exact technical terms.

Columns: `header` (source + breadcrumb), `body` (chunk text), `ids` (compact
identifiers: "GV.RR-02" -> "gvrr02", "art. 21" -> "art21") and `req` (the
chunk's OWN requirement code). BM25 weights: req 8.0 > ids 3.0 > body 1.0 >
header 0.5 — being GV.RR-02 outranks merely mentioning it.

Italian has no FTS5 stemmer; a light, documented normalisation is applied to
query terms instead: stop-words are dropped and words of 5+ letters are
searched as prefixes after removing their final vowels
("politiche" -> politic*, "revisioni" -> revision*, "backup" -> backup*).
This can over-match (e.g. "revisione" and "revisionare"): BM25 ranking and the
fusion with the semantic channel absorb it.
"""

from __future__ import annotations

import re
import unicodedata

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.services.parsers.text_utils import extract_identifiers

FTS_TABLE = "kb_chunks_fts"
# Same DDL as the Alembic migration (kept there verbatim: migrations never import app code).
# Used directly only by tests that build the schema with metadata.create_all().
FTS_DDL = (
    "CREATE VIRTUAL TABLE IF NOT EXISTS kb_chunks_fts USING fts5("
    "chunk_id UNINDEXED, version_id UNINDEXED, header, body, ids, req, "
    "tokenize = 'unicode61 remove_diacritics 2')"
)
# chunk_id, version_id, header, body, ids (codes mentioned), req (the chunk's OWN requirement code)
BM25_WEIGHTS = "0.0, 0.0, 0.5, 1.0, 3.0, 8.0"

STOPWORDS = frozenset("""
a ad al alla alle allo agli ai all anche che chi ci come con cosa da dal dalla dalle dai degli dei del della
delle dello di e ed gli ha hanno il in la le lo loro ma ne nei nel nella nelle nello non o ogni per più piu
quale quali quando quanto quelle quelli quello questa queste questi questo se si sia sono su sua sue sui sul
sulla sulle suo tra un una uno viene vengono deve devono essere è stato stati stata state fra tutte tutti
""".split())


def compact_identifier(identifier: str) -> str:
    return re.sub(r"[^0-9a-z]", "", identifier.lower())


def _fold(word: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", word) if not unicodedata.combining(c)).lower()


def light_stem(word: str) -> str:
    """Prefix form for Italian inflections (documented heuristic, not a real stemmer)."""
    if len(word) < 5 or word.isdigit():
        return word
    stem = word.rstrip("aeiou")
    if stem.endswith(("ch", "gh")):  # politiche/politica, dialoghi/dialogo
        stem = stem[:-1]
    return f"{stem}*" if len(stem) >= 4 else word


def build_fts_query(query: str) -> tuple[str | None, list[str], list[str]]:
    """Return (fts5 MATCH expression, identifiers, terms). None when nothing is searchable."""
    identifiers = extract_identifiers(query)
    id_clauses = [f"{{ids req}}:{compact_identifier(i)}" for i in identifiers]
    remainder = query
    for ident in identifiers:
        remainder = re.sub(re.escape(ident), " ", remainder, flags=re.I)
    words = [_fold(w) for w in re.findall(r"\w+", remainder)]
    terms: list[str] = []
    for w in words:
        if w in STOPWORDS or (len(w) < 3 and not w.isdigit()):
            continue
        t = light_stem(w)
        if t not in terms:
            terms.append(t)
    clauses = id_clauses + terms
    return (" OR ".join(clauses) if clauses else None), identifiers, terms


class KeywordIndex:
    """All access to the FTS table goes through this class (SQLite-specific by design)."""

    @staticmethod
    def available(session: Session) -> bool:
        return session.execute(
            text("SELECT 1 FROM sqlite_master WHERE type='table' AND name=:n"), {"n": FTS_TABLE}
        ).first() is not None

    @staticmethod
    def replace_version(session: Session, version_id: str, rows: list[dict[str, object]]) -> None:
        """rows: {chunk_id, header, body, identifiers, requirement_id}"""
        session.execute(text(f"DELETE FROM {FTS_TABLE} WHERE version_id = :v"), {"v": version_id})
        for r in rows:
            session.execute(
                text(f"INSERT INTO {FTS_TABLE} (chunk_id, version_id, header, body, ids, req) "
                     "VALUES (:c, :v, :h, :b, :i, :r)"),
                {"c": r["chunk_id"], "v": version_id, "h": r["header"], "b": r["body"],
                 "i": " ".join(compact_identifier(str(i)) for i in r["identifiers"]),  # type: ignore[attr-defined]
                 "r": compact_identifier(str(r["requirement_id"])) if r.get("requirement_id") else ""},
            )

    @staticmethod
    def delete_versions(session: Session, version_ids: list[str]) -> None:
        for v in version_ids:
            session.execute(text(f"DELETE FROM {FTS_TABLE} WHERE version_id = :v"), {"v": v})

    @staticmethod
    def search(session: Session, match: str, limit: int) -> list[tuple[str, float]]:
        """(chunk_id, bm25) for chunks of CURRENT, INDEXED versions only; lower bm25 = better."""
        rows = session.execute(
            text(
                f"SELECT f.chunk_id, bm25({FTS_TABLE}, {BM25_WEIGHTS}) AS score "
                f"FROM {FTS_TABLE} f "
                "JOIN knowledge_versions v ON v.id = f.version_id "
                f"WHERE {FTS_TABLE} MATCH :q AND v.is_current = 1 AND v.status = 'INDEXED' "
                "ORDER BY score LIMIT :k"
            ),
            {"q": match, "k": limit},
        ).all()
        return [(r[0], float(r[1])) for r in rows]
