from __future__ import annotations

from tracepilot.contracts.messages import Message, ToolCall
from tracepilot.core.context import (
    CaseFile,
    ContextManager,
    compact_tool_envelope,
    estimate_tokens,
    messages_tokens,
)


def test_case_file_evidence_ids_are_renumbered():
    cf = CaseFile(symptom="5xx")
    for i in range(15):
        cf.add_evidence("query_metrics", f"fact {i}")
    assert len(cf.evidence) == 12
    assert [e.id for e in cf.evidence] == [f"E{i}" for i in range(1, 13)]
    rendered = cf.render()
    assert "<case_file>" in rendered and "E12" in rendered


def test_add_unique_dedupes():
    cf = CaseFile()
    cf.add_unique("anomalies", "a")
    cf.add_unique("anomalies", "a")
    assert cf.anomalies == ["a"]


def test_estimate_tokens_nonzero():
    assert estimate_tokens("") == 0
    assert estimate_tokens("hello") > 0


def test_compaction_keeps_valid_tail_and_summary():
    hist: list[Message] = []
    for i in range(8):
        hist.append(Message(
            role="assistant",
            content="",
            tool_calls=[ToolCall(id=f"c{i}", name="query_metrics", arguments={"i": i})],
        ))
        hist.append(Message(role="tool", content="x" * 2000, tool_call_id=f"c{i}",
                            name="query_metrics"))
    cf = CaseFile(symptom="db pool", evidence=[])
    from tracepilot.core.context import Evidence
    cf.evidence.append(Evidence(id="E1", source="query_metrics", detail="pool=0.99"))
    build = ContextManager(max_context_tokens=800, compact_ratio=0.5, keep_last=4).build(
        "system", "task", hist, cf, turn=9,
    )
    assert build.compacted
    assert build.after_tokens < build.before_tokens
    assert "[上下文压缩摘要" in build.messages[2].content
    # no orphan tool message at the start of the kept window
    kept = build.messages[2:]
    seen_assistant_ids = set()
    for m in kept:
        if m.role == "assistant":
            seen_assistant_ids.update(c.id for c in m.tool_calls)
        if m.role == "tool":
            assert m.tool_call_id in seen_assistant_ids
    assert messages_tokens(build.messages) <= build.before_tokens


def test_compact_tool_envelope():
    small, cut = compact_tool_envelope({"a": 1}, 100)
    assert not cut and small == {"a": 1}
    big, cut = compact_tool_envelope({"a": "x" * 500}, 100)
    assert cut and big["truncated"] is True
