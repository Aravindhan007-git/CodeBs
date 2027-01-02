"""Code-aware lexical (BM25) retriever over repository chunks."""

import math
import re
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass

from codebs.rag.chunker import CodeChunk

_IDENT_SPLIT = re.compile(r"[A-Za-z0-9]+")
_CAMEL_BOUNDARY = re.compile(r"([a-z0-9])([A-Z])|([A-Z]+)([A-Z][a-z])")


def tokenize_code(text: str) -> list[str]:
    """Split source code and paths into lowercase, identifier-aware tokens."""
    tokens: list[str] = []
    for raw in _IDENT_SPLIT.findall(text):
        split_camel = _CAMEL_BOUNDARY.sub(r"\1\3 \2\4", raw)
        for part in split_camel.split():
            lowered = part.lower()
            if len(lowered) >= 2:
                tokens.append(lowered)
    return tokens


@dataclass(frozen=True)
class RetrievedChunk:
    """A retrieved code chunk paired with its relevance score."""

    chunk: CodeChunk
    score: float


class BM25Retriever:
    """In-memory Okapi BM25 retriever over ``CodeChunk`` items."""

    def __init__(
        self,
        chunks: Sequence[CodeChunk],
        *,
        k1: float = 1.5,
        b: float = 0.75,
    ) -> None:
        if k1 <= 0:
            raise ValueError(f"k1 must be positive, got {k1}.")
        if not 0.0 <= b <= 1.0:
            raise ValueError(f"b must be between 0 and 1, got {b}.")

        self._chunks = tuple(chunks)
        self._k1 = k1
        self._b = b
        self._doc_freqs: list[Counter[str]] = []
        self._doc_lengths: list[int] = []
        self._idf: dict[str, float] = {}

        df: Counter[str] = Counter()
        for chunk in self._chunks:
            tokens = tokenize_code(f"{chunk.path}\n{chunk.content}")
            tf = Counter(tokens)
            self._doc_freqs.append(tf)
            self._doc_lengths.append(len(tokens))
            for term in tf:
                df[term] += 1

        total_docs = len(self._chunks)
        self._avg_len = (
            sum(self._doc_lengths) / total_docs if total_docs > 0 else 0.0
        )
        for term, freq in df.items():
            self._idf[term] = math.log((total_docs - freq + 0.5) / (freq + 0.5) + 1.0)

    @property
    def chunk_count(self) -> int:
        return len(self._chunks)

    def retrieve(self, query: str, *, top_k: int = 5) -> tuple[RetrievedChunk, ...]:
        """Return up to ``top_k`` chunks with positive BM25 score."""
        if top_k <= 0:
            raise ValueError(f"top_k must be positive, got {top_k}.")
        if not self._chunks:
            return ()

        query_terms = set(tokenize_code(query))
        if not query_terms:
            return ()

        scored: list[RetrievedChunk] = []
        for idx, chunk in enumerate(self._chunks):
            score = self._score_doc(idx, query_terms)
            if score > 0.0:
                scored.append(RetrievedChunk(chunk=chunk, score=score))

        scored.sort(
            key=lambda item: (-item.score, item.chunk.path, item.chunk.start_line)
        )
        return tuple(scored[:top_k])

    def _score_doc(self, idx: int, query_terms: set[str]) -> float:
        tf_map = self._doc_freqs[idx]
        doc_len = self._doc_lengths[idx]
        if doc_len == 0 or self._avg_len == 0.0:
            return 0.0

        score = 0.0
        norm = 1.0 - self._b + self._b * (doc_len / self._avg_len)
        for term in query_terms:
            tf = tf_map.get(term, 0)
            if tf == 0:
                continue
            idf = self._idf.get(term, 0.0)
            numerator = tf * (self._k1 + 1.0)
            denominator = tf + self._k1 * norm
            score += idf * (numerator / denominator)
        return score
