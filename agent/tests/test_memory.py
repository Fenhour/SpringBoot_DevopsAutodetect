from __future__ import annotations

from tracepilot.data.db import Database
from tracepilot.memory.store import MemoryStore
from tracepilot.rag.bm25 import BM25Doc, BM25Index, rrf_fuse, tokenize
from tracepilot.rag.embeddings import HashEmbedder


def test_tokenize_mixed_language():
    tokens = tokenize("user-service 连接池耗尽 HikariPool")
    assert "user-service" in tokens
    assert "连接" in tokens and "接池" in tokens


def test_bm25_ranking():
    idx = BM25Index([
        BM25Doc("1", "数据库连接池耗尽 5xx 排查", {"id": 1}),
        BM25Doc("2", "TLS 证书过期 502", {"id": 2}),
    ])
    hits = idx.search("连接池 5xx", top_k=2)
    assert hits and hits[0][0].id == "1"


def test_rrf_fuse():
    fused = rrf_fuse([[("a", 1.0), ("b", 0.5)], [("b", 0.9), ("c", 0.1)]], top_k=2)
    assert fused[0][0] == "b"
    assert {x[0] for x in fused} == {"a", "b"}


def test_runbook_and_memory_recall(seeded_settings):
    db = Database(seeded_settings.db_path)
    mem = MemoryStore(db)
    runbooks = mem.search_runbooks("数据库连接池耗尽 5xx", top_k=3)
    assert any(h.id == "RB-001" for h in runbooks)
    hits = mem.recall_incidents("user-service 5xx 连接池 配置变更", top_k=3)
    assert any(h.payload["external_id"] == "HIS-2025-031" for h in hits)


def test_hybrid_retrieval_with_offline_embedder(seeded_settings):
    db = Database(seeded_settings.db_path)
    mem = MemoryStore(db, embedder=HashEmbedder())
    runbooks = mem.search_runbooks("ClickHouse 慢查询 分区", top_k=3)
    assert runbooks
    hits = mem.recall_incidents("Redis 超时 主节点抖动", top_k=3)
    assert hits


def test_episode_write_dedupes_and_counts(seeded_settings):
    db = Database(seeded_settings.db_path)
    mem = MemoryStore(db)
    kwargs = dict(
        service="user-service", category="resource_exhaustion",
        symptom="5xx with pool exhausted", root_cause="pool size too small",
        remediation=["rollback"], confidence=0.9, session_id="s1",
    )
    mid1, created1, seen1 = mem.write_episode(**kwargs)
    mid2, created2, seen2 = mem.write_episode(**kwargs)
    assert mid1 == mid2
    assert created1 is True and created2 is False
    assert seen2 >= 2
