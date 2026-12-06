from __future__ import annotations

import math
import re
from collections import Counter
from dataclasses import dataclass
from typing import Any, Iterable

_WORD = re.compile(r"[a-z0-9_./:\-]+")
_CJK = re.compile(r"[一-鿿]+")


def tokenize(text: str) -> list[str]:
    text = (text or "").lower()
    tokens = _WORD.findall(text)
    for seq in _CJK.findall(text):
        tokens.extend(seq)
        tokens.extend(seq[i:i + 2] for i in range(len(seq) - 1))
    return tokens


@dataclass
class BM25Doc:
    id: str
    text: str
    payload: dict[str, Any]


class BM25Index:
    def __init__(self, docs: list[BM25Doc], k1: float = 1.5, b: float = 0.75):
        self.docs = docs
        self.k1, self.b = k1, b
        self.tokens = [tokenize(d.text) for d in docs]
        self.tf = [Counter(t) for t in self.tokens]
        self.lengths = [len(t) for t in self.tokens]
        self.avgdl = (sum(self.lengths) / len(self.lengths)) if self.lengths else 0.0
        df: Counter = Counter()
        for t in self.tokens:
            df.update(set(t))
        self.idf = {
            term: math.log(1 + (len(docs) - n + 0.5) / (n + 0.5))
            for term, n in df.items()
        }

    def search(self, query: str, top_k: int = 5) -> list[tuple[BM25Doc, float]]:
        q = tokenize(query)
        if not q or not self.docs:
            return []
        scores: list[tuple[float, int]] = []
        for i, tf in enumerate(self.tf):
            score = 0.0
            dl = self.lengths[i]
            for term in q:
                if term not in tf:
                    continue
                idf = self.idf.get(term, 0.0)
                freq = tf[term]
                denom = freq + self.k1 * (1 - self.b + self.b * dl / (self.avgdl or 1))
                score += idf * freq * (self.k1 + 1) / (denom or 1)
            if score > 0:
                scores.append((score, i))
        scores.sort(reverse=True)
        return [(self.docs[i], s) for s, i in scores[:top_k]]


def rrf_fuse(
    ranked_lists: Iterable[list[tuple[str, float]]], k: int = 60, top_k: int = 5,
) -> list[tuple[str, float]]:
    """Reciprocal Rank Fusion; robust when lexical and vector scores are incomparable."""
    agg: dict[str, float] = {}
    for ranked in ranked_lists:
        for rank, (doc_id, _score) in enumerate(ranked):
            agg[doc_id] = agg.get(doc_id, 0.0) + 1.0 / (k + rank + 1)
    return sorted(agg.items(), key=lambda x: x[1], reverse=True)[:top_k]


def cosine(a: list[float], b: list[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    return dot / (na * nb) if na and nb else 0.0
