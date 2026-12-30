"""Retrieval core for the Personal Academic Research Assistant.

Public surface:
    PDFParser -> SectionAwareChunker -> Embedder -> FaissVectorStore
    HybridRetriever (dense + BM25 + RRF) -> optional Reranker
    AcademicRAG orchestrates persistence and exposes retrieve()
"""

from .chunking import ChunkingConfig, SectionAwareChunker
from .context import format_context
from .embeddings import (
    DEFAULT_EMBEDDING_MODEL,
    Embedder,
    EmbeddingError,
    HashingEmbedder,
    SentenceTransformerEmbedder,
    create_embedder,
)
from .lexical import BM25Index
from .models import Chunk, ParsedDocument, ParsedPage, SearchHit
from .parsing import DocumentParseError, PDFParser
from .pipeline import (
    AcademicRAG,
    AcademicRAGError,
    IndexNotReadyError,
    IngestionError,
    IngestReport,
    index_summary,
)
from .reranking import (
    DEFAULT_RERANKER_MODEL,
    CrossEncoderReranker,
    LexicalOverlapReranker,
    Reranker,
    RerankerError,
)
from .retrieval import HybridRetriever, RetrievalConfig, build_filter_predicate
from .vector_store import (
    FaissVectorStore,
    IndexCompatibilityError,
    VectorStoreError,
)

__version__ = "0.1.0"

__all__ = [
    "AcademicRAG",
    "AcademicRAGError",
    "BM25Index",
    "Chunk",
    "ChunkingConfig",
    "CrossEncoderReranker",
    "DEFAULT_EMBEDDING_MODEL",
    "DEFAULT_RERANKER_MODEL",
    "DocumentParseError",
    "Embedder",
    "EmbeddingError",
    "FaissVectorStore",
    "HashingEmbedder",
    "HybridRetriever",
    "IndexCompatibilityError",
    "IndexNotReadyError",
    "IngestReport",
    "IngestionError",
    "LexicalOverlapReranker",
    "PDFParser",
    "ParsedDocument",
    "ParsedPage",
    "Reranker",
    "RerankerError",
    "RetrievalConfig",
    "SearchHit",
    "SectionAwareChunker",
    "SentenceTransformerEmbedder",
    "VectorStoreError",
    "build_filter_predicate",
    "create_embedder",
    "format_context",
    "index_summary",
]
