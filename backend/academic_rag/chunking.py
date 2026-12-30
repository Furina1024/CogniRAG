"""Section-aware, page-aware chunking for academic papers."""

from __future__ import annotations

import re
from dataclasses import dataclass, replace
from typing import Iterable, List, Optional, Sequence, Tuple

from .models import Chunk, ParsedDocument
from .text_utils import (
    estimate_tokens,
    normalize_unicode,
    split_paragraphs,
    split_sentences,
    stable_hash,
)

CHUNKER_VERSION = "1.0"


class ChunkingError(ValueError):
    """Raised for an invalid chunking configuration."""


_KNOWN_HEADINGS = sorted(
    {
        "abstract",
        "introduction",
        "related work",
        "literature review",
        "background",
        "preliminaries",
        "problem formulation",
        "theory",
        "method",
        "methods",
        "methodology",
        "approach",
        "proposed method",
        "proposed approach",
        "materials and methods",
        "experiments",
        "experiment",
        "experimental setup",
        "evaluation",
        "results",
        "result",
        "experimental results",
        "analysis",
        "ablation study",
        "qualitative analysis",
        "discussion",
        "limitations",
        "threats to validity",
        "conclusion",
        "conclusions",
        "conclusions and future work",
        "future work",
        "acknowledgments",
        "acknowledgements",
        "acknowledgment",
        "acknowledgement",
        "author contributions",
        "reproducibility statement",
        "ethics statement",
        "references",
        "bibliography",
        "appendix",
        "appendices",
    },
    key=len,
    reverse=True,
)
_KNOWN_HEADING_RE = re.compile(
    r"^(?:" + "|".join(re.escape(item) for item in _KNOWN_HEADINGS) + r")\s*[:.]?$",
    re.IGNORECASE,
)
_INLINE_ABSTRACT_RE = re.compile(r"^abstract\s*[:.\u2014\u2013-]\s*(.+)$", re.IGNORECASE)
_NUMBERED_HEADING_RE = re.compile(
    r"^(?P<number>(?:\d+(?:\.\d+)*)|(?:[IVXLC]+))[.)]?\s+"
    r"(?P<title>[A-Z][^\n]{1,120})$"
)
_ALL_CAPS_RE = re.compile(r"^[A-Z][A-Z0-9 &,:/\-]{2,80}$")
_BAD_HEADING_STARTS = ("we ", "this ", "these ", "it ", "our results", "the results")


@dataclass(frozen=True)
class ChunkingConfig:
    target_tokens: int = 400
    overlap_tokens: int = 80
    # Back matter is usually citation noise for question answering.  Appendices
    # remain indexed unless the caller adds them explicitly.
    drop_sections: Tuple[str, ...] = (
        "references",
        "bibliography",
        "acknowledgments",
        "acknowledgements",
        "acknowledgment",
        "acknowledgement",
    )

    def __post_init__(self) -> None:
        if self.target_tokens < 16:
            raise ChunkingError("target_tokens must be at least 16")
        if self.overlap_tokens < 0:
            raise ChunkingError("overlap_tokens cannot be negative")
        if self.overlap_tokens >= self.target_tokens:
            raise ChunkingError("overlap_tokens must be smaller than target_tokens")
        normalized_drops = tuple(
            sorted({item.strip().lower() for item in self.drop_sections if item.strip()})
        )
        object.__setattr__(self, "drop_sections", normalized_drops)

    def signature(self) -> dict:
        return {
            "chunker_version": CHUNKER_VERSION,
            "target_tokens": self.target_tokens,
            "overlap_tokens": self.overlap_tokens,
            "drop_sections": list(self.drop_sections),
            "token_estimator": "chars_over_4_plus_cjk_chars",
        }


@dataclass(frozen=True)
class _Heading:
    title: str
    level: int
    base: str
    remainder: str = ""


@dataclass(frozen=True)
class _Unit:
    text: str
    page: int
    paragraph_id: int


@dataclass
class _SectionRecord:
    section: str
    section_path: str
    units: List[_Unit]


def _normalise_base(value: str) -> str:
    value = normalize_unicode(value).lower().strip()
    value = re.sub(r"\s+", " ", value)
    return value.strip(" .:")


def _strip_heading_title(value: str) -> str:
    value = re.sub(r"\s+", " ", value).strip()
    return value.strip().rstrip(".:")


def _looks_like_author_line(paragraph: str, authors: Sequence[str]) -> bool:
    """Recognise a title-page author line so it does not become a chunk."""

    if not authors:
        return False
    author_tokens = {
        token
        for author in authors
        for token in re.findall(r"[a-z0-9]+", author.lower())
    }
    paragraph_lower = re.sub(r"\s+", " ", paragraph.lower()).strip()
    paragraph_tokens = set(re.findall(r"[a-z0-9]+", paragraph_lower))
    if not author_tokens or not paragraph_tokens:
        return False
    connectors = {"and", "et", "al", "the", "of", "university", "department"}
    if paragraph_tokens.issubset(
        author_tokens | connectors | {str(n) for n in range(1, 21)}
    ):
        return True
    # PDF blocks often merge the author line with an affiliation line.  If the
    # block starts with the complete author sequence, the whole block is title
    # page furniture rather than body prose.
    for separator in (" and ", ", ", "; ", " & "):
        author_phrase = re.sub(r"\s+", " ", separator.join(authors).lower())
        if author_phrase and paragraph_lower.startswith(author_phrase):
            return True
    return False


def _extract_heading(paragraph: str) -> Optional[_Heading]:
    text = re.sub(r"\s+", " ", paragraph).strip()
    if not text:
        return None

    inline = _INLINE_ABSTRACT_RE.match(text)
    if inline:
        remainder = inline.group(1).strip()
        if remainder:
            return _Heading(title="Abstract", level=1, base="abstract", remainder=remainder)

    if len(text) > 180:
        return None

    known = _KNOWN_HEADING_RE.fullmatch(text)
    if known:
        cleaned = _strip_heading_title(text)
        return _Heading(title=cleaned, level=1, base=_normalise_base(cleaned))

    numbered = _NUMBERED_HEADING_RE.match(text)
    if numbered:
        number = numbered.group("number").upper() if numbered.group("number").isalpha() else numbered.group("number")
        title = _strip_heading_title(numbered.group("title"))
        words = title.split()
        lowered = title.lower()
        if (
            not title
            or len(words) > 14
            or len(title) > 120
            or title[-1] in ".?!;"
            or lowered.startswith(_BAD_HEADING_STARTS)
            or "=" in title
        ):
            return None
        level = number.count(".") + 1 if number[0].isdigit() else 1
        return _Heading(
            title=f"{number} {title}",
            level=level,
            base=_normalise_base(title),
        )

    if (
        _ALL_CAPS_RE.fullmatch(text)
        and text.upper() == text
        and 2 <= len(text.split()) <= 10
        and not any(character.isdigit() for character in text)
    ):
        cleaned = _strip_heading_title(text)
        return _Heading(title=cleaned, level=1, base=_normalise_base(cleaned))

    return None


def _render_units(units: Sequence[_Unit]) -> str:
    if not units:
        return ""
    parts: List[str] = [units[0].text]
    previous = units[0]
    for unit in units[1:]:
        separator = " " if unit.paragraph_id == previous.paragraph_id else "\n\n"
        parts.append(separator)
        parts.append(unit.text)
        previous = unit
    return "".join(parts).strip()


def _split_long_text(text: str, token_budget: int) -> List[str]:
    """Split one over-budget sentence into word groups under the budget."""

    words = text.split()
    if not words:
        return []
    pieces: List[str] = []
    current: List[str] = []
    for word in words:
        word_tokens = estimate_tokens(word)
        if word_tokens > token_budget:
            if current:
                pieces.append(" ".join(current))
                current = []
            # A pathologically long unbroken token (for example a URL).  Use a
            # conservative character window; CJK characters cost about one
            # token each, while Latin text is closer to four characters.
            has_cjk = bool(re.search(r"[\u3400-\u4dbf\u4e00-\u9fff]", word))
            step = max(1, token_budget if has_cjk else token_budget * 4)
            pieces.extend(word[index : index + step] for index in range(0, len(word), step))
            continue
        candidate = current + [word]
        if current and estimate_tokens(" ".join(candidate)) > token_budget:
            pieces.append(" ".join(current))
            current = [word]
        else:
            current.append(word)
    if current:
        pieces.append(" ".join(current))
    return [piece for piece in pieces if piece.strip()]


def _paragraph_units(
    paragraph: str,
    page: int,
    paragraph_id: int,
    target_tokens: int,
) -> List[_Unit]:
    units: List[_Unit] = []
    for sentence in split_sentences(paragraph):
        if estimate_tokens(sentence) <= target_tokens:
            units.append(_Unit(text=sentence, page=page, paragraph_id=paragraph_id))
        else:
            for piece in _split_long_text(sentence, target_tokens):
                units.append(_Unit(text=piece, page=page, paragraph_id=paragraph_id))
    return units


def _pack_units(units: Sequence[_Unit], target_tokens: int, overlap_tokens: int) -> List[List[_Unit]]:
    """Pack units with sentence-level overlap while guaranteeing progress."""

    if not units:
        return []
    packed: List[List[_Unit]] = []
    start = 0
    total = len(units)
    while start < total:
        selected: List[_Unit] = []
        end = start
        while end < total:
            candidate = selected + [units[end]]
            if selected and estimate_tokens(_render_units(candidate)) > target_tokens:
                break
            selected = candidate
            end += 1

        if not selected:  # Defensive fallback; units are pre-split to fit.
            selected = [units[start]]
            end = start + 1
        packed.append(selected)
        if end >= total:
            break

        # Keep a trailing suffix of complete sentences.  Progress is guaranteed
        # by never reusing the first unit of the current chunk.
        next_unit_tokens = estimate_tokens(units[end].text)
        overlap_cap = min(overlap_tokens, max(0, target_tokens - next_unit_tokens))
        chosen: List[_Unit] = []
        for unit in reversed(selected[1:]):
            candidate = [unit] + chosen
            if estimate_tokens(_render_units(candidate)) > overlap_cap:
                break
            chosen = candidate
        start = end - len(chosen)
    return packed


class SectionAwareChunker:
    """Split parsed papers into retrievable, citation-ready chunks.

    The splitter keeps the section hierarchy and page span of every passage.
    It avoids mixing two sections in one chunk, uses about 400 estimated tokens
    by default, and overlaps neighbouring chunks by about 80 tokens.
    """

    def __init__(self, config: Optional[ChunkingConfig] = None) -> None:
        self.config = config or ChunkingConfig()

    def chunk(self, document: ParsedDocument) -> List[Chunk]:
        drop_set = set(self.config.drop_sections)
        heading_stack: List[_Heading] = []
        records: List[_SectionRecord] = []
        current: Optional[_SectionRecord] = None
        dropping = False
        next_paragraph_id = 0

        def add_units(record: _SectionRecord, page: int, paragraph: str) -> None:
            nonlocal next_paragraph_id
            units = _paragraph_units(
                paragraph, page, next_paragraph_id, self.config.target_tokens
            )
            next_paragraph_id += 1
            record.units.extend(units)

        for page in document.pages:
            for paragraph in split_paragraphs(page.text):
                heading = _extract_heading(paragraph)
                if heading is not None:
                    while heading_stack and heading_stack[-1].level >= heading.level:
                        heading_stack.pop()
                    heading_stack.append(heading)
                    dropping = any(h.base in drop_set for h in heading_stack)
                    if dropping:
                        current = None
                    else:
                        path = " > ".join(item.title for item in heading_stack)
                        current = _SectionRecord(
                            section=heading.title,
                            section_path=path,
                            units=[],
                        )
                        records.append(current)
                        if heading.remainder:
                            add_units(current, page.number, heading.remainder)
                    continue

                if dropping:
                    continue

                # The title paragraph is stored separately; do not index it as
                # body prose before the first section heading.
                if not heading_stack and paragraph.strip().lower() == document.title.strip().lower():
                    continue
                if not heading_stack and _looks_like_author_line(paragraph, document.authors):
                    continue
                # Title pages often contain short affiliation, date, and contact
                # lines.  Suppress those as standalone chunks, but keep a long
                # headingless preamble (which may be an abstract).
                if not heading_stack and len(paragraph.split()) < 12:
                    continue

                if current is None:
                    current = _SectionRecord(
                        section="Front Matter",
                        section_path="Front Matter",
                        units=[],
                    )
                    records.append(current)
                add_units(current, page.number, paragraph)

        chunks: List[Chunk] = []
        chunk_index = 0
        for record in records:
            if not record.units:
                continue
            for packed in _pack_units(
                record.units,
                self.config.target_tokens,
                self.config.overlap_tokens,
            ):
                text = _render_units(packed)
                if not text:
                    continue
                token_count = estimate_tokens(text)
                pages = [unit.page for unit in packed]
                chunk = Chunk(
                    chunk_id=stable_hash(
                        document.document_id,
                        chunk_index,
                        record.section_path,
                        text,
                    )[:20],
                    document_id=document.document_id,
                    source_path=document.source_path,
                    title=document.title,
                    authors=tuple(document.authors),
                    year=document.year,
                    section=record.section,
                    section_path=record.section_path,
                    page_start=min(pages),
                    page_end=max(pages),
                    chunk_index=chunk_index,
                    text=text,
                    token_count=token_count,
                )
                chunks.append(chunk)
                chunk_index += 1
        return chunks

    def replace_config(self, **changes: object) -> "SectionAwareChunker":
        return SectionAwareChunker(replace(self.config, **changes))
