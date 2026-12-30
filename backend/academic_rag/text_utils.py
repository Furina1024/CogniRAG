"""Text normalisation and small utility helpers.

The project deliberately avoids a heavyweight sentence segmenter.  Academic
PDFs need predictable, offline behaviour more than perfect linguistic parsing,
so the helpers below use conservative rules and protect common abbreviations
before splitting sentences.
"""

from __future__ import annotations

import hashlib
import math
import re
import unicodedata
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable, List


_LIGATURES = {
    "\ufb00": "ff",
    "\ufb01": "fi",
    "\ufb02": "fl",
    "\ufb03": "ffi",
    "\ufb04": "ffl",
    "\ufb05": "st",
    "\ufb06": "st",
}

_CJK_RE = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]+")
_INVISIBLE_RE = re.compile(r"[\u200b\u200c\u200d\ufeff]")
_TERM_RE = re.compile(r"[a-z0-9]+(?:'[a-z]+)?|[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]")
_ABBREVIATION_RE = re.compile(
    r"\b(?:e\.g\.|i\.e\.|et\s+al\.|figs?\.|eqs?\.|secs?\.|sects?\.|tabs?\.|"
    r"vs\.|cf\.|no\.|vol\.|pp\.|dr\.|mr\.|mrs\.|ms\.|prof\.|refs?\.|ch\.|"
    r"approx\.|etc\.|al\.|u\.s\.|u\.k\.|ph\.d\.|m\.d\.|b\.c\.|a\.d\.)(?!\w)",
    re.IGNORECASE,
)
_SENTENCE_BOUNDARY_RE = re.compile(
    r'(?<=[.!?])(["\')\]]*)\s+(?=[A-Z0-9"\'(\[])'
)


def normalize_unicode(text: str) -> str:
    """Normalise ligatures, Unicode forms, and invisible characters."""

    if not text:
        return ""
    text = unicodedata.normalize("NFKC", text)
    for source, target in _LIGATURES.items():
        text = text.replace(source, target)
    text = _INVISIBLE_RE.sub("", text)
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = text.replace("\u00a0", " ").replace("\u00ad", "")
    return text


def collapse_whitespace(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def join_lines(text: str) -> str:
    """Join PDF line wraps into one paragraph, repairing line-end hyphenation."""

    text = normalize_unicode(text)
    # Join a word broken with a hyphen at the end of a line.  Only do this when
    # the continuation starts with a lowercase letter; otherwise a real
    # compound such as "state-of-the-art" could lose its hyphen.
    text = re.sub(
        r"([A-Za-z])-\s*\n\s*([a-z])",
        lambda match: match.group(1) + match.group(2),
        text,
    )
    text = re.sub(r"[ \t]*\n[ \t]*", " ", text)
    return collapse_whitespace(text)


def split_paragraphs(text: str) -> List[str]:
    """Split text on blank lines and return cleaned paragraphs."""

    if not text:
        return []
    text = normalize_unicode(text)
    parts = re.split(r"\n\s*\n+", text)
    paragraphs = [collapse_whitespace(part) for part in parts]
    return [paragraph for paragraph in paragraphs if paragraph]


def _protect_abbreviations(text: str) -> tuple[str, dict[str, str]]:
    protected: dict[str, str] = {}
    counter = 0

    def replace(match: re.Match[str]) -> str:
        nonlocal counter
        # The marker deliberately starts with an ASCII letter so that a sentence
        # beginning with a protected initial (for example "J. Smith") still
        # satisfies the capital-letter lookahead in the boundary pattern.
        marker = f"ZXQABBR{counter}QXZ"
        protected[marker] = match.group(0)
        counter += 1
        return marker

    text = _ABBREVIATION_RE.sub(replace, text)
    # Protect initials such as "J. Smith" from being treated as a sentence end.
    text = re.sub(r"\b([A-Z])\.(?=\s+[A-Z])", replace, text)
    return text, protected


def split_sentences(text: str) -> List[str]:
    """Split English prose into sentences with abbreviation safeguards.

    This is intentionally rule-based and dependency-free.  Over-long fragments
    are later split by the chunker, so occasional imperfect boundaries do not
    break the token budget.
    """

    text = collapse_whitespace(text)
    if not text:
        return []

    protected, placeholders = _protect_abbreviations(text)
    sentences: List[str] = []
    start = 0
    for match in _SENTENCE_BOUNDARY_RE.finditer(protected):
        end = match.start(1) + len(match.group(1))
        candidate = protected[start:end].strip()
        if candidate:
            sentences.append(candidate)
        start = match.end()
    tail = protected[start:].strip()
    if tail:
        sentences.append(tail)

    restored: List[str] = []
    for sentence in sentences:
        for marker, original in placeholders.items():
            sentence = sentence.replace(marker, original)
        sentence = collapse_whitespace(sentence)
        if sentence:
            restored.append(sentence)
    return restored


def estimate_tokens(text: str) -> int:
    """Fast, deterministic token estimate used for chunk budgeting.

    English text is approximated at four characters per token (a common
    heuristic).  CJK characters count as roughly one token each.  The actual
    embedding tokenizer may differ slightly, which is why the target budget has
    some headroom below a model's maximum sequence length.
    """

    if not text:
        return 0
    cjk_count = sum(len(run) for run in _CJK_RE.findall(text))
    non_cjk = _CJK_RE.sub("", text)
    non_whitespace = re.sub(r"\s+", "", non_cjk)
    return max(1, int(math.ceil(len(non_whitespace) / 4.0 + cjk_count)))


_ENGLISH_STOPWORDS = frozenset(
    """
    a about above after again against all am an and any are aren't as at be
    because been before being below between both but by can can't cannot could
    couldn't did didn't do does doesn't doing don't down during each few for
    from further had hadn't has hasn't have haven't having he he'd he'll he's
    her here here's hers herself him himself his how how's i i'd i'll i'm i've
    if in into is isn't it it's its itself let's me more most mustn't my myself
    no nor not of off on once only or other ought our ours ourselves out over
    own same shan't she she'd she'll she's should shouldn't so some such than
    that that's the their theirs them themselves then there there's these they
    they'd they'll they're they've this those through to too under until up
    very was wasn't we we'd we'll we're we've were weren't what what's when
    when's where where's which while who who's whom why why's with won't would
    wouldn't you you'd you'll you're you've your yours yourself yourselves
    """.split()
)


def term_tokens(text: str) -> List[str]:
    """Lowercase lexical tokens for BM25, including adjacent CJK characters."""

    normalized = normalize_unicode(text).lower()
    tokens = _TERM_RE.findall(normalized)
    for run in _CJK_RE.findall(normalized):
        tokens.extend(run[i:i + 2] for i in range(len(run) - 1))
    return [token for token in tokens if token not in _ENGLISH_STOPWORDS]


def stable_hash(*parts: object) -> str:
    digest = hashlib.sha1()
    for part in parts:
        digest.update(str(part).encode("utf-8"))
        digest.update(b"\x1f")
    return digest.hexdigest()


def file_sha256(path: Path, chunk_size: int = 1024 * 1024) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while True:
            block = handle.read(chunk_size)
            if not block:
                break
            digest.update(block)
    return digest.hexdigest()


def utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def unique_in_order(values: Iterable[str]) -> List[str]:
    seen: set[str] = set()
    result: List[str] = []
    for value in values:
        if value not in seen:
            seen.add(value)
            result.append(value)
    return result
