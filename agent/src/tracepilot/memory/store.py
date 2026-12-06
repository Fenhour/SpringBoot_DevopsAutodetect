from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from typing import Any

from tracepilot.data.db import Database
from tracepilot.rag.bm25 import BM25Doc, BM25Index, cosine, rrf_fuse


def _snippet(text: str, query: str, limit: int = 320) -> str:
    terms = [t for t in re.split(r"\s+", query) if len(t) >= 2]
    lower = text.lower()
    pos = -1
    for term in terms:
        pos = lower.find(term.lower())
        if pos >= 0:
            break
    if pos < 0:
        return text[:limit].replace("\n", " ")
    start = max(0, pos - 80)
    return text[start:start + limit].replace("\n", " ")


@dataclass
class MemoryHit:
    id: str
    title: str
    snippet: str
    score: float
    payload: dict[str, Any]


class MemoryStore:
    """Episodic memory (past incidents) + semantic memory (runbooks).

    Retrieval is BM25 by default. If an embedding provider is configured, the
    store fuses lexical and vector rankings with RRF; the interface is stable
    either way, so the agent tool is unchanged.
    """

    def __init__(self, db: Database, embedder: Any = None):
        self.db = db
        self.embedder = embedder
        self._runbooks: list[dict[str, Any]] | None = None
        self._memories: list[dict[str, Any]] | None = None
        self._runbook_index: BM25Index | None = None
        self._memory_index: BM25Index | None = None
        self._runbook_vectors: list[list[float]] | None = None
        self._memory_vectors: list[list[float]] | None = None

    def invalidate(self) -> None:
        self._memories = None
        self._memory_index = None
        self._memory_vectors = None

    def _load_runbooks(self) -> None:
        if self._runbooks is not None:
            return
        self._runbooks = self.db.all_runbooks()
        docs = [
            BM25Doc(id=r["id"], text=f"{r['title']} {r['tags']} {r['content']}", payload=r)
            for r in self._runbooks
        ]
        self._runbook_index = BM25Index(docs)
        if self.embedder:
            self._runbook_vectors = self.embedder.embed([d.text for d in docs])

    def _load_memories(self) -> None:
        if self._memories is not None:
            return
        self._memories = self.db.all_memories()
        docs = [
            BM25Doc(
                id=str(m["id"]),
                text=f"{m['service']} {m['category']} {m['symptom']} {m['root_cause']} {m['tags']}",
                payload=m,
            )
            for m in self._memories
        ]
        self._memory_index = BM25Index(docs)
        if self.embedder:
            self._memory_vectors = self.embedder.embed([d.text for d in docs])

    def search_runbooks(self, query: str, top_k: int = 3) -> list[MemoryHit]:
        self._load_runbooks()
        assert self._runbook_index is not None
        lexical = [(d.id, s) for d, s in self._runbook_index.search(query, top_k=top_k * 2)]
        ranked = lexical
        if self.embedder and self._runbook_vectors:
            qv = self.embedder.embed([query])[0]
            vec = sorted(
                ((doc.id, cosine(qv, v)) for doc, v in zip(self._runbook_index.docs, self._runbook_vectors)),
                key=lambda x: x[1], reverse=True,
            )[: top_k * 2]
            ranked = rrf_fuse([lexical, vec], top_k=top_k)
        by_id = {d.id: d for d in self._runbook_index.docs}
        return [
            MemoryHit(id=doc_id, title=by_id[doc_id].payload["title"],
                      snippet=_snippet(by_id[doc_id].payload["content"], query),
                      score=score, payload=by_id[doc_id].payload)
            for doc_id, score in ranked[:top_k]
        ]

    def recall_incidents(self, symptom: str, top_k: int = 3) -> list[MemoryHit]:
        self._load_memories()
        assert self._memory_index is not None
        lexical = [(d.id, s) for d, s in self._memory_index.search(symptom, top_k=top_k * 2)]
        ranked = lexical
        if self.embedder and self._memory_vectors:
            qv = self.embedder.embed([symptom])[0]
            vec = sorted(
                ((doc.id, cosine(qv, v)) for doc, v in zip(self._memory_index.docs, self._memory_vectors)),
                key=lambda x: x[1], reverse=True,
            )[: top_k * 2]
            ranked = rrf_fuse([lexical, vec], top_k=top_k)
        by_id = {d.id: d for d in self._memory_index.docs}
        hits = []
        for doc_id, score in ranked[:top_k]:
            m = by_id[doc_id].payload
            hits.append(MemoryHit(
                id=str(m["id"]),
                title=f"{m['service']} / {m['category']}",
                snippet=f"{m['symptom']} → {m['root_cause']}；处置: {m['fix']}",
                score=score,
                payload=m,
            ))
        return hits

    def write_episode(
        self, *, service: str, category: str, symptom: str, root_cause: str,
        remediation: list[str], confidence: float, session_id: str,
    ) -> tuple[int, bool, int]:
        fingerprint = hashlib.md5(f"{service}|{category}|{root_cause[:80]}".encode()).hexdigest()
        before = {m["fingerprint"] for m in self.db.all_memories()}
        memory_id, seen = self.db.upsert_memory(
            fingerprint=fingerprint,
            external_id=f"AGENT-{session_id[:8]}",
            service=service,
            category=category,
            symptom=symptom[:600],
            root_cause=root_cause[:600],
            fix="；".join(remediation)[:600],
            tags=f"{service},{category}",
            source="agent",
            source_session=session_id,
            confidence=confidence,
            verified=confidence >= 0.75,
        )
        created = fingerprint not in before
        self.invalidate()
        return memory_id, created, seen
