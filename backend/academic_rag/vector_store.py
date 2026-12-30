"""Persistent FAISS vector store for chunk vectors and metadata."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Tuple

import numpy as np

from .models import Chunk
from .text_utils import utc_now

try:
    import faiss  # type: ignore
except ImportError:  # pragma: no cover
    faiss = None


INDEX_FILENAME = "faiss.index"
CHUNKS_FILENAME = "chunks.jsonl"
MANIFEST_FILENAME = "manifest.json"
SCHEMA_VERSION = 1


class VectorStoreError(RuntimeError):
    """Raised for persistence or validation failures."""


class IndexCompatibilityError(VectorStoreError):
    """Raised when an index does not match the requested embedder."""


def _require_faiss() -> None:
    if faiss is None:
        raise VectorStoreError(
            "faiss-cpu is required for the vector store. Install it with "
            "'pip install faiss-cpu'."
        )


def _atomic_write_text(path: Path, text: str) -> None:
    tmp_path = path.with_name(path.name + ".tmp")
    with tmp_path.open("w", encoding="utf-8", newline="\n") as handle:
        handle.write(text)
    os.replace(tmp_path, path)


def _chunk_from_line(line: str) -> Chunk:
    try:
        data = json.loads(line)
    except json.JSONDecodeError as exc:
        raise VectorStoreError(f"Malformed metadata line in {CHUNKS_FILENAME}: {exc}") from exc
    return Chunk.from_dict(data)


class FaissVectorStore:
    """A small, transparent wrapper around ``faiss.IndexFlatIP``.

    Vectors are L2-normalised before insertion and before querying, so inner
    product equals cosine similarity.  An external metadata file keeps vectors
    and chunks aligned by position; this avoids relying on FAISS's optional ID
    mapping and makes the on-disk format easy to inspect.
    """

    def __init__(
        self,
        index_dir: Path,
        *,
        dimension: int,
        embedding_model: str,
        index: Any,
        chunks: Optional[Sequence[Chunk]] = None,
        metadata: Optional[Dict[str, Any]] = None,
        created_at: Optional[str] = None,
    ) -> None:
        _require_faiss()
        if dimension <= 0:
            raise VectorStoreError("Embedding dimension must be positive")
        if not embedding_model:
            raise VectorStoreError("embedding_model must not be empty")
        self.index_dir = Path(index_dir)
        self.dimension = int(dimension)
        self.embedding_model = embedding_model
        self.index = index
        self.chunks: List[Chunk] = list(chunks or [])
        self.metadata: Dict[str, Any] = dict(metadata or {})
        self.created_at = created_at or utc_now()
        self._validate_alignment()

    def _validate_alignment(self) -> None:
        if int(self.index.d) != self.dimension:
            raise VectorStoreError(
                f"FAISS index dimension {self.index.d} does not match manifest {self.dimension}"
            )
        if int(self.index.ntotal) != len(self.chunks):
            raise VectorStoreError(
                f"FAISS contains {self.index.ntotal} vectors but metadata has {len(self.chunks)} chunks"
            )
        ids = [chunk.chunk_id for chunk in self.chunks]
        if len(ids) != len(set(ids)):
            raise VectorStoreError("Duplicate chunk IDs found in metadata")

    @property
    def count(self) -> int:
        return len(self.chunks)

    @classmethod
    def create(
        cls,
        index_dir: str | Path,
        *,
        dimension: int,
        embedding_model: str,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> "FaissVectorStore":
        _require_faiss()
        directory = Path(index_dir)
        if (directory / MANIFEST_FILENAME).exists():
            raise VectorStoreError(
                f"A vector index already exists at {directory}. Load it or choose a new directory."
            )
        directory.mkdir(parents=True, exist_ok=True)
        index = faiss.IndexFlatIP(int(dimension))
        return cls(
            directory,
            dimension=dimension,
            embedding_model=embedding_model,
            index=index,
            chunks=[],
            metadata=metadata,
        )

    @classmethod
    def load(
        cls,
        index_dir: str | Path,
        *,
        embedding_model: Optional[str] = None,
        dimension: Optional[int] = None,
    ) -> "FaissVectorStore":
        _require_faiss()
        directory = Path(index_dir)
        manifest_path = directory / MANIFEST_FILENAME
        chunks_path = directory / CHUNKS_FILENAME
        index_path = directory / INDEX_FILENAME
        if not manifest_path.exists():
            raise FileNotFoundError(
                f"No vector index found at {directory}. Build one with the 'ingest' command first."
            )
        if not chunks_path.exists() or not index_path.exists():
            raise VectorStoreError(
                f"Vector index at {directory} is incomplete. Rebuild it with the 'ingest' command."
            )

        with manifest_path.open("r", encoding="utf-8") as handle:
            manifest = json.load(handle)
        schema_version = manifest.get("schema_version")
        if schema_version != SCHEMA_VERSION:
            raise VectorStoreError(
                f"Unsupported index schema version {schema_version!r}; expected {SCHEMA_VERSION}."
            )

        stored_dimension = int(manifest.get("dimension", 0))
        stored_model = str(manifest.get("embedding_model", ""))
        if embedding_model is not None and embedding_model != stored_model:
            raise IndexCompatibilityError(
                "Embedding model mismatch: the index was built with "
                f"'{stored_model}', but the current embedder is '{embedding_model}'. "
                "Use the original embedding backend/model to query this index, or rebuild it."
            )
        if dimension is not None and int(dimension) != stored_dimension:
            raise IndexCompatibilityError(
                f"Embedding dimension mismatch: index has {stored_dimension}, current embedder has {dimension}."
            )

        chunks: List[Chunk] = []
        with chunks_path.open("r", encoding="utf-8") as handle:
            for line_number, line in enumerate(handle, start=1):
                line = line.strip()
                if not line:
                    continue
                try:
                    chunks.append(_chunk_from_line(line))
                except VectorStoreError as exc:
                    raise VectorStoreError(f"Error on metadata line {line_number}: {exc}") from exc

        expected_count = manifest.get("chunk_count")
        if expected_count is not None and int(expected_count) != len(chunks):
            raise VectorStoreError(
                f"Manifest reports {expected_count} chunks but metadata contains {len(chunks)}."
            )
        index = faiss.read_index(str(index_path))
        if int(index.d) != stored_dimension:
            raise VectorStoreError(
                f"FAISS index dimension {index.d} does not match manifest {stored_dimension}."
            )
        if int(index.ntotal) != len(chunks):
            raise VectorStoreError(
                f"FAISS contains {index.ntotal} vectors but metadata contains {len(chunks)} chunks."
            )

        return cls(
            directory,
            dimension=stored_dimension,
            embedding_model=stored_model,
            index=index,
            chunks=chunks,
            metadata=dict(manifest.get("metadata") or {}),
            created_at=manifest.get("created_at") or utc_now(),
        )

    def add_chunks(self, chunks: Sequence[Chunk], vectors: np.ndarray) -> None:
        _require_faiss()
        if not chunks:
            return
        matrix = np.asarray(vectors, dtype=np.float32)
        if matrix.ndim == 1:
            matrix = matrix.reshape(1, -1)
        if matrix.ndim != 2:
            raise VectorStoreError(f"Expected a 2-D vector batch, got shape {matrix.shape}")
        if len(chunks) != matrix.shape[0]:
            raise VectorStoreError(
                f"Received {len(chunks)} chunks but {matrix.shape[0]} vectors"
            )
        if matrix.shape[1] != self.dimension:
            raise VectorStoreError(
                f"Vector dimension {matrix.shape[1]} does not match index dimension {self.dimension}"
            )
        existing_ids = {chunk.chunk_id for chunk in self.chunks}
        new_ids = [chunk.chunk_id for chunk in chunks]
        if len(new_ids) != len(set(new_ids)):
            raise VectorStoreError("The batch contains duplicate chunk IDs")
        duplicates = existing_ids.intersection(new_ids)
        if duplicates:
            raise VectorStoreError(
                "Chunk IDs already exist in the index. Remove the old document first. "
                f"Examples: {sorted(duplicates)[:3]}"
            )
        if not np.all(np.isfinite(matrix)):
            raise VectorStoreError("Embeddings contain NaN or infinite values")
        norms = np.linalg.norm(matrix, axis=1)
        if np.any(norms == 0):
            raise VectorStoreError("Cannot add an all-zero embedding vector")

        normalised = np.array(matrix, dtype=np.float32, order="C", copy=True)
        faiss.normalize_L2(normalised)
        self.index.add(normalised)
        self.chunks.extend(chunks)
        self._validate_alignment()

    def _normalise_query(self, query_vector: np.ndarray) -> np.ndarray:
        array = np.asarray(query_vector, dtype=np.float32)
        if array.ndim == 1:
            array = array.reshape(1, -1)
        if array.ndim != 2 or array.shape[0] != 1 or array.shape[1] != self.dimension:
            raise VectorStoreError(
                f"Query vector must have shape (1, {self.dimension}), got {array.shape}"
            )
        if not np.all(np.isfinite(array)):
            raise VectorStoreError("Query embedding contains NaN or infinite values")
        normalised = np.array(array, dtype=np.float32, order="C", copy=True)
        if float(np.linalg.norm(normalised)) == 0.0:
            raise VectorStoreError("Query embedding is all zero")
        faiss.normalize_L2(normalised)
        return normalised

    def search(
        self,
        query_vector: np.ndarray,
        k: int = 10,
        predicate: Optional[Callable[[Chunk], bool]] = None,
    ) -> List[Tuple[Chunk, float]]:
        """Return up to ``k`` chunks ranked by cosine similarity.

        When a predicate is supplied, FAISS is queried in progressively larger
        batches so filters such as a document ID or year do not require a
        separate index.
        """

        _require_faiss()
        if k <= 0 or not self.chunks:
            return []
        query = self._normalise_query(query_vector)
        n_vectors = int(self.index.ntotal)
        target = min(int(k), n_vectors)

        if predicate is None:
            scores, positions = self.index.search(query, target)
            return [
                (self.chunks[int(position)], float(score))
                for position, score in zip(positions[0], scores[0])
                if int(position) >= 0
            ]

        fetch = min(n_vectors, max(target * 4, 32))
        seen_positions: set[int] = set()
        results: List[Tuple[Chunk, float]] = []
        while True:
            scores, positions = self.index.search(query, fetch)
            for position, score in zip(positions[0], scores[0]):
                position_int = int(position)
                if position_int < 0 or position_int in seen_positions:
                    continue
                seen_positions.add(position_int)
                chunk = self.chunks[position_int]
                if predicate(chunk):
                    results.append((chunk, float(score)))
            if len(results) >= target or fetch >= n_vectors:
                break
            fetch = min(n_vectors, fetch * 2)
        return results[:target]

    def remove_document(self, document_id: str) -> int:
        """Remove every chunk of one document and rebuild the flat index."""

        _require_faiss()
        keep = [index for index, chunk in enumerate(self.chunks) if chunk.document_id != document_id]
        removed = len(self.chunks) - len(keep)
        if removed == 0:
            return 0

        new_index = faiss.IndexFlatIP(self.dimension)
        if keep:
            all_vectors = np.asarray(self.index.reconstruct_n(0, self.index.ntotal), dtype=np.float32)
            selected = np.ascontiguousarray(all_vectors[keep])
            faiss.normalize_L2(selected)
            new_index.add(selected)
        self.index = new_index
        self.chunks = [self.chunks[index] for index in keep]
        self._validate_alignment()
        return removed

    def save(self) -> None:
        """Persist vectors, chunk metadata, and manifest using atomic replaces."""

        _require_faiss()
        self.index_dir.mkdir(parents=True, exist_ok=True)
        self._validate_alignment()

        index_path = self.index_dir / INDEX_FILENAME
        tmp_index_path = self.index_dir / (INDEX_FILENAME + ".tmp")
        faiss.write_index(self.index, str(tmp_index_path))
        os.replace(tmp_index_path, index_path)

        metadata_text = "".join(
            json.dumps(chunk.to_dict(), ensure_ascii=False) + "\n" for chunk in self.chunks
        )
        _atomic_write_text(self.index_dir / CHUNKS_FILENAME, metadata_text)

        manifest = self.to_manifest()
        _atomic_write_text(
            self.index_dir / MANIFEST_FILENAME,
            json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
        )

    def to_manifest(self) -> Dict[str, Any]:
        return {
            "schema_version": SCHEMA_VERSION,
            "embedding_model": self.embedding_model,
            "dimension": self.dimension,
            "metric": "cosine",
            "normalization": "l2",
            "index_type": "faiss.IndexFlatIP",
            "chunk_count": len(self.chunks),
            "created_at": self.created_at,
            "updated_at": utc_now(),
            "metadata": self.metadata,
        }

    @staticmethod
    def index_dir_has_store(index_dir: str | Path) -> bool:
        return (Path(index_dir) / MANIFEST_FILENAME).exists()

    def iter_document_ids(self) -> Iterable[str]:
        return sorted({chunk.document_id for chunk in self.chunks})
