"""Dependency-free Okapi BM25 index for hybrid retrieval."""

from __future__ import annotations

import math
from collections import Counter, defaultdict
from typing import Callable, Dict, List, Optional, Sequence, Tuple

from .models import Chunk
from .text_utils import term_tokens


class BM25Index:
    """BM25 over the same contextual text that is fed to the embedder.

    The corpus is a personal library, typically thousands of chunks, so an
    in-memory inverted index rebuilt from chunk metadata at start-up is simple
    and fast enough.  Keeping it separate from FAISS avoids coupling lexical
    matching to vector persistence.
    """

    def __init__(
        self,
        chunks: Sequence[Chunk],
        *,
        k1: float = 1.5,
        b: float = 0.75,
    ) -> None:
        self.chunks: List[Chunk] = list(chunks)
        self.k1 = float(k1)
        self.b = float(b)
        self._term_frequencies: List[Counter[str]] = []
        self._lengths: List[int] = []
        self._document_frequency: Counter[str] = Counter()
        self._idf: Dict[str, float] = {}
        self._average_length = 0.0
        self._build()

    def _build(self) -> None:
        if not self.chunks:
            return
        for chunk in self.chunks:
            counts = Counter(term_tokens(chunk.embedding_text))
            self._term_frequencies.append(counts)
            self._lengths.append(sum(counts.values()))
            self._document_frequency.update(counts.keys())
        total_length = sum(self._lengths)
        self._average_length = total_length / max(1, len(self._lengths))
        corpus_size = len(self.chunks)
        for term, frequency in self._document_frequency.items():
            # BM25's non-negative IDF variant.
            self._idf[term] = math.log(
                1.0 + (corpus_size - frequency + 0.5) / (frequency + 0.5)
            )

    def search(
        self,
        query: str,
        k: int = 10,
        predicate: Optional[Callable[[Chunk], bool]] = None,
    ) -> List[Tuple[Chunk, float]]:
        if k <= 0 or not self.chunks or self._average_length <= 0:
            return []
        query_counts = Counter(term_tokens(query))
        if not query_counts:
            return []

        scored: List[Tuple[int, float]] = []
        for index, term_frequencies in enumerate(self._term_frequencies):
            if predicate is not None and not predicate(self.chunks[index]):
                continue
            document_length = self._lengths[index]
            score = 0.0
            for term, query_frequency in query_counts.items():
                inverse_document_frequency = self._idf.get(term)
                if inverse_document_frequency is None:
                    continue
                term_frequency = term_frequencies.get(term, 0)
                if not term_frequency:
                    continue
                denominator = term_frequency + self.k1 * (
                    1.0 - self.b + self.b * document_length / self._average_length
                )
                score += (
                    inverse_document_frequency
                    * query_frequency
                    * term_frequency
                    * (self.k1 + 1.0)
                    / denominator
                )
            if score > 0.0:
                scored.append((index, score))

        scored.sort(key=lambda item: (-item[1], self.chunks[item[0]].chunk_id))
        return [
            (self.chunks[index], float(score)) for index, score in scored[:k]
        ]
