"""Render retrieval results as source-labelled context for an LLM prompt."""

from __future__ import annotations

from typing import List, Optional, Sequence

from .models import SearchHit

_SEPARATOR = "\n\n" + "-" * 72 + "\n\n"


def format_context(
    hits: Sequence[SearchHit],
    *,
    max_chars: Optional[int] = None,
) -> str:
    """Create numbered, citation-ready context blocks.

    Labels such as ``[S1]`` are intended to be preserved by the generation
    module so that answer citations can be traced back to a paper, section, and
    page range.  Passages are separated by a rule to help instruction-tuned
    models tell sources apart.
    """

    if not hits:
        return ""
    if max_chars is not None and max_chars <= 0:
        raise ValueError("max_chars must be positive when provided")

    blocks: List[str] = []
    for index, hit in enumerate(hits, start=1):
        chunk = hit.chunk
        authors = ", ".join(chunk.authors) if chunk.authors else "Unknown"
        year = str(chunk.year) if chunk.year else "Unknown"
        pages = (
            f"p. {chunk.page_start}"
            if chunk.page_start == chunk.page_end
            else f"pp. {chunk.page_start}-{chunk.page_end}"
        )
        blocks.append(
            "\n".join(
                [
                    f"[S{index}] {chunk.title}",
                    f"Authors: {authors}",
                    f"Year: {year}",
                    f"Section: {chunk.section_path or chunk.section}",
                    f"Pages: {pages}",
                    f"Document ID: {chunk.document_id}",
                    f"Source file: {chunk.source_path}",
                    "",
                    chunk.text,
                ]
            )
        )

    if max_chars is None:
        return _SEPARATOR.join(blocks)

    selected: List[str] = []
    used = 0
    for block in blocks:
        extra = len(block) + (len(_SEPARATOR) if selected else 0)
        if used + extra > max_chars:
            if not selected:
                cutoff = max(1, max_chars - 20)
                selected.append(block[:cutoff].rstrip() + "\n[...truncated]")
            break
        selected.append(block)
        used += extra
    return _SEPARATOR.join(selected)
