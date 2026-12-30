"""End-to-end ingestion, persistence, and query orchestration."""

from __future__ import annotations

import json
import logging
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Tuple

from .chunking import ChunkingConfig, SectionAwareChunker
from .embeddings import Embedder
from .models import SearchHit
from .parsing import PDFParser
from .reranking import Reranker
from .retrieval import HybridRetriever, RetrievalConfig
from .text_utils import file_sha256, utc_now
from .vector_store import FaissVectorStore

logger = logging.getLogger(__name__)

REGISTRY_FILENAME = "documents.json"
REGISTRY_SCHEMA_VERSION = 1


class AcademicRAGError(RuntimeError):
    """Base class for orchestration errors."""


class IndexNotReadyError(AcademicRAGError):
    """Raised when retrieval is attempted before any document is indexed."""


class IngestionError(AcademicRAGError):
    """Raised for a document-level or configuration-level ingestion failure."""


@dataclass
class IngestReport:
    added: List[Dict[str, Any]] = field(default_factory=list)
    skipped: List[Dict[str, Any]] = field(default_factory=list)
    errors: List[Dict[str, Any]] = field(default_factory=list)
    chunks_added: int = 0

    @property
    def added_count(self) -> int:
        return len(self.added)

    @property
    def skipped_count(self) -> int:
        return len(self.skipped)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "added_count": self.added_count,
            "skipped_count": self.skipped_count,
            "error_count": len(self.errors),
            "chunks_added": self.chunks_added,
            "added": self.added,
            "skipped": self.skipped,
            "errors": self.errors,
        }


def _atomic_write_json(path: Path, payload: Dict[str, Any]) -> None:
    temp_path = path.with_name(path.name + ".tmp")
    with temp_path.open("w", encoding="utf-8", newline="\n") as handle:
        json.dump(payload, handle, ensure_ascii=False, indent=2)
        handle.write("\n")
    os.replace(temp_path, path)


def _normalise_inputs(inputs: str | Path | Sequence[str | Path]) -> List[Path]:
    if isinstance(inputs, (str, Path)):
        return [Path(inputs)]
    return [Path(item) for item in inputs]


def _registry_from_chunks(store: FaissVectorStore) -> Dict[str, Dict[str, Any]]:
    grouped: Dict[str, Dict[str, Any]] = {}
    for chunk in store.chunks:
        entry = grouped.get(chunk.document_id)
        if entry is None:
            entry = {
                "document_id": chunk.document_id,
                "source_path": chunk.source_path,
                "title": chunk.title,
                "authors": list(chunk.authors),
                "year": chunk.year,
                "sha256": chunk.document_id,
                "page_count": chunk.page_end,
                "chunk_count": 0,
                "ingested_at": None,
                "reconstructed": True,
            }
            grouped[chunk.document_id] = entry
        entry["chunk_count"] += 1
        entry["page_count"] = max(int(entry["page_count"]), chunk.page_end)
    return grouped


class AcademicRAG:
    """Owns one persistent index and exposes ingestion and retrieval.

    A single instance is intentionally not thread-safe.  For a desktop
    assistant that is usually sufficient; the expensive inference calls are
    batched and the files on disk are replaced atomically.
    """

    def __init__(
        self,
        index_dir: str | Path,
        embedder: Embedder,
        *,
        parser: Optional[PDFParser] = None,
        chunker: Optional[SectionAwareChunker] = None,
        reranker: Optional[Reranker] = None,
        retrieval_config: Optional[RetrievalConfig] = None,
    ) -> None:
        self.index_dir = Path(index_dir)
        self.embedder = embedder
        self.parser = parser or PDFParser()
        self.chunker = chunker or SectionAwareChunker()
        self.reranker = reranker
        self.retrieval_config = retrieval_config or RetrievalConfig()

        self.store: Optional[FaissVectorStore] = None
        self.registry: Dict[str, Dict[str, Any]] = {}
        self.retriever: Optional[HybridRetriever] = None

        if FaissVectorStore.index_dir_has_store(self.index_dir):
            self.store = FaissVectorStore.load(
                self.index_dir,
                embedding_model=embedder.model_name,
                dimension=embedder.dimension,
            )
            self._load_registry()
            self._rebuild_retriever()

    @property
    def index_ready(self) -> bool:
        return self.store is not None and self.store.count > 0

    @property
    def document_count(self) -> int:
        return len({chunk.document_id for chunk in self.store.chunks}) if self.store else 0

    @property
    def chunk_count(self) -> int:
        return self.store.count if self.store else 0

    def _load_registry(self) -> None:
        if self.store is None:
            self.registry = {}
            return
        reconstructed = _registry_from_chunks(self.store)
        registry_path = self.index_dir / REGISTRY_FILENAME
        if registry_path.exists():
            try:
                with registry_path.open("r", encoding="utf-8") as handle:
                    payload = json.load(handle)
                stored_documents = payload.get("documents", [])
                if isinstance(stored_documents, list):
                    for entry in stored_documents:
                        document_id = str(entry.get("document_id", ""))
                        # Only retain entries that still have chunks; the vector
                        # index is the source of truth if a write was interrupted.
                        if document_id in reconstructed:
                            merged = dict(reconstructed[document_id])
                            merged.update(entry)
                            merged["chunk_count"] = reconstructed[document_id]["chunk_count"]
                            self.registry[document_id] = merged
            except (OSError, json.JSONDecodeError, AttributeError) as exc:
                logger.warning("Could not read %s (%s); using chunk metadata instead.", registry_path, exc)
        for document_id, entry in reconstructed.items():
            self.registry.setdefault(document_id, entry)

    def _save_registry(self) -> None:
        self.index_dir.mkdir(parents=True, exist_ok=True)
        payload = {
            "schema_version": REGISTRY_SCHEMA_VERSION,
            "updated_at": utc_now(),
            "documents": [self.registry[key] for key in sorted(self.registry)],
        }
        _atomic_write_json(self.index_dir / REGISTRY_FILENAME, payload)

    def _rebuild_retriever(self) -> None:
        if self.store is None or self.store.count == 0:
            self.retriever = None
            return
        self.retriever = HybridRetriever(
            self.embedder,
            self.store,
            reranker=self.reranker,
            config=self.retrieval_config,
        )

    def _find_registry_by_sha(self, sha256: str) -> Optional[Dict[str, Any]]:
        for entry in self.registry.values():
            if entry.get("sha256") == sha256:
                return entry
        return None

    @staticmethod
    def discover_files(
        inputs: Iterable[str | Path],
    ) -> Tuple[List[Path], List[Tuple[Path, str]]]:
        """Expand files/directories into a sorted, de-duplicated PDF list."""

        files: List[Path] = []
        errors: List[Tuple[Path, str]] = []
        seen: set[Path] = set()
        for raw in inputs:
            path = Path(raw).expanduser()
            if not path.exists():
                errors.append((path, "Path does not exist"))
                continue
            candidates: List[Path]
            if path.is_dir():
                candidates = sorted(
                    candidate
                    for candidate in path.rglob("*")
                    if candidate.is_file()
                    and candidate.suffix.lower() == ".pdf"
                    and not candidate.name.startswith("~$")
                )
            elif path.is_file():
                candidates = [path]
            else:
                errors.append((path, "Not a regular file or directory"))
                continue

            for candidate in candidates:
                resolved = candidate.resolve()
                if resolved in seen:
                    continue
                seen.add(resolved)
                files.append(candidate)
        return files, errors

    def ingest(
        self,
        inputs: str | Path | Sequence[str | Path],
        *,
        force: bool = False,
        progress: Optional[Callable[[str], None]] = None,
    ) -> IngestReport:
        report = IngestReport()

        if self.store is not None:
            manifest_chunker = self.store.metadata.get("chunker")
            if manifest_chunker and manifest_chunker != self.chunker.config.signature():
                raise IngestionError(
                    "This index was built with different chunking settings. Use the "
                    "same --target-tokens/--overlap-tokens/section options, or build a "
                    "new index in a separate directory."
                )

        input_paths = _normalise_inputs(inputs)
        files, discovery_errors = self.discover_files(input_paths)
        for path, reason in discovery_errors:
            report.errors.append({"path": str(path), "error": reason})
        if not files and not report.errors:
            report.errors.append(
                {"path": ", ".join(str(item) for item in input_paths), "error": "No PDF files found"}
            )

        for pdf_path in files:
            try:
                sha256 = file_sha256(pdf_path)
                if not force:
                    existing_by_sha = self._find_registry_by_sha(sha256)
                    if existing_by_sha is not None:
                        report.skipped.append(
                            {
                                "path": str(pdf_path),
                                "reason": "identical content already indexed",
                                "document_id": existing_by_sha.get("document_id"),
                            }
                        )
                        continue

                document = self.parser.parse(pdf_path)
                if not force and document.document_id in self.registry:
                    report.skipped.append(
                        {
                            "path": str(pdf_path),
                            "reason": "document ID already indexed",
                            "document_id": document.document_id,
                        }
                    )
                    continue

                chunks = self.chunker.chunk(document)
                if not chunks:
                    raise IngestionError(
                        "The parser found no content chunks. The PDF may contain only "
                        "references, images, or unsupported layout."
                    )
                vectors = self.embedder.embed_documents(
                    [chunk.embedding_text for chunk in chunks]
                )
                if len(vectors) != len(chunks):
                    raise IngestionError(
                        f"Embedder returned {len(vectors)} vectors for {len(chunks)} chunks"
                    )

                if self.store is None:
                    self.store = FaissVectorStore.create(
                        self.index_dir,
                        dimension=int(vectors.shape[1]),
                        embedding_model=self.embedder.model_name,
                        metadata={
                            "chunker": self.chunker.config.signature(),
                            "parser": document.metadata.get("extraction_engine", "unknown"),
                        },
                    )
                elif int(vectors.shape[1]) != self.store.dimension:
                    raise IngestionError(
                        f"Embedding dimension {vectors.shape[1]} does not match index "
                        f"dimension {self.store.dimension}"
                    )

                # A forced re-ingest replaces the old version after the new parse,
                # chunking, and embedding calls have all succeeded.
                if document.document_id in self.registry or any(
                    chunk.document_id == document.document_id for chunk in self.store.chunks
                ):
                    self.store.remove_document(document.document_id)

                self.store.add_chunks(chunks, vectors)
                self.store.save()

                self.registry[document.document_id] = {
                    "document_id": document.document_id,
                    "source_path": document.source_path,
                    "title": document.title,
                    "authors": list(document.authors),
                    "year": document.year,
                    "sha256": document.sha256,
                    "page_count": document.page_count,
                    "chunk_count": len(chunks),
                    "ingested_at": utc_now(),
                    "reconstructed": False,
                }
                self._save_registry()
                self._rebuild_retriever()

                entry = {
                    "path": str(pdf_path),
                    "document_id": document.document_id,
                    "title": document.title,
                    "year": document.year,
                    "page_count": document.page_count,
                    "chunks": len(chunks),
                    "replaced": force,
                }
                report.added.append(entry)
                report.chunks_added += len(chunks)
                if progress:
                    progress(f"Indexed {pdf_path.name}: {len(chunks)} chunks")
            except Exception as exc:  # Keep processing other papers.
                logger.warning("Failed to ingest %s: %s", pdf_path, exc)
                report.errors.append(
                    {"path": str(pdf_path), "error": f"{type(exc).__name__}: {exc}"}
                )
        return report

    def remove_document(self, document_id: str) -> int:
        if self.store is None:
            raise IndexNotReadyError("No index is loaded")
        removed = self.store.remove_document(document_id)
        if removed == 0:
            raise KeyError(f"Document not found in index: {document_id}")
        self.registry.pop(document_id, None)
        self.store.save()
        self._save_registry()
        self._rebuild_retriever()
        return removed

    def retrieve(
        self,
        query: str,
        *,
        top_k: Optional[int] = None,
        candidate_k: Optional[int] = None,
        filters: Optional[Dict[str, Any]] = None,
        rerank: Optional[bool] = None,
    ) -> List[SearchHit]:
        if self.retriever is None:
            raise IndexNotReadyError(
                "No index is ready. Ingest at least one PDF before querying."
            )
        return self.retriever.retrieve(
            query,
            top_k=top_k,
            candidate_k=candidate_k,
            filters=filters,
            rerank=rerank,
        )

    def summary(self) -> Dict[str, Any]:
        return {
            "index_dir": str(self.index_dir),
            "embedding_model": self.embedder.model_name,
            "dimension": self.embedder.dimension,
            "chunk_count": self.chunk_count,
            "document_count": self.document_count,
            "metadata": dict(self.store.metadata) if self.store else {},
            "documents": [
                {
                    "document_id": entry.get("document_id"),
                    "title": entry.get("title"),
                    "authors": entry.get("authors", []),
                    "year": entry.get("year"),
                    "page_count": entry.get("page_count"),
                    "chunk_count": entry.get("chunk_count"),
                    "source_path": entry.get("source_path"),
                }
                for entry in sorted(
                    self.registry.values(),
                    key=lambda item: str(item.get("title", "")).lower(),
                )
            ],
        }


def index_summary(index_dir: str | Path) -> Dict[str, Any]:
    """Read an index and its document registry without loading a model."""

    store = FaissVectorStore.load(index_dir)
    events: Dict[str, Dict[str, Any]] = _registry_from_chunks(store)
    registry_path = Path(index_dir) / REGISTRY_FILENAME
    if registry_path.exists():
        try:
            with registry_path.open("r", encoding="utf-8") as handle:
                payload = json.load(handle)
            for entry in payload.get("documents", []):
                document_id = str(entry.get("document_id", ""))
                if document_id in events:
                    merged = dict(events[document_id])
                    merged.update(entry)
                    merged["chunk_count"] = events[document_id]["chunk_count"]
                    events[document_id] = merged
        except (OSError, json.JSONDecodeError, AttributeError):
            logger.warning("Could not read %s; document titles may be incomplete.", registry_path)
    return {
        "index_dir": str(Path(index_dir)),
        "embedding_model": store.embedding_model,
        "dimension": store.dimension,
        "chunk_count": store.count,
        "document_count": len({chunk.document_id for chunk in store.chunks}),
        "metadata": dict(store.metadata),
        "documents": [
            {
                "document_id": entry.get("document_id"),
                "title": entry.get("title"),
                "authors": entry.get("authors", []),
                "year": entry.get("year"),
                "page_count": entry.get("page_count"),
                "chunk_count": entry.get("chunk_count"),
                "source_path": entry.get("source_path"),
            }
            for entry in sorted(
                events.values(),
                key=lambda item: str(item.get("title", "")).lower(),
            )
        ],
    }
