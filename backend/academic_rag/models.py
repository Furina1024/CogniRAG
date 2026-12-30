"""Shared data contracts for the retrieval core.

Keeping these objects small and serialisable makes it easy for the generation
module of the project to consume retrieval results without depending on FAISS,
PyMuPDF, or any model-specific code.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple


@dataclass(frozen=True)
class ParsedPage:
    """One PDF page after text extraction and basic cleanup."""

    number: int
    text: str


@dataclass(frozen=True)
class ParsedDocument:
    """A parsed academic paper."""

    document_id: str
    source_path: str
    title: str
    authors: Tuple[str, ...]
    year: Optional[int]
    sha256: str
    pages: Tuple[ParsedPage, ...]
    metadata: Dict[str, Any] = field(default_factory=dict)

    @property
    def page_count(self) -> int:
        return len(self.pages)

    @property
    def full_text(self) -> str:
        return "\n\n".join(page.text for page in self.pages)


@dataclass(frozen=True)
class Chunk:
    """A retrievable passage with citation and section metadata."""

    chunk_id: str
    document_id: str
    source_path: str
    title: str
    authors: Tuple[str, ...]
    year: Optional[int]
    section: str
    section_path: str
    page_start: int
    page_end: int
    chunk_index: int
    text: str
    token_count: int

    @property
    def embedding_text(self) -> str:
        """Text with a light contextual header used for embedding and BM25.

        Retrieval still returns ``text`` (the body) so that citations remain
        clean.  The header helps a chunk such as "For example, ..." stay tied
        to its paper and section during vector search.
        """

        header_parts = [f"Title: {self.title}"]
        if self.section_path:
            header_parts.append(f"Section: {self.section_path}")
        return "\n".join(header_parts) + "\n\n" + self.text

    @property
    def citation_label(self) -> str:
        year = f" ({self.year})" if self.year else ""
        return f"{self.title}{year}"

    def to_dict(self) -> Dict[str, Any]:
        return {
            "chunk_id": self.chunk_id,
            "document_id": self.document_id,
            "source_path": self.source_path,
            "title": self.title,
            "authors": list(self.authors),
            "year": self.year,
            "section": self.section,
            "section_path": self.section_path,
            "page_start": self.page_start,
            "page_end": self.page_end,
            "chunk_index": self.chunk_index,
            "text": self.text,
            "token_count": self.token_count,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "Chunk":
        return cls(
            chunk_id=str(data["chunk_id"]),
            document_id=str(data["document_id"]),
            source_path=str(data.get("source_path", "")),
            title=str(data.get("title", "")),
            authors=tuple(data.get("authors") or ()),
            year=data.get("year"),
            section=str(data.get("section", "")),
            section_path=str(data.get("section_path", "")),
            page_start=int(data.get("page_start", 0)),
            page_end=int(data.get("page_end", 0)),
            chunk_index=int(data.get("chunk_index", 0)),
            text=str(data.get("text", "")),
            token_count=int(data.get("token_count", 0)),
        )


@dataclass(frozen=True)
class SearchHit:
    """A chunk plus all scores that contributed to its final ranking.

    ``score`` is always the final score used for ordering.  The component
    scores make retrieval decisions inspectable in the CLI and report.
    """

    chunk: Chunk
    score: float
    dense_score: Optional[float] = None
    lexical_score: Optional[float] = None
    fused_score: Optional[float] = None
    rerank_score: Optional[float] = None

    def to_dict(self, include_text: bool = True) -> Dict[str, Any]:
        result: Dict[str, Any] = {
            "chunk_id": self.chunk.chunk_id,
            "document_id": self.chunk.document_id,
            "title": self.chunk.title,
            "authors": list(self.chunk.authors),
            "year": self.chunk.year,
            "section": self.chunk.section,
            "section_path": self.chunk.section_path,
            "page_start": self.chunk.page_start,
            "page_end": self.chunk.page_end,
            "source_path": self.chunk.source_path,
            "score": self.score,
            "dense_score": self.dense_score,
            "lexical_score": self.lexical_score,
            "fused_score": self.fused_score,
            "rerank_score": self.rerank_score,
        }
        if include_text:
            result["text"] = self.chunk.text
        return result
