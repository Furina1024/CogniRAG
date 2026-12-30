from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Mapping


@dataclass(frozen=True)
class Evidence:
    """A passage from a selected PDF, with 1-based physical page numbers."""

    doc_id: str
    chunk_id: str
    text: str
    page_start: int
    page_end: int | None = None
    title: str = ""

    def __post_init__(self) -> None:
        for value in (self.doc_id, self.chunk_id, self.text):
            if not isinstance(value, str) or not value.strip():
                raise ValueError("Evidence requires a nonempty doc_id, chunk_id, and text.")
        end = self.page_start if self.page_end is None else self.page_end
        if type(self.page_start) is not int or type(end) is not int:
            raise ValueError("Evidence pages must be integers.")
        if not 1 <= self.page_start <= end:
            raise ValueError("Evidence pages must be positive and in order.")
        if not isinstance(self.title, str):
            raise ValueError("Evidence title must be a string.")
        object.__setattr__(self, "page_end", end)

    @classmethod
    def from_mapping(cls, data: Mapping[str, Any]) -> Evidence:
        """Accept the project's starter fixtures and a normalized page-range shape."""
        return cls(
            doc_id=data["doc_id"],
            chunk_id=data["chunk_id"],
            text=data["text"],
            page_start=data.get("page_start", data.get("page")),
            page_end=data.get("page_end"),
            title=data.get("title", ""),
        )

    def find_quote(self, quote: str) -> str | None:
        """Recover the exact source substring, allowing only whitespace differences."""
        words = quote.split()
        if not words:
            return None
        pattern = r"\s+".join(re.escape(word) for word in words)
        match = re.search(pattern, self.text)
        return match.group() if match else None
