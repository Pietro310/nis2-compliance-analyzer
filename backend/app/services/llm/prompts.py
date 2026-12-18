"""Versioned prompt templates (spec §40).

Prompts live in backend/app/prompts/*.md, never inside Python services:

    ---
    id: requirement_extraction
    version: 1.0.0
    description: …
    ---
    ## system
    …text…
    ## user
    …text with {placeholders}…

Every prompt actually used is recorded in `prompt_versions` (id, version, SHA-256
of the content), and callers store (prompt_id, version, sha256) with their results,
so any output can be traced back to the exact instructions that produced it.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.models.requirements import PromptVersion

PROMPTS_DIR = Path(__file__).resolve().parents[2] / "prompts"
_FRONT_MATTER = re.compile(r"^---\n(.*?)\n---\n(.*)$", re.S)
_SECTION = re.compile(r"^## (system|user)\s*$", re.M)


@dataclass(frozen=True)
class PromptTemplate:
    prompt_id: str
    version: str
    description: str
    system: str
    user: str
    sha256: str
    content: str

    def render(self, **values: str) -> tuple[str, str]:
        try:
            return self.system.format(**values), self.user.format(**values)
        except KeyError as exc:
            raise AppError(f"Prompt '{self.prompt_id}': valore mancante per {exc}.") from exc

    @property
    def ref(self) -> dict[str, str]:
        return {"prompt_id": self.prompt_id, "version": self.version, "sha256": self.sha256}


def parse_prompt(content: str) -> PromptTemplate:
    m = _FRONT_MATTER.match(content)
    if not m:
        raise AppError("Prompt senza intestazione (front matter).")
    meta = dict(
        (k.strip(), v.strip()) for k, v in (line.split(":", 1) for line in m.group(1).splitlines() if ":" in line)
    )
    parts = _SECTION.split(m.group(2))
    sections = {parts[i]: parts[i + 1].strip() for i in range(1, len(parts) - 1, 2)}
    if not {"id", "version"} <= meta.keys() or not {"system", "user"} <= sections.keys():
        raise AppError("Prompt incompleto: servono id, version e le sezioni '## system' e '## user'.")
    return PromptTemplate(
        prompt_id=meta["id"], version=meta["version"], description=meta.get("description", ""),
        system=sections["system"], user=sections["user"],
        sha256=hashlib.sha256(content.encode("utf-8")).hexdigest(), content=content,
    )


@lru_cache
def load_prompt(prompt_id: str) -> PromptTemplate:
    path = PROMPTS_DIR / f"{prompt_id}.md"
    if not path.is_file():
        raise AppError(f"Prompt '{prompt_id}' non trovato in {PROMPTS_DIR}.")
    template = parse_prompt(path.read_text(encoding="utf-8"))
    if template.prompt_id != prompt_id:
        raise AppError(f"Il file {path.name} dichiara id '{template.prompt_id}'.")
    return template


def register_prompt(session: Session, template: PromptTemplate) -> None:
    """Record the exact prompt text (idempotent). Caller commits."""
    exists = session.scalar(select(PromptVersion.id).where(
        PromptVersion.prompt_id == template.prompt_id, PromptVersion.version == template.version,
        PromptVersion.sha256 == template.sha256))
    if exists is None:
        session.add(PromptVersion(prompt_id=template.prompt_id, version=template.version,
                                  sha256=template.sha256, content=template.content))
