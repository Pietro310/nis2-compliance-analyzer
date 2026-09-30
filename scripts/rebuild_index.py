#!/usr/bin/env python3
"""Rebuild the Knowledge Base vector index (spec §45).

    backend/.venv/bin/python scripts/rebuild_index.py [--reparse-outdated] [--status]

Builds a NEW Qdrant collection with the currently configured embedding model
(vector size measured from the model), indexes every source (current version,
or latest processed one), swaps the alias atomically and drops the old
collection. All-or-nothing: on failure the previous index stays in use.

--reparse-outdated  first re-parse versions processed by an older parser
                    version (e.g. after a parser fix), then rebuild.
--status            only print the index status.

Requires Ollama and Qdrant running. Unchanged chunks are not re-embedded
(embedding cache) unless the embedding model changed.
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from sqlalchemy import select  # noqa: E402

from app.core.database import check_database, get_engine, get_session_factory  # noqa: E402
from app.core.dependencies import build_kb_service, get_parser_registry  # noqa: E402
from app.core.errors import AppError  # noqa: E402
from app.models.enums import KnowledgeStatus  # noqa: E402
from app.models.knowledge import KnowledgeVersion  # noqa: E402
from app.services.jobs import InlineJobRunner  # noqa: E402
from app.services.parsers.models import SourceFormat  # noqa: E402


def print_status(service) -> None:  # type: ignore[no-untyped-def]
    s = service.index_status()
    a = s.active
    print(f"Alias: {s.alias}   modello configurato: {s.configured_embedding_model}")
    if a:
        print(f"Indice attivo: {a.collection_name} (v{a.index_version}) · {a.embedding_model} · dim "
              f"{a.embedding_dimension} · chunker v{a.chunker_version} · {s.points_count} vettori")
    else:
        print("Nessun indice attivo.")
    if s.stale:
        print(f"! Da ricostruire: {s.stale_reason}")
    if s.outdated_reason:
        print(f"i {s.outdated_reason}")
    if s.last_failed:
        print(f"! Ultimo rebuild fallito: {s.last_failed.collection_name}: {s.last_failed.status_message}")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--reparse-outdated", action="store_true")
    ap.add_argument("--status", action="store_true")
    args = ap.parse_args()

    ok, revision, err = check_database(get_engine())
    if not ok or not revision:
        print(f"Database non pronto ({err or 'migrazioni non applicate'}). Eseguire: make migrate")
        return 2

    inline = InlineJobRunner()
    with get_session_factory()() as session:
        service = build_kb_service(session, runner=inline, index_runner=inline)
        if args.status:
            print_status(service)
            return 0

        if args.reparse_outdated:
            registry = get_parser_registry()
            current = {fmt: registry.parser_for(fmt).version for fmt in SourceFormat}
            outdated = [
                v for v in session.scalars(select(KnowledgeVersion))
                if v.parser_version and v.parser_version != current[SourceFormat(v.file_format)]
                and v.status != KnowledgeStatus.OCR_REQUIRED.value
            ]
            print(f"Versioni da rielaborare (parser aggiornato): {len(outdated)}")
            for v in outdated:
                print(f"  ~ {v.document.document_id} v{v.version}: parser {v.parser_version} -> "
                      f"{current[SourceFormat(v.file_format)]}")
                service.reparse(v.id)  # inline: parse (+ index into the active index)

        print("Ricostruzione dell'indice in corso…")
        started = time.perf_counter()
        try:
            service.indexer.rebuild()
        except AppError as exc:
            print(f"x Rebuild fallito ({exc.code}): {exc.message}\n  L'indice precedente resta in uso.")
            return 1
        session.expire_all()
        print(f"Completato in {time.perf_counter() - started:.1f}s")
        print_status(service)
        for d in service.list_sources():
            v = d.current_version
            print(f"  {d.document_id:<36} {d.status:<9} {(v.chunk_count if v else 0) or 0:>4} chunk"
                  f"{'  ! ' + '; '.join(d.notices) if d.notices else ''}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
