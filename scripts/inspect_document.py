#!/usr/bin/env python3
"""Show what the parsers extract from a document (debugging / transparency tool).

    backend/.venv/bin/python scripts/inspect_document.py FILE [FILE ...]
        [--blocks N]      print the first N blocks (default 25, 0 = none, -1 = all)
        [--sections]      print the full section tree
        [--json OUT]      write the complete normalised DocumentContent as JSON
                          (only valid with a single FILE)

Nothing is sent anywhere: parsing is purely local.
"""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app.core.errors import AppError  # noqa: E402
from app.services.parsers.models import DocumentContent  # noqa: E402
from app.services.parsers.registry import ParserRegistry  # noqa: E402


def summarize(c: DocumentContent, n_blocks: int, show_sections: bool) -> None:
    m = c.metadata
    print(f"\n=== {m.filename}")
    print(f"  format={m.format.value}  parser={m.parser} v{m.parser_version} (lib {m.library_version})")
    print(f"  status={c.status.value}  size={m.size_bytes:,} B  sha256={m.checksum_sha256[:16]}…  "
          f"parse={m.parse_duration_ms} ms")
    if m.title:
        print(f"  title={m.title!r}")
    if m.page_count:
        text_pages = sum(p.has_text for p in c.pages)
        print(f"  pages={m.page_count} (with text: {text_pages}, needing OCR: {sum(p.needs_ocr for p in c.pages)})")
    for s in c.sheets:
        print(f"  sheet {s.name!r}: header row {s.header_row}, {s.data_row_count} data rows, headers={s.headers}")
    counts: dict[str, int] = {}
    for b in c.blocks:
        counts[b.type.value] = counts.get(b.type.value, 0) + 1
    print(f"  blocks={len(c.blocks)} {counts}  sections={len(c.sections)}")
    for w in c.warnings:
        print(f"  ! {w}")
    if m.extra:
        print(f"  extra={m.extra}")

    if show_sections and c.sections:
        print("  --- sections")
        for s in c.sections:
            print(f"    {'  ' * s.level}[L{s.level}] {s.path[-1]}  ({s.location.label()})")

    blocks = c.blocks if n_blocks < 0 else c.blocks[:n_blocks]
    if blocks:
        print(f"  --- first {len(blocks)} blocks")
        for b in blocks:
            text = b.text.replace("\n", " ⏎ ")
            ids = f" ids={b.identifiers}" if b.identifiers else ""
            print(f"    {b.id} {b.type.value:<9} [{b.location.label()}]{ids}\n        {text[:160]}")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("files", nargs="+", type=Path)
    ap.add_argument("--blocks", type=int, default=25)
    ap.add_argument("--sections", action="store_true")
    ap.add_argument("--json", type=Path)
    args = ap.parse_args()
    if args.json and len(args.files) != 1:
        ap.error("--json requires exactly one input file")

    logging.basicConfig(level=logging.WARNING)
    registry = ParserRegistry()
    failures = 0
    for f in args.files:
        try:
            content = registry.parse(f)
        except AppError as exc:
            failures += 1
            print(f"\n=== {f.name}\n  ERROR {exc.code}: {exc.message}")
            continue
        summarize(content, args.blocks, args.sections)
        if args.json:
            args.json.write_text(content.model_dump_json(indent=2), encoding="utf-8")
            print(f"\n  JSON written to {args.json}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
