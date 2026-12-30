"""PDF ingestion: page text, paper metadata, and stable content identifiers."""

from __future__ import annotations

import math
import re
from collections import Counter
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from .models import ParsedDocument, ParsedPage
from .text_utils import (
    collapse_whitespace,
    file_sha256,
    join_lines,
    normalize_unicode,
)

try:  # Import lazily so help text and non-PDF unit tests work without PyMuPDF.
    import pymupdf as fitz  # type: ignore
except ImportError:  # pragma: no cover - exercised only when the dependency is absent
    fitz = None


class DocumentParseError(RuntimeError):
    """Raised when a PDF cannot be opened or yields no usable text."""


_PAGE_NUMBER_RE = re.compile(
    r"^(?:page\s+)?\d{1,4}(?:\s*(?:/|of)\s*\d{1,4})?$",
    re.IGNORECASE,
)
_SECTION_NAME_RE = re.compile(
    r"^(?:abstract|introduction|related work|background|methodology|methods?|"
    r"experiments?|results?|discussion|conclusions?|references|bibliography|"
    r"acknowledg(?:e)?ments?|appendix)$",
    re.IGNORECASE,
)
_DOI_RE = re.compile(r"\b10\.\d{4,9}/[^\s\"'<>]+")


def _clean_metadata_text(value: Any, limit: int = 500) -> str:
    if value is None:
        return ""
    return collapse_whitespace(join_lines(str(value)))[:limit]


def _usable_title(value: str) -> bool:
    if not value or len(value) < 4 or len(value) > 300:
        return False
    lowered = value.lower().strip()
    if lowered in {"untitled", "title", "document", "paper"}:
        return False
    if lowered.endswith((".doc", ".docx", ".pdf", ".tex")):
        return False
    if lowered.startswith("microsoft word - "):
        return False
    return True


def _infer_title_from_first_page(page: Any) -> str:
    """Use the largest early font on page one as a fallback title."""

    try:
        payload = page.get_text("dict")
    except Exception:
        return ""

    page_height = float(page.rect.height or 0)
    candidates: List[Tuple[float, float, str]] = []
    for block in payload.get("blocks", []):
        if block.get("type") != 0:
            continue
        for line in block.get("lines", []):
            spans = line.get("spans", [])
            text = "".join(str(span.get("text", "")) for span in spans)
            text = collapse_whitespace(normalize_unicode(text))
            if not text or len(text) > 300:
                continue
            if _SECTION_NAME_RE.match(text.strip(" .:")):
                continue
            word_count = len(text.split())
            if word_count < 2 or word_count > 30:
                continue
            bbox = line.get("bbox", (0, 0, 0, 0))
            y0 = float(bbox[1] if len(bbox) > 1 else 0)
            if page_height and y0 > page_height * 0.55:
                continue
            size = max((float(span.get("size", 0) or 0) for span in spans), default=0.0)
            if size <= 0:
                continue
            candidates.append((size, y0, text))

    if not candidates:
        return ""
    # Largest font wins; the topmost line breaks ties.
    candidates.sort(key=lambda item: (-item[0], item[1]))
    best_size, _, title = candidates[0]
    # A wrapped title often has a second line in the same font.  Only merge a
    # directly following line when it is very close vertically.
    top_y = candidates[0][1]
    pieces = [title]
    for size, y0, text in sorted(candidates[1:], key=lambda item: item[1]):
        if abs(size - best_size) <= 0.6 and 0 <= y0 - top_y <= 32:
            candidate = " ".join(pieces + [text])
            if len(candidate) <= 300:
                pieces.append(text)
            break
    return " ".join(pieces).strip()


def _infer_year(metadata: Dict[str, Any]) -> Optional[int]:
    for key in ("creationDate", "modDate"):
        raw = _clean_metadata_text(metadata.get(key))
        match = re.search(r"(19|20)\d{2}", raw)
        if match:
            year = int(match.group(0))
            if 1900 <= year <= 2100:
                return year
    return None


def _split_authors(raw_author: str) -> Tuple[str, ...]:
    if not raw_author:
        return ()
    text = collapse_whitespace(join_lines(raw_author))
    # Semicolons are unambiguous; "and" is a common separator in PDF metadata.
    if ";" in text:
        pieces = re.split(r"\s*;\s*", text)
    elif re.search(r"\band\b", text):
        pieces = re.split(r"\s+and\s+", text)
    else:
        pieces = [text]
    authors = tuple(collapse_whitespace(piece) for piece in pieces if piece.strip())
    return authors


def _remove_page_furniture(raw_pages: List[Dict[str, Any]]) -> List[List[str]]:
    """Drop repeated running headers/footers and standalone page numbers."""

    if not raw_pages:
        return []
    page_count = len(raw_pages)
    key_counts: Counter[str] = Counter()
    for page in raw_pages:
        keys_on_page: set[str] = set()
        for block in page["blocks"]:
            if block["top"] or block["bottom"]:
                key = block["text"].lower()
                if key and len(key) <= 120:
                    keys_on_page.add(key)
        key_counts.update(keys_on_page)

    threshold = max(2, int(math.ceil(page_count * 0.5)))
    kept_pages: List[List[str]] = []
    for page in raw_pages:
        kept: List[str] = []
        for block in page["blocks"]:
            text = block["text"]
            key = text.lower()
            if block["top"] or block["bottom"]:
                if len(key) <= 120 and key_counts[key] >= threshold:
                    continue
                if _PAGE_NUMBER_RE.fullmatch(text.strip()):
                    continue
            kept.append(text)
        kept_pages.append(kept)
    return kept_pages


class PDFParser:
    """Extract clean, page-addressable text and lightweight paper metadata.

    PyMuPDF's text blocks preserve natural paragraph boundaries better than a
    raw stream of words.  Running headers/footers are identified statistically
    across pages, while page numbers are removed with a small pattern.
    Scanned PDFs without a text layer deliberately fail with an actionable
    message; OCR is outside this component's scope.
    """

    def __init__(
        self,
        *,
        max_file_mb: int = 200,
        min_text_chars: int = 20,
        remove_page_furniture: bool = True,
    ) -> None:
        self.max_file_mb = max_file_mb
        self.min_text_chars = min_text_chars
        self.remove_page_furniture = remove_page_furniture

    def parse(self, path: str | Path) -> ParsedDocument:
        if fitz is None:
            raise DocumentParseError(
                "PyMuPDF is required for PDF parsing. Install it with "
                "'pip install PyMuPDF' (import name: fitz)."
            )

        pdf_path = Path(path).expanduser().resolve()
        if not pdf_path.exists():
            raise FileNotFoundError(f"PDF not found: {pdf_path}")
        if not pdf_path.is_file():
            raise DocumentParseError(f"Not a regular file: {pdf_path}")
        if pdf_path.suffix.lower() != ".pdf":
            raise DocumentParseError(f"Unsupported file type (PDF required): {pdf_path.name}")
        if pdf_path.stat().st_size > self.max_file_mb * 1024 * 1024:
            raise DocumentParseError(
                f"PDF is larger than the {self.max_file_mb} MB limit: {pdf_path.name}"
            )
        if pdf_path.stat().st_size == 0:
            raise DocumentParseError(f"PDF is empty: {pdf_path.name}")

        sha256 = file_sha256(pdf_path)
        try:
            document = fitz.open(str(pdf_path))
        except Exception as exc:  # PyMuPDF raises backend-specific exceptions.
            raise DocumentParseError(f"Could not open PDF '{pdf_path.name}': {exc}") from exc

        try:
            if getattr(document, "is_encrypted", False) and getattr(document, "needs_pass", False):
                raise DocumentParseError(
                    f"PDF is password protected: {pdf_path.name}. "
                    "Remove the password before ingesting it."
                )
            if getattr(document, "page_count", 0) == 0:
                raise DocumentParseError(f"PDF has no pages: {pdf_path.name}")

            raw_metadata = dict(document.metadata or {})
            metadata_title = _clean_metadata_text(raw_metadata.get("title"))
            if metadata_title.lower().startswith("microsoft word - "):
                metadata_title = metadata_title[len("Microsoft Word - ") :].strip()

            inferred_title = _infer_title_from_first_page(document[0])

            raw_pages: List[Dict[str, Any]] = []
            for page in document:
                page_height = float(page.rect.height or 0)
                blocks: List[Dict[str, Any]] = []
                try:
                    extracted = page.get_text("blocks", sort=True)
                except Exception as exc:
                    raise DocumentParseError(
                        f"Could not extract text from page {page.number + 1} "
                        f"of '{pdf_path.name}': {exc}"
                    ) from exc
                for block in extracted:
                    if len(block) < 7 or block[6] != 0:
                        continue  # 0 = text block; 1 = image block.
                    text = join_lines(str(block[4]))
                    if not text:
                        continue
                    y0 = float(block[1])
                    y1 = float(block[3])
                    blocks.append(
                        {
                            "text": text,
                            "top": y0 <= page_height * 0.12,
                            "bottom": y1 >= page_height * 0.88,
                        }
                    )
                raw_pages.append({"blocks": blocks})

            page_texts = (
                _remove_page_furniture(raw_pages)
                if self.remove_page_furniture
                else [[block["text"] for block in page["blocks"]] for page in raw_pages]
            )
            pages: List[ParsedPage] = []
            for page_index, blocks in enumerate(page_texts, start=1):
                pages.append(ParsedPage(number=page_index, text="\n\n".join(blocks)))
        finally:
            document.close()

        pages_tuple = tuple(pages)
        total_chars = sum(len(page.text) for page in pages_tuple)
        if total_chars < self.min_text_chars:
            raise DocumentParseError(
                f"No usable text layer found in '{pdf_path.name}'. "
                "Scanned PDFs need OCR before ingestion."
            )

        title = metadata_title if _usable_title(metadata_title) else ""
        if not title:
            title = inferred_title if _usable_title(inferred_title) else ""
        if not title:
            title = pdf_path.stem.replace("_", " ").replace("-", " ").strip() or pdf_path.name

        authors = _split_authors(_clean_metadata_text(raw_metadata.get("author")))
        year = _infer_year(raw_metadata)

        full_text = "\n".join(page.text for page in pages_tuple)
        doi_match = _DOI_RE.search(full_text)
        doi = doi_match.group(0).rstrip(".,;)]}") if doi_match else None

        metadata: Dict[str, Any] = {
            "subject": _clean_metadata_text(raw_metadata.get("subject")),
            "keywords": _clean_metadata_text(raw_metadata.get("keywords")),
            "creator": _clean_metadata_text(raw_metadata.get("creator")),
            "producer": _clean_metadata_text(raw_metadata.get("producer")),
            "creation_date": _clean_metadata_text(raw_metadata.get("creationDate")),
            "mod_date": _clean_metadata_text(raw_metadata.get("modDate")),
            "source_filename": pdf_path.name,
            "file_size": pdf_path.stat().st_size,
            "extraction_engine": "PyMuPDF",
        }
        if doi:
            metadata["doi"] = doi

        return ParsedDocument(
            document_id=sha256[:16],
            source_path=str(pdf_path),
            title=collapse_whitespace(title),
            authors=authors,
            year=year,
            sha256=sha256,
            pages=pages_tuple,
            metadata=metadata,
        )
