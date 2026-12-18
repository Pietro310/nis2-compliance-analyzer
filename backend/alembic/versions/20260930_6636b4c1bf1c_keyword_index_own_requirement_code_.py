"""keyword index: own requirement code column

Revision ID: 6636b4c1bf1c
Revises: d03fc98df75b
Create Date: 2026-09-30 10:59:26.797394
"""
import json
import re
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = '6636b4c1bf1c'
down_revision: str | None = 'd03fc98df75b'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


_OLD = ("CREATE VIRTUAL TABLE kb_chunks_fts USING fts5("
        "chunk_id UNINDEXED, version_id UNINDEXED, header, body, ids, "
        "tokenize = 'unicode61 remove_diacritics 2')")
_NEW = ("CREATE VIRTUAL TABLE kb_chunks_fts USING fts5("
        "chunk_id UNINDEXED, version_id UNINDEXED, header, body, ids, req, "
        "tokenize = 'unicode61 remove_diacritics 2')")


def _compact(value: object) -> str:
    return re.sub(r"[^0-9a-z]", "", str(value).lower())


def _rebuild(with_req: bool) -> None:
    """FTS5 tables cannot be altered: recreate and refill from kb_chunks (the source of truth)."""
    bind = op.get_bind()
    if bind.dialect.name != "sqlite":
        return
    op.execute("DROP TABLE IF EXISTS kb_chunks_fts")
    op.execute(_NEW if with_req else _OLD)
    rows = bind.execute(sa.text("SELECT id, version_id, context_header, text, payload FROM kb_chunks")).fetchall()
    for chunk_id, version_id, header, body, payload in rows:
        data = json.loads(payload) if isinstance(payload, str) else (payload or {})
        params = {"c": chunk_id, "v": version_id, "h": header, "b": body,
                  "i": " ".join(_compact(i) for i in data.get("identifiers") or [])}
        if with_req:
            params["r"] = _compact(data["requirement_id"]) if data.get("requirement_id") else ""
            sql = "INSERT INTO kb_chunks_fts (chunk_id, version_id, header, body, ids, req) VALUES (:c,:v,:h,:b,:i,:r)"
        else:
            sql = "INSERT INTO kb_chunks_fts (chunk_id, version_id, header, body, ids) VALUES (:c,:v,:h,:b,:i)"
        bind.execute(sa.text(sql), params)


def upgrade() -> None:
    # `req` holds the chunk's OWN requirement code: being GV.RR-02 must outrank merely mentioning it.
    _rebuild(with_req=True)


def downgrade() -> None:
    _rebuild(with_req=False)
