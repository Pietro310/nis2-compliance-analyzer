#!/usr/bin/env python3
"""Import the Knowledge Base sources described in a TOML manifest.

    backend/.venv/bin/python scripts/ingest_kb.py [--manifest knowledge_base_manifest.toml] [--dry-run]

Uses exactly the same service as the web API (validation, deduplication,
versioning, parsing, audit trail). Idempotent:
  * a file already in the Knowledge Base (same SHA-256)            -> skipped
  * a new file for an existing source with a new `version` value   -> imported as new version
  * a new file for an existing source with an existing `version`   -> error (bump the version)
Files present in the source folder but not listed in the manifest are reported.

Indexing (chunks + embeddings) is added in Phase 4.
"""

from __future__ import annotations

import argparse
import hashlib
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app.core.config import get_settings  # noqa: E402
from app.core.database import check_database, get_engine, get_session_factory  # noqa: E402
from app.core.dependencies import get_parser_registry  # noqa: E402
from app.core.errors import AppError  # noqa: E402
from app.schemas.knowledge import KnowledgeSourceCreate, VersionMetadata  # noqa: E402
from app.services.jobs import InlineJobRunner  # noqa: E402
from app.services.knowledge.pipeline import KnowledgeParsePipeline  # noqa: E402
from app.services.knowledge.service import KnowledgeBaseService  # noqa: E402
from app.services.knowledge.storage import FileStorage  # noqa: E402
from app.services.parsers.detection import ALLOWED_MIME_TYPES, EXTENSION_FORMATS  # noqa: E402

SUPPORTED = set(EXTENSION_FORMATS)
VERSION_FIELDS = set(VersionMetadata.model_fields)


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while chunk := fh.read(1 << 20):
            h.update(chunk)
    return h.hexdigest()


def mime_for(path: Path) -> str:
    fmt = EXTENSION_FORMATS[path.suffix.lower()]
    return sorted(ALLOWED_MIME_TYPES[fmt])[0]


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--manifest", type=Path, default=ROOT / "knowledge_base_manifest.toml")
    ap.add_argument("--dry-run", action="store_true", help="validate the manifest and show the plan only")
    args = ap.parse_args()

    manifest = tomllib.loads(args.manifest.read_text(encoding="utf-8"))
    source_dir = (ROOT / manifest.get("source_dir", "knowledge-base")).resolve()
    sources = manifest.get("source", [])
    excluded = {e["file"]: e.get("reason", "") for e in manifest.get("exclude", [])}

    # Validate the whole manifest before touching anything.
    problems: list[str] = []
    plan: list[tuple[Path, KnowledgeSourceCreate]] = []
    for entry in sources:
        entry = dict(entry)
        path = source_dir / entry.pop("file")
        if not path.is_file():
            problems.append(f"file mancante: {path.name}")
            continue
        try:
            plan.append((path, KnowledgeSourceCreate.model_validate(entry)))
        except ValueError as exc:
            problems.append(f"{path.name}: metadati non validi: {exc}")
    listed = {p.name for p, _ in plan} | set(excluded)
    unlisted = sorted(p.name for p in source_dir.glob("*") if p.suffix.lower() in SUPPORTED and p.name not in listed)
    if problems:
        print("Manifest non valido:\n  - " + "\n  - ".join(problems))
        return 2

    ok, revision, err = check_database(get_engine())
    if not ok or not revision:
        print(f"Database non pronto ({err or 'migrazioni non applicate'}). Eseguire: make migrate")
        return 2

    session_factory = get_session_factory()
    settings = get_settings()
    storage = FileStorage(settings)
    pipeline = KnowledgeParsePipeline(session_factory, storage, get_parser_registry())

    print(f"Fonte: {source_dir}\nManifest: {args.manifest.name} ({len(plan)} fonti, {len(excluded)} escluse)\n")
    counts = {"importate": 0, "nuove versioni": 0, "già presenti": 0, "errori": 0}
    for path, meta in plan:
        with session_factory() as session:
            service = KnowledgeBaseService(session, settings, storage, InlineJobRunner(), pipeline)
            checksum = sha256(path)
            existing_file = service.repo.find_version_by_checksum(checksum)
            existing_doc = service.repo.get_document(meta.document_id) if meta.document_id else None
            label = f"{meta.document_id} v{meta.version}"
            try:
                if existing_file is not None:
                    counts["già presenti"] += 1
                    print(f"= {label:<52} già presente ({existing_file.document.document_id} "
                          f"v{existing_file.version}, {existing_file.status})")
                    continue
                if args.dry_run:
                    action = "nuova versione" if existing_doc else "nuova fonte"
                    print(f"+ {label:<52} {action}: {path.name}")
                    continue
                with path.open("rb") as fh:
                    if existing_doc is None:
                        result = service.create_source(meta, fh, path.name, mime_for(path))
                        counts["importate"] += 1
                    else:
                        vmeta = VersionMetadata(**meta.model_dump(include=VERSION_FIELDS))
                        result = service.add_version(meta.document_id, vmeta, fh, path.name, mime_for(path))
                        counts["nuove versioni"] += 1
                latest = result.latest_version
                assert latest is not None
                print(f"+ {label:<52} {latest.status}: {latest.block_count or 0} blocchi, "
                      f"{latest.section_count or 0} sezioni, {len(latest.warnings)} avvisi")
                for notice in result.notices:
                    print(f"    ! {notice}")
            except AppError as exc:
                counts["errori"] += 1
                print(f"x {label:<52} {exc.code}: {exc.message}")

    for name, reason in excluded.items():
        print(f"- {name}\n    escluso: {reason}")
    for name in unlisted:
        print(f"? {name}: presente nella cartella ma non nel manifest (non importato)")

    print("\nRiepilogo: " + ", ".join(f"{k} {v}" for k, v in counts.items()))
    if args.dry_run:
        print("(dry-run: nessuna modifica effettuata)")
    return 1 if counts["errori"] else 0


if __name__ == "__main__":
    sys.exit(main())
