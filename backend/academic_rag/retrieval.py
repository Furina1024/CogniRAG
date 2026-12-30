"""Hybrid dense + lexical retrieval with reciprocal-rank fusion."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Set

from .embeddings import Embedder
from .lexical import BM25Index
from .models import Chunk, SearchHit
from .reranking import Reranker
from .text_utils import collapse_whitespace, normalize_unicode
from .vector_store import FaissVectorStore

_SUPPORTED_FILTERS = {"document_id", "year", "section", "source_path"}


@dataclass(frozen=True)
class RetrievalConfig:
    top_k: int = 8
    candidate_k: int = 32
    dense_weight: float = 1.0
    lexical_weight: float = 1.0
    rrf_k: int = 60
    use_reranker: bool = True

    def __post_init__(self) -> None:
        if self.top_k <= 0:
            raise ValueError("top_k must be positive")
        if self.candidate_k < self.top_k:
            raise ValueError("candidate_k must be at least top_k")
        if self.dense_weight < 0 or self.lexical_weight < 0:
            raise ValueError("retrieval weights cannot be negative")
        if self.dense_weight == 0 and self.lexical_weight == 0:
            raise ValueError("at least one retrieval weight must be positive")
        if self.rrf_k <= 0:
            raise ValueError("rrf_k must be positive")


def _as_values(value: Any) -> List[Any]:
    if isinstance(value, (str, int, float)):
        return [value]
    if value is None:
        return []
    try:
        return list(value)
    except TypeError:
        return [value]


def build_filter_predicate(
    filters: Optional[Mapping[str, Any]],
) -> Optional[Callable[[Chunk], bool]]:
    """Build a metadata predicate from an AND-combined filter mapping.

    Supported keys are ``document_id``, ``year``, ``section``, and
    ``source_path``.  ``section`` is a case-insensitive substring match against
    the full section path, which is convenient at the CLI.  Other fields use
    exact membership; values may be single scalars or collections.
    """

    if not filters:
        return None
    conditions: List[tuple[str, Any]] = []
    for key, value in filters.items():
        if key not in _SUPPORTED_FILTERS:
            raise ValueError(
                f"Unsupported filter '{key}'. Supported filters: "
                f"{', '.join(sorted(_SUPPORTED_FILTERS))}"
            )
        values = _as_values(value)
        if not values:
            continue
        conditions.append((key, values))
    if not conditions:
        return None

    def predicate(chunk: Chunk) -> bool:
        for key, values in conditions:
            if key == "document_id":
                if chunk.document_id not in values:
                    return False
            elif key == "year":
                if chunk.year not in values:
                    return False
            elif key == "section":
                section_path = chunk.section_path.lower()
                if not any(str(value).lower() in section_path for value in values):
                    return False
            elif key == "source_path":
                if chunk.source_path not in values:
                    return False
        return True

    return predicate


class HybridRetriever:
    """Fuse dense and BM25 candidates with weighted reciprocal-rank fusion.

    RRF uses ranks rather than raw scores, so a cosine similarity and a BM25
    score do not need to share a scale.  The fused list is then optionally
    passed to a cross-encoder for a second-stage relevance judgement.
    """

    def __init__(
        self,
        embedder: Embedder,
        store: FaissVectorStore,
        *,
        reranker: Optional[Reranker] = None,
        config: Optional[RetrievalConfig] = None,
    ) -> None:
        if store.count != len(store.chunks):
            raise ValueError("Vector store metadata is not aligned")
        self.embedder = embedder
        self.store = store
        self.chunks: List[Chunk] = list(store.chunks)
        self.reranker = reranker
        self.config = config or RetrievalConfig()
        self.bm25 = BM25Index(self.chunks)

    def retrieve(
        self,
        query: str,
        *,
        top_k: Optional[int] = None,
        candidate_k: Optional[int] = None,
        filters: Optional[Mapping[str, Any]] = None,
        rerank: Optional[bool] = None,
    ) -> List[SearchHit]:
        clean_query = collapse_whitespace(normalize_unicode(query))
        if not clean_query:
            raise ValueError("Query must not be empty")

        final_k = self.config.top_k if top_k is None else int(top_k)
        if final_k <= 0:
            raise ValueError("top_k must be positive")
        pool_k = self.config.candidate_k if candidate_k is None else int(candidate_k)
        pool_k = max(pool_k, final_k)
        predicate = build_filter_predicate(filters)
        if not self.chunks:
            return []

        query_vector = self.embedder.embed_query(clean_query)

        dense_candidates = (
            self.store.search(query_vector, k=pool_k, predicate=predicate)
            if self.config.dense_weight > 0
            else []
        )
        lexical_candidates = (
            self.bm25.search(clean_query, k=pool_k, predicate=predicate)
            if self.config.lexical_weight > 0
            else []
        )

        fused_scores: Dict[str, float] = defaultdict(float)
        dense_scores: Dict[str, float] = {}
        lexical_scores: Dict[str, float] = {}
        chunks_by_id: Dict[str, Chunk] = {}

        for rank, (chunk, score) in enumerate(dense_candidates, start=1):
            chunks_by_id[chunk.chunk_id] = chunk
            dense_scores[chunk.chunk_id] = float(score)
            fused_scores[chunk.chunk_id] += self.config.dense_weight / (
                self.config.rrf_k + rank
            )
        for rank, (chunk, score) in enumerate(lexical_candidates, start=1):
            chunks_by_id[chunk.chunk_id] = chunk
            lexical_scores[chunk.chunk_id] = float(score)
            fused_scores[chunk.chunk_id] += self.config.lexical_weight / (
                self.config.rrf_k + rank
            )

        if not chunks_by_id:
            return []

        ordered_ids = sorted(
            chunks_by_id,
            key=lambda chunk_id: (-fused_scores[chunk_id], chunk_id),
        )[:pool_k]
        candidates = [
            SearchHit(
                chunk=chunks_by_id[chunk_id],
                score=float(fused_scores[chunk_id]),
                dense_score=dense_scores.get(chunk_id),
                lexical_score=lexical_scores.get(chunk_id),
                fused_score=float(fused_scores[chunk_id]),
            )
            for chunk_id in ordered_ids
        ]

        should_rerank = self.config.use_reranker if rerank is None else rerank
        if should_rerank and self.reranker is not None:
            return self.reranker.rerank(clean_query, candidates, final_k)
        return candidates[:final_k]
