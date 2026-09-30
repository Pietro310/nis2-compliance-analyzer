"""OCR abstraction (interface only in the MVP).

The MVP does NOT perform OCR: PDFs without a usable text layer are marked
OCR_REQUIRED and the user is informed. A local OCR engine (e.g. Tesseract or
Apple Vision via a helper) can later be plugged in by implementing
`OCRProvider` and passing it to `PdfParser`.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from pathlib import Path


class OCRUnavailableError(RuntimeError):
    pass


class OCRProvider(ABC):
    name: str

    @abstractmethod
    def is_available(self) -> bool: ...

    @abstractmethod
    def ocr_pdf_page(self, pdf_path: Path, page_number: int) -> str:
        """Return the recognised text of a 1-based page."""


class NoOCRProvider(OCRProvider):
    """Default: OCR not configured."""

    name = "none"

    def is_available(self) -> bool:
        return False

    def ocr_pdf_page(self, pdf_path: Path, page_number: int) -> str:
        raise OCRUnavailableError("Nessun motore OCR locale configurato.")
