"""Text extraction for supported policy-document formats.

Only uses libraries already present in this environment (pypdf,
beautifulsoup4) -- nothing new was installed for this. Plain-text and
HTML extraction use the Python standard library plus bs4; PDF extraction
uses pypdf.
"""
from __future__ import annotations

import io
from abc import ABC, abstractmethod
from dataclasses import dataclass


@dataclass
class ExtractionResult:
    text: str
    success: bool
    error: str | None = None


class TextExtractor(ABC):
    @abstractmethod
    def extract(self, raw_bytes: bytes) -> ExtractionResult: ...


def looks_binary(raw_bytes: bytes) -> bool:
    """NUL bytes or many control characters in the first 4 KB: an image, archive or other binary file
    renamed to .txt/.html, which would otherwise "decode" as latin-1 junk."""
    head = raw_bytes[:4096]
    if b"\x00" in head:
        return True
    control = sum(1 for b in head if b < 32 and b not in (9, 10, 12, 13))
    return bool(head) and control / len(head) > 0.05


class PlainTextExtractor(TextExtractor):
    def extract(self, raw_bytes: bytes) -> ExtractionResult:
        if looks_binary(raw_bytes):
            return ExtractionResult(text="", success=False,
                                    error="The file does not look like plain text (it contains binary data).")
        try:
            text = raw_bytes.decode("utf-8")
        except UnicodeDecodeError:
            try:
                text = raw_bytes.decode("latin-1")
            except Exception as e:  # pragma: no cover - extremely unlikely
                return ExtractionResult(text="", success=False, error=f"decode failed: {e}")
        if not text.strip():
            return ExtractionResult(text="", success=False, error="The file contains no readable text.")
        return ExtractionResult(text=text, success=True)


class HtmlExtractor(TextExtractor):
    def extract(self, raw_bytes: bytes) -> ExtractionResult:
        if looks_binary(raw_bytes):
            return ExtractionResult(text="", success=False,
                                    error="The file does not look like HTML (it contains binary data).")
        try:
            from bs4 import BeautifulSoup

            soup = BeautifulSoup(raw_bytes, "html.parser")
            for tag in soup(["script", "style"]):
                tag.decompose()
            text = soup.get_text(separator="\n").strip()
            if not text:
                return ExtractionResult(text="", success=False, error="The HTML page contains no readable text.")
            return ExtractionResult(text=text, success=True)
        except Exception as e:
            return ExtractionResult(text="", success=False, error=str(e))


class PdfExtractor(TextExtractor):
    def extract(self, raw_bytes: bytes) -> ExtractionResult:
        if b"%PDF-" not in raw_bytes[:1024]:
            return ExtractionResult(text="", success=False,
                                    error="The file is not a PDF (no PDF header found); it may be corrupt or mislabelled.")
        try:
            from pypdf import PdfReader

            reader = PdfReader(io.BytesIO(raw_bytes))
            if reader.is_encrypted:
                return ExtractionResult(text="", success=False,
                                        error="The PDF is password-protected; upload an unprotected copy.")
            pages_text = [page.extract_text() or "" for page in reader.pages]
            text = "\n\n".join(pages_text).strip()
            if not text:
                return ExtractionResult(
                    text="", success=False,
                    error="No text could be extracted. This is probably a scanned/image-only PDF; "
                          "scanned PDFs are not supported because OCR is not implemented. Upload a text-based PDF, "
                          "or the document as TXT or HTML.",
                )
            return ExtractionResult(text=text, success=True)
        except Exception as e:
            return ExtractionResult(text="", success=False, error=f"The PDF could not be read ({type(e).__name__}: {e}).")


_EXTRACTORS: dict[str, TextExtractor] = {
    ".txt": PlainTextExtractor(),
    ".html": HtmlExtractor(),
    ".htm": HtmlExtractor(),
    ".pdf": PdfExtractor(),
}


def get_extractor(file_extension: str) -> TextExtractor | None:
    return _EXTRACTORS.get(file_extension.lower())
