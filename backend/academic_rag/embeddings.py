"""Pluggable embedding models.

Production uses SentenceTransformers with a BGE model; a deterministic hashing
embedder keeps the test-suite and offline smoke tests fast and dependency-light.
Both return L2-normalised float32 vectors for cosine similarity search.
"""

from __future__ import annotations

import hashlib
import math
import re
from abc import ABC, abstractmethod
from collections import Counter
from typing import Optional, Sequence

import numpy as np

from .text_utils import normalize_unicode

DEFAULT_EMBEDDING_MODEL = "BAAI/bge-small-en-v1.5"


class EmbeddingError(RuntimeError):
    """Raised when an embedding backend cannot be loaded or encode text."""


class Embedder(ABC):
    """Interface consumed by ingestion and retrieval."""

    model_name: str

    @property
    @abstractmethod
    def dimension(self) -> int:
        raise NotImplementedError

    @abstractmethod
    def embed_documents(self, texts: Sequence[str]) -> np.ndarray:
        raise NotImplementedError

    @abstractmethod
    def embed_query(self, text: str) -> np.ndarray:
        raise NotImplementedError


def _default_prefixes(model_name: str) -> tuple[str, str]:
    """Return recommended (query prefix, passage prefix) for known families."""

    lowered = model_name.lower()
    if "e5" in lowered:
        return "query: ", "passage: "
    if "bge" in lowered and "reranker" not in lowered:
        return "Represent this sentence for searching relevant passages: ", ""
    return "", ""


class SentenceTransformerEmbedder(Embedder):
    """Local sentence-transformers embedder, loaded lazily on first use."""

    def __init__(
        self,
        model_name: str = DEFAULT_EMBEDDING_MODEL,
        *,
        device: Optional[str] = None,
        batch_size: int = 32,
        query_prefix: Optional[str] = None,
        passage_prefix: Optional[str] = None,
        show_progress_bar: bool = False,
    ) -> None:
        self.model_name = model_name
        self.device = device
        self.batch_size = max(1, int(batch_size))
        self.show_progress_bar = show_progress_bar
        default_query, default_passage = _default_prefixes(model_name)
        self.query_prefix = default_query if query_prefix is None else query_prefix
        self.passage_prefix = default_passage if passage_prefix is None else passage_prefix
        self._model = None
        self._dimension: Optional[int] = None

    def _load(self):
        if self._model is not None:
            return self._model
        try:
            from sentence_transformers import SentenceTransformer
        except Exception as exc:  # Import can fail on missing or mismatched torch.
            raise EmbeddingError(
                "The sentence-transformers embedding backend is unavailable. "
                "Install requirements.txt in a clean Python environment. "
                f"Original error: {exc}"
            ) from exc
        try:
            self._model = SentenceTransformer(self.model_name, device=self.device)
            self._dimension = int(self._model.get_sentence_embedding_dimension())
        except Exception as exc:
            raise EmbeddingError(
                f"Could not load embedding model '{self.model_name}'. "
                f"It may need to be downloaded once or the model name may be wrong. {exc}"
            ) from exc
        return self._model

    @property
    def dimension(self) -> int:
        if self._dimension is None:
            self._load()
        assert self._dimension is not None
        return self._dimension

    def _encode(self, texts: Sequence[str], prefix: str) -> np.ndarray:
        if not texts:
            return np.empty((0, self.dimension), dtype=np.float32)
        model = self._load()
        prepared = [prefix + text for text in texts]
        try:
            vectors = model.encode(
                prepared,
                batch_size=self.batch_size,
                show_progress_bar=self.show_progress_bar,
                convert_to_numpy=True,
                normalize_embeddings=True,
            )
        except Exception as exc:
            raise EmbeddingError(f"Embedding failed: {exc}") from exc
        array = np.asarray(vectors, dtype=np.float32)
        if array.ndim == 1:
            array = array.reshape(1, -1)
        if array.shape[1] != self.dimension:
            raise EmbeddingError(
                f"Embedding dimension mismatch: expected {self.dimension}, got {array.shape[1]}"
            )
        return np.ascontiguousarray(array, dtype=np.float32)

    def embed_documents(self, texts: Sequence[str]) -> np.ndarray:
        return self._encode(list(texts), self.passage_prefix)

    def embed_query(self, text: str) -> np.ndarray:
        return self._encode([text], self.query_prefix)[0]


class HashingEmbedder(Embedder):
    """Deterministic, offline feature-hashing embedder for tests and demos.

    It is *not* a semantic replacement for a transformer.  It combines word,
    word-bigram, and character-ngram features so smoke tests can still exercise
    vector search without downloading a model.
    """

    def __init__(self, dimension: int = 512) -> None:
        if dimension < 16:
            raise ValueError("HashingEmbedder dimension must be at least 16")
        self._dimension = int(dimension)
        self.model_name = f"hashing-ngrams-{self._dimension}"

    @property
    def dimension(self) -> int:
        return self._dimension

    @staticmethod
    def _features(text: str) -> Counter[str]:
        lowered = normalize_unicode(text).lower()
        words = re.findall(r"[a-z0-9]+|[\u3400-\u4dbf\u4e00-\u9fff]", lowered)
        features: Counter[str] = Counter()
        for word in words:
            features[f"w:{word}"] += 1.0
            if len(word) >= 3 and word.isascii():
                marked = f"<{word}>"
                for width in (3, 4):
                    for index in range(0, max(0, len(marked) - width + 1)):
                        features[f"c{width}:{marked[index:index + width]}"] += 0.35
        for left, right in zip(words, words[1:]):
            features[f"b:{left}_{right}"] += 0.6
        return features

    def _encode_one(self, text: str) -> np.ndarray:
        vector = np.zeros(self.dimension, dtype=np.float32)
        features = self._features(text)
        for feature, count in features.items():
            digest = hashlib.blake2b(feature.encode("utf-8"), digest_size=8).digest()
            bucket = int.from_bytes(digest[:4], "little") % self.dimension
            sign = 1.0 if (digest[4] & 1) == 0 else -1.0
            vector[bucket] += sign * (1.0 + math.log(count))
        norm = float(np.linalg.norm(vector))
        if norm > 0:
            vector /= norm
        return vector

    def embed_documents(self, texts: Sequence[str]) -> np.ndarray:
        if not texts:
            return np.empty((0, self.dimension), dtype=np.float32)
        return np.ascontiguousarray(
            np.vstack([self._encode_one(text) for text in texts]), dtype=np.float32
        )

    def embed_query(self, text: str) -> np.ndarray:
        return self._encode_one(text)


def create_embedder(
    backend: str = "sentence-transformers",
    model_name: str = DEFAULT_EMBEDDING_MODEL,
    device: Optional[str] = None,
) -> Embedder:
    """Factory used by the CLI.  Accepted backends: hashing, sentence-transformers."""

    normalised = backend.strip().lower()
    if normalised in {"hashing", "hash", "offline"}:
        return HashingEmbedder()
    if normalised in {"sentence-transformers", "sentence_transformers", "st", "hf"}:
        return SentenceTransformerEmbedder(model_name=model_name, device=device)
    raise ValueError(f"Unknown embedding backend: {backend}")
