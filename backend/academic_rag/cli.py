"""Command-line interface for ingestion, inspection, and retrieval."""

from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path
from typing import Any, List, Optional, Sequence

from .chunking import ChunkingConfig, SectionAwareChunker
from .context import format_context
from .embeddings import DEFAULT_EMBEDDING_MODEL, create_embedder
from .pipeline import AcademicRAG, index_summary
from .reranking import (
    DEFAULT_RERANKER_MODEL,
    CrossEncoderReranker,
    LexicalOverlapReranker,
)
from .retrieval import RetrievalConfig
from .text_utils import collapse_whitespace


def _add_model_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--embedding-backend",
        choices=("sentence-transformers", "hashing"),
        default="sentence-transformers",
        help="Embedding backend (default: sentence-transformers). Use 'hashing' for an offline smoke test.",
    )
    parser.add_argument(
        "--embedding-model",
        default=DEFAULT_EMBEDDING_MODEL,
        help=f"SentenceTransformers model (default: {DEFAULT_EMBEDDING_MODEL}).",
    )
    parser.add_argument("--device", default=None, help="Device for models, e.g. cpu or cuda.")


def _add_reranker_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--reranker",
        choices=("cross-encoder", "lexical", "none"),
        default="cross-encoder",
        help="Second-stage reranker (default: cross-encoder). 'lexical' is an offline baseline.",
    )
    parser.add_argument(
        "--reranker-model",
        default=DEFAULT_RERANKER_MODEL,
        help=f"CrossEncoder model (default: {DEFAULT_RERANKER_MODEL}).",
    )


def _build_reranker(args: argparse.Namespace):
    if args.reranker == "lexical":
        return LexicalOverlapReranker()
    if args.reranker == "cross-encoder":
        return CrossEncoderReranker(model_name=args.reranker_model, device=args.device)
    return None


def _build_retrieval_config(args: argparse.Namespace) -> RetrievalConfig:
    return RetrievalConfig(
        top_k=args.top_k,
        candidate_k=args.candidates,
        dense_weight=args.dense_weight,
        lexical_weight=args.lexical_weight,
        use_reranker=args.reranker != "none",
    )


def _format_score_line(hit: Any) -> str:
    parts = [f"score={hit.score:.4f}"]
    if hit.fused_score is not None:
        parts.append(f"fused={hit.fused_score:.4f}")
    if hit.dense_score is not None:
        parts.append(f"dense={hit.dense_score:.4f}")
    if hit.lexical_score is not None:
        parts.append(f"bm25={hit.lexical_score:.4f}")
    if hit.rerank_score is not None:
        parts.append(f"rerank={hit.rerank_score:.4f}")
    return " | ".join(parts)


def _print_hits(query: str, hits: List[Any]) -> None:
    print(f'Query: "{query}"')
    print(f"Retrieved chunks: {len(hits)}")
    if not hits:
        print("No matching chunks found. Try a broader query or relax the filters.")
        return
    for rank, hit in enumerate(hits, start=1):
        chunk = hit.chunk
        title = chunk.citation_label
        authors = ", ".join(chunk.authors) if chunk.authors else "Unknown authors"
        pages = (
            f"p. {chunk.page_start}"
            if chunk.page_start == chunk.page_end
            else f"pp. {chunk.page_start}-{chunk.page_end}"
        )
        snippet = collapse_whitespace(chunk.text)
        if len(snippet) > 750:
            snippet = snippet[:747].rstrip() + "..."
        print()
        print(f"[{rank}] {title}")
        print(f"    Authors: {authors}")
        print(f"    Section: {chunk.section_path or chunk.section} | Pages: {pages}")
        print(f"    Document: {chunk.document_id}")
        print(f"    {_format_score_line(hit)}")
        print(f"    {snippet}")


def _run_ingest(args: argparse.Namespace) -> int:
    embedder = create_embedder(args.embedding_backend, args.embedding_model, args.device)
    if args.keep_back_matter:
        chunk_config = ChunkingConfig(
            target_tokens=args.target_tokens,
            overlap_tokens=args.overlap_tokens,
            drop_sections=(),
        )
    else:
        chunk_config = ChunkingConfig(
            target_tokens=args.target_tokens,
            overlap_tokens=args.overlap_tokens,
        )
    rag = AcademicRAG(
        args.index,
        embedder,
        chunker=SectionAwareChunker(chunk_config),
    )
    report = rag.ingest(
        args.paths,
        force=args.force,
        progress=(lambda message: print(f"[ingest] {message}", file=sys.stderr)),
    )
    if args.json:
        print(json.dumps(report.to_dict(), ensure_ascii=False, indent=2))
    else:
        print(
            f"Indexed {report.added_count} new document(s), skipped {report.skipped_count}, "
            f"failed {len(report.errors)}; added {report.chunks_added} chunk(s)."
        )
        for entry in report.added:
            print(
                f"  + {entry['title']} ({entry['year'] or 'n.d.'}) "
                f"- {entry['chunks']} chunks [{entry['document_id']}]"
            )
        for entry in report.skipped:
            print(f"  = skipped {entry['path']}: {entry['reason']}")
        for entry in report.errors:
            print(f"  ! {entry['path']}: {entry['error']}", file=sys.stderr)
        if report.added:
            print(f"Index: {Path(args.index).resolve()}")
    return 1 if report.errors else 0


def _run_query(args: argparse.Namespace) -> int:
    embedder = create_embedder(args.embedding_backend, args.embedding_model, args.device)
    reranker = _build_reranker(args)
    config = _build_retrieval_config(args)
    rag = AcademicRAG(
        args.index,
        embedder,
        reranker=reranker,
        retrieval_config=config,
    )
    filters: dict[str, Any] = {}
    if args.doc_id:
        filters["document_id"] = args.doc_id
    if args.section:
        filters["section"] = args.section
    hits = rag.retrieve(
        args.query,
        top_k=args.top_k,
        candidate_k=args.candidates,
        filters=filters or None,
        rerank=args.reranker != "none",
    )

    if args.format == "json":
        payload = {
            "query": args.query,
            "filters": filters,
            "top_k": args.top_k,
            "returned": len(hits),
            "hits": [hit.to_dict() for hit in hits],
        }
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    elif args.format == "context":
        context = format_context(hits, max_chars=args.context_max_chars)
        if context:
            print(context)
        else:
            print("No matching chunks found; no context generated.", file=sys.stderr)
    else:
        _print_hits(args.query, hits)
    return 0


def _run_stats(args: argparse.Namespace) -> int:
    summary = index_summary(args.index)
    if args.json:
        print(json.dumps(summary, ensure_ascii=False, indent=2))
        return 0
    print(f"Index: {Path(args.index).resolve()}")
    print(f"Embedding model: {summary['embedding_model']} (dimension {summary['dimension']})")
    print(f"Documents: {summary['document_count']} | Chunks: {summary['chunk_count']}")
    chunker = summary.get("metadata", {}).get("chunker")
    if chunker:
        print(
            "Chunker: "
            f"{chunker.get('target_tokens')} target tokens, "
            f"{chunker.get('overlap_tokens')} overlap tokens, "
            f"dropped sections: {', '.join(chunker.get('drop_sections') or []) or 'none'}"
        )
    if summary["documents"]:
        print("\nDocuments:")
        for entry in summary["documents"]:
            authors = ", ".join(entry.get("authors") or []) or "Unknown authors"
            print(
                f"  - {entry.get('title')} ({entry.get('year') or 'n.d.'}) - "
                f"{entry.get('chunk_count')} chunks, {entry.get('page_count')} pages"
            )
            print(f"      {authors}")
            print(f"      {entry.get('document_id')} | {entry.get('source_path')}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="academic-rag",
        description=(
            "Parsing, chunking, embedding, FAISS storage, hybrid retrieval, and reranking "
            "for a personal academic PDF library."
        ),
        epilog=(
            "Examples:\n"
            "  academic-rag ingest data/sample_papers --index index\n"
            "  academic-rag query \"How do the papers differ in their reasoning methods?\" --index index\n"
            "  academic-rag query \"chain-of-thought reasoning\" --index index_offline "
            "--embedding-backend hashing --reranker lexical --format context"
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    ingest_parser = subparsers.add_parser("ingest", help="Parse PDFs and add them to an index.")
    ingest_parser.add_argument("paths", nargs="+", help="PDF files and/or directories to scan recursively.")
    ingest_parser.add_argument("--index", default="index", help="Index directory (default: index).")
    _add_model_arguments(ingest_parser)
    ingest_parser.add_argument("--target-tokens", type=int, default=400, help="Chunk token target (default: 400).")
    ingest_parser.add_argument("--overlap-tokens", type=int, default=80, help="Chunk overlap target (default: 80).")
    ingest_parser.add_argument(
        "--keep-back-matter",
        action="store_true",
        help="Also index references, bibliography, and acknowledgments.",
    )
    ingest_parser.add_argument("--force", action="store_true", help="Re-ingest even if content is already indexed.")
    ingest_parser.add_argument("--json", action="store_true", help="Print a machine-readable report.")
    ingest_parser.set_defaults(func=_run_ingest)

    query_parser = subparsers.add_parser("query", help="Retrieve and optionally rerank relevant chunks.")
    query_parser.add_argument("query", help="Natural-language question or search phrase.")
    query_parser.add_argument("--index", default="index", help="Index directory (default: index).")
    _add_model_arguments(query_parser)
    _add_reranker_arguments(query_parser)
    query_parser.add_argument("--top-k", type=int, default=8, help="Final number of chunks (default: 8).")
    query_parser.add_argument("--candidates", type=int, default=32, help="Candidate pool per retriever (default: 32).")
    query_parser.add_argument(
        "--dense-weight", type=float, default=1.0, help="RRF weight for dense retrieval (default: 1.0)."
    )
    query_parser.add_argument(
        "--lexical-weight", type=float, default=1.0, help="RRF weight for BM25 (default: 1.0)."
    )
    query_parser.add_argument(
        "--doc-id",
        action="append",
        default=None,
        help="Restrict to a document ID; repeat for multiple IDs.",
    )
    query_parser.add_argument(
        "--section",
        default=None,
        help="Restrict to chunks whose section path contains this text.",
    )
    query_parser.add_argument(
        "--format",
        choices=("human", "json", "context"),
        default="human",
        help="Output format (default: human).",
    )
    query_parser.add_argument(
        "--context-max-chars",
        type=int,
        default=None,
        help="When --format context is used, cap the prompt context length.",
    )
    query_parser.set_defaults(func=_run_query)

    stats_parser = subparsers.add_parser("stats", help="Inspect an index without loading a model.")
    stats_parser.add_argument("--index", default="index", help="Index directory (default: index).")
    stats_parser.add_argument("--json", action="store_true", help="Print a machine-readable summary.")
    stats_parser.set_defaults(func=_run_stats)
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    logging.basicConfig(level=logging.ERROR, format="%(levelname)s: %(message)s")
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except Exception as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
