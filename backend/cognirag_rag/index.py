import hashlib
import math
import re
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

from cognirag_reasoning import Document


@dataclass(frozen=True)
class Source:
    id: str
    text: str
    title: str = ""
    location: str = ""


def chunk_source(source: Source, *, size: int = 600, overlap: int = 100) -> list[Document]:
    if not source.id.strip() or size < 1 or not 0 <= overlap < size:
        raise ValueError("需要非空来源 ID，且 0 <= overlap < size")
    chunks = []
    start = 0
    while start < len(source.text):
        end = min(start + size, len(source.text))
        text = source.text[start:end]
        if text.strip():
            digest = hashlib.sha256(f"{source.id}\0{start}\0{text}".encode()).hexdigest()[:24]
            chunks.append(Document(
                id=digest, text=text, title=source.title or source.id,
                location=f"{source.location + ' · ' if source.location else ''}字符 {start}–{end}",
                metadata={"source_id": source.id, "start": start, "end": end},
            ))
        if end == len(source.text):
            break
        start = end - overlap
    return chunks


def load_sources(directory: str | Path) -> list[Source]:
    root = Path(directory)
    if not root.is_dir():
        raise ValueError("目录不存在")
    return [
        Source(p.relative_to(root).as_posix(), p.read_text(encoding="utf-8-sig"), p.stem,
               p.relative_to(root).as_posix())
        for p in sorted(root.rglob("*")) if p.is_file() and p.suffix.lower() in {".txt", ".md"}
    ]


def tokenize(text: str) -> list[str]:
    tokens = re.findall(r"[a-z0-9]+", text.lower())
    for run in re.findall(r"[\u4e00-\u9fff]+", text):
        tokens.extend(run)
        tokens.extend(run[i:i + 2] for i in range(len(run) - 1))
    return tokens


class LocalRetriever:
    """内存 BM25 检索器，支持中英文词项。"""

    def __init__(self, documents: Iterable[Document]):
        self.documents = list(documents)
        if any(not d.id.strip() for d in self.documents) or len({d.id for d in self.documents}) != len(self.documents):
            raise ValueError("文档 ID 必须非空且唯一")
        self.counts = [Counter(tokenize(d.text)) for d in self.documents]
        self.lengths = [sum(c.values()) for c in self.counts]
        self.average = sum(self.lengths) / len(self.lengths) if self.lengths else 0
        self.df = Counter(term for counts in self.counts for term in counts)

    @classmethod
    def from_sources(cls, sources: Iterable[Source], *, size: int = 600, overlap: int = 100):
        return cls(d for s in sources for d in chunk_source(s, size=size, overlap=overlap))

    def search(self, question: str, *, top_k: int = 8) -> list[tuple[Document, float]]:
        if top_k < 1 or not question.strip():
            raise ValueError("问题不能为空且 top_k 必须大于 0")
        if not self.average:
            return []
        terms = set(tokenize(question))
        n = len(self.documents)
        scored = []
        for doc, counts, length in zip(self.documents, self.counts, self.lengths):
            score = 0.0
            for term in sorted(terms):
                tf = counts[term]
                if tf:
                    idf = math.log(1 + (n - self.df[term] + 0.5) / (self.df[term] + 0.5))
                    score += idf * tf * 2.2 / (tf + 1.2 * (0.25 + 0.75 * length / self.average))
            if score > 0:
                scored.append((doc, score))
        scored.sort(key=lambda pair: (-pair[1], pair[0].id))
        return scored[:top_k]

    def retrieve(self, question: str, *, top_k: int) -> list[Document]:
        return [doc for doc, _ in self.search(question, top_k=top_k)]
