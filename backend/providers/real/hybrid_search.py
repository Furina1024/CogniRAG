"""Bridge academic_rag to page-bound CogniRAG citations.

Indexes are kept in memory and cached by citation IDs and indexed content.
Model paths must point to local directories. No model downloads
are triggered by a request.
"""
import logging
import os
from functools import lru_cache
from pathlib import Path
from threading import RLock

import faiss

from academic_rag.embeddings import HashingEmbedder, SentenceTransformerEmbedder
from academic_rag.models import Chunk
from academic_rag.reranking import CrossEncoderReranker, RerankerError
from academic_rag.retrieval import HybridRetriever, RetrievalConfig
from academic_rag.vector_store import FaissVectorStore

log = logging.getLogger(__name__)
_lock = RLock()


def _local_model(variable):
    value = os.getenv(variable, "").strip()
    if value and not Path(value).is_dir():
        raise ValueError(f"{variable} must be an existing local model directory")
    return str(Path(value).resolve()) if value else ""


@lru_cache(maxsize=2)
def _embedder(model):
    return SentenceTransformerEmbedder(model) if model else HashingEmbedder()


@lru_cache(maxsize=2)
def _reranker(model):
    return CrossEncoderReranker(model) if model else None


def _chunk(c):
    return Chunk(
        chunk_id=c["id"], document_id=c["document_id"], source_path="",
        title=c["document_title"], authors=(), year=None,
        section=c.get("section", ""), section_path=c.get("section", ""),
        page_start=c["page"], page_end=c["page"], chunk_index=0,
        text=c["quote"], token_count=0,
    )


@lru_cache(maxsize=8)
def _index(chunks, model, reranker, strategy):
    embedder = _embedder(model)
    vectors = embedder.embed_documents([c.embedding_text for c in chunks])
    store = FaissVectorStore(
        Path("."), dimension=embedder.dimension, embedding_model=embedder.model_name,
        index=faiss.IndexFlatIP(embedder.dimension),
    )
    store.add_chunks(chunks, vectors)
    config = RetrievalConfig(dense_weight=1.0, lexical_weight=0.0 if strategy == "dense" else 1.0)
    return HybridRetriever(embedder, store, reranker=_reranker(reranker), config=config)


def rank(candidates, query, top_k=None, strategy="auto", per_document=None):
    """Return (original citation, SearchHit) pairs in relevance order."""
    lookup = {c["id"]: c for c in candidates}
    if not lookup or not query.strip():
        return []
    chunks = tuple(_chunk(c) for c in lookup.values())
    k = len(chunks) if top_k is None else max(1, min(top_k, len(chunks)))
    def retrieve(retriever, rerank=None):
        if per_document is None:
            return retriever.retrieve(query, top_k=k, candidate_k=max(32, k), rerank=rerank)
        if per_document < 1:
            raise ValueError("per_document must be positive")
        hits = []
        for doc_id in dict.fromkeys(c.document_id for c in chunks):
            hits.extend(retriever.retrieve(query, top_k=per_document, candidate_k=32,
                                           filters={"document_id": doc_id}, rerank=rerank))
        return hits

    with _lock:
        try:
            model = _local_model("COGNIRAG_EMBEDDING_MODEL")
            try:
                reranker = _local_model("COGNIRAG_RERANKER_MODEL")
            except ValueError as exc:
                log.warning("Reranker unavailable; using fused ranking: %s", exc)
                reranker = ""
            retriever = _index(chunks, model, reranker, strategy)
        except (ValueError, RuntimeError, OSError) as exc:
            log.warning("Local model unavailable; using hashing retrieval: %s", exc)
            reranker = ""
            retriever = _index(chunks, "", "", strategy)
        try:
            hits = retrieve(retriever)
        except RerankerError as exc:
            log.warning("Reranker unavailable; using fused ranking: %s", exc)
            hits = retrieve(retriever, rerank=False)
        except (ValueError, RuntimeError, OSError) as exc:
            log.warning("Model scoring unavailable; using hashing retrieval: %s", exc)
            hits = retrieve(_index(chunks, "", "", strategy))
    return [(lookup[h.chunk.chunk_id], h) for h in hits]
