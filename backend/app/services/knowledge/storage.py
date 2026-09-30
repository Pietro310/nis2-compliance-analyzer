"""File storage for uploaded sources and their extracted content.

Security rules (spec §19):
* the client-supplied filename is sanitised and kept ONLY as display metadata;
* files are stored under internally generated names (UUID), so a filename can
  never influence a filesystem path (no path traversal);
* uploads are streamed to a temp file with a hard size limit, hashing on the fly;
* every resolved path is checked to stay inside its storage directory.
"""

from __future__ import annotations

import hashlib
import os
import re
import shutil
import unicodedata
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO

from app.core.config import Settings
from app.core.errors import FileTooLargeError, ValidationFailedError
from app.services.parsers.models import DocumentContent

CHUNK = 1024 * 1024
MAX_FILENAME = 200
_UNSAFE_CHARS = re.compile(r"[^\w\s.\-()\[\]'&,+]")


def sanitize_filename(name: str | None) -> str:
    """Display-safe filename: basename only, printable, no path separators."""
    name = (name or "").replace("\\", "/").split("/")[-1]
    name = unicodedata.normalize("NFC", name)
    name = "".join(ch for ch in name if ch.isprintable())
    name = _UNSAFE_CHARS.sub("_", name).strip(" .")
    if len(name) > MAX_FILENAME:
        stem, dot, ext = name.rpartition(".")
        if dot and len(ext) <= 10:
            name = stem[: MAX_FILENAME - len(ext) - 1].rstrip() + "." + ext
        else:
            name = name[:MAX_FILENAME]
    return name or "file"


@dataclass
class ReceivedFile:
    temp_path: Path
    filename: str  # sanitised original name
    size_bytes: int
    checksum_sha256: str
    mime_type: str | None


def _safe_join(base: Path, name: str) -> Path:
    path = (base / name).resolve()
    if not path.is_relative_to(base.resolve()) or path == base.resolve():
        raise ValidationFailedError("Percorso file non valido.")
    return path


class FileStorage:
    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        settings.ensure_directories()
        self.kb_dir = settings.knowledge_base_dir
        self.uploads_dir = settings.uploads_dir
        self.reports_dir = settings.reports_dir
        self.processed_dir = settings.processed_dir
        self.temp_dir = settings.temp_dir

    # ---------------------------------------------------------------- upload
    def receive(self, stream: BinaryIO, filename: str | None, mime_type: str | None) -> ReceivedFile:
        """Stream an upload to a temp file, enforcing the size limit and hashing it."""
        limit = self._settings.max_upload_size_bytes
        temp = _safe_join(self.temp_dir, f"upload-{uuid.uuid4().hex}")
        digest = hashlib.sha256()
        size = 0
        try:
            with temp.open("wb") as out:
                while chunk := stream.read(CHUNK):
                    size += len(chunk)
                    if size > limit:
                        raise FileTooLargeError(
                            f"Il file supera la dimensione massima di {self._settings.max_upload_size_mb} MB."
                        )
                    digest.update(chunk)
                    out.write(chunk)
        except BaseException:
            temp.unlink(missing_ok=True)
            raise
        return ReceivedFile(
            temp_path=temp,
            filename=sanitize_filename(filename),
            size_bytes=size,
            checksum_sha256=digest.hexdigest(),
            mime_type=(mime_type or None),
        )

    @staticmethod
    def discard(received: ReceivedFile) -> None:
        received.temp_path.unlink(missing_ok=True)

    # --------------------------------------------------------- knowledge base
    def store_kb_file(self, received: ReceivedFile, stored_filename: str) -> Path:
        target = _safe_join(self.kb_dir, stored_filename)
        shutil.move(received.temp_path, target)
        os.chmod(target, 0o640)
        return target

    def kb_path(self, stored_filename: str) -> Path:
        return _safe_join(self.kb_dir, stored_filename)

    def delete_kb_file(self, stored_filename: str) -> None:
        self.kb_path(stored_filename).unlink(missing_ok=True)

    # ------------------------------------------------------- company documents
    def store_upload(self, received: ReceivedFile, stored_filename: str) -> Path:
        target = _safe_join(self.uploads_dir, stored_filename)
        shutil.move(received.temp_path, target)
        os.chmod(target, 0o640)
        return target

    def upload_path(self, stored_filename: str) -> Path:
        return _safe_join(self.uploads_dir, stored_filename)

    def delete_upload(self, stored_filename: str | None) -> None:
        if stored_filename:
            self.upload_path(stored_filename).unlink(missing_ok=True)

    # ---------------------------------------------------------------- reports
    def write_report(self, name: str, text: str) -> None:
        path = _safe_join(self.reports_dir, name)
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_text(text, encoding="utf-8")
        tmp.replace(path)

    def report_path(self, name: str) -> Path:
        return _safe_join(self.reports_dir, name)

    def delete_report(self, name: str | None) -> None:
        if name:
            _safe_join(self.reports_dir, name).unlink(missing_ok=True)

    # ------------------------------------------------------ extracted content
    def write_processed(self, key: str, content: DocumentContent) -> str:
        name = f"{key}.json"
        path = _safe_join(self.processed_dir, name)
        tmp = path.with_suffix(".json.tmp")
        tmp.write_text(content.model_dump_json(), encoding="utf-8")
        tmp.replace(path)  # atomic
        return name

    def read_processed(self, name: str) -> DocumentContent:
        return DocumentContent.model_validate_json(_safe_join(self.processed_dir, name).read_text(encoding="utf-8"))

    def delete_processed(self, name: str | None) -> None:
        if name:
            _safe_join(self.processed_dir, name).unlink(missing_ok=True)
