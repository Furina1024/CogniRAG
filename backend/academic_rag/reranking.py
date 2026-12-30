"""Second-stage rerankers for the top hybrid-retrieval candidates."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import replace
from typing import List, Optional, Sequence

from .models import SearchHit
from .text_utils import term_tokens

DEFAULT_RERANKER_MODEL = "cross-encoder/ms-marco-MiniLM-L-6-v2"


class RerankerError(RuntimeError):
    """Raised when a reranker model cannot be loaded or scored."""


class Reranker(ABC):
    """Re-score a candidate list.  Higher scores must rank earlier."""

    @abstractmethod
    def rerank(self, query: str, hits: Sequence[SearchHit], top_k: int) -> List[SearchHit]:
        raise NotImplementedError


class CrossEncoderReranker(Reranker):
    """Joint query-passage reranking with a local sentence-transformers model.

    The model is loaded lazily on first use.  The default cross-encoder is a
    small MS MARCO model (roughly 90 MB) that is practical on a laptop CPU; it
    can be replaced with a stronger model through the command line.
    """

    def __init__(
        self,
        model_name: str = DEFAULT_RERANKER_MODEL,
        *,
        device: Optional[str] = None,
        batch_size: int = 16,
        show_progress_bar: bool = False,
    ) -> None:
        self.model_name = model_name
        self.device = device
        self.batch_size = max(1, int(batch_size))
        self.show_progress_bar = show_progress_bar
        self._model = None

    def _load(self):
        if self._model is not None:
            return self._model
        try:
            from sentence_transformers import CrossEncoder
        except Exception as exc:  # Import can fail on missing or mismatched torch.
            raise RerankerError(
                "The cross-encoder backend is unavailable. Install requirements.txt "
                f"in a clean Python environment. Original error: {exc}"
            ) from exc
        try:
            self._model = CrossEncoder(self.model_name, device=self.device)
        except Exception as exc:
            raise RerankerError(
                f"Could not load reranker model '{self.model_name}'. It may need to be "
                f"downloaded once or the model name may be wrong. {exc}"
            ) from exc
        return self._model

    def rerank(self, query: str, hits: Sequence[SearchHit], top_k: int) -> List[SearchHit]:
        candidates = list(hits)
        if not candidates or top_k <= 0:
            return []
        model = self._load()
        pairs = [(query, hit.chunk.embedding_text) for hit in candidates]
        try:
            scores = model.predict(
                pairs,
                batch_size=self.batch_size,
                show_progress_bar=self.show_progress_bar,
                convert_to_numpy=True,
            )
        except Exception as exc:
            raise RerankerError(f"Reranker inference failed: {exc}") from exc

        import numpy as np

        score_array = np.asarray(scores, dtype=float)
        if score_array.ndim == 2:
            score_array = score_array[:, -1]
        score_array = score_array.reshape(-1)
        if len(score_array) != len(candidates):
            raise RerankerError(
                f"Reranker returned {len(score_array)} scores for {len(candidates)} candidates"
            )
        positions = sorted(
            range(len(candidates)),
            key=lambda index: (-score_array[index], index),
        )[: min(top_k, len(candidates))]
        return [
            replace(
                candidates[index],
                score=float(score_array[index]),
                rerank_score=float(score_array[index]),
            )
            for index in positions
        ]


class LexicalOverlapReranker(Reranker):
    """A transparent lexical baseline used for offline tests and demos.

    It measures how much of the query's vocabulary is covered by a passage and
    how concentrated that overlap is.  It is intentionally simple and is not a
    substitute for the cross-encoder in production.
    """

    def rerank(self, query: str, hits: Sequence[SearchHit], top_k: int) -> List[SearchHit]:
        candidates = list(hits)
        if not candidates or top_k <= 0:
            return []
        query_terms = set(term_tokens(query))
        if not query_terms:
            return [
                replace(hit, score=hit.score, rerank_score=hit.score)
                for hit in candidates[:top_k]
            ]
        scored = []
        for index, hit in enumerate(candidates):
            document_terms = set(term_tokens(hit.chunk.embedding_text))
            intersection = len(query_terms.intersection(document_terms))
            coverage = intersection / len(query_terms)
            union = len(query_terms.union(document_terms))
            jaccard = intersection / union if union else 0.0
            score = 0.8 * coverage + 0.2 * jaccard
            scored.append((score, index, hit))
        scored.sort(key=lambda item: (-item[0], item[1]))
        return [
            replace(hit, score=float(score), rerank_score=float(score))
            for score, _, hit in scored[:top_k]
        ]
