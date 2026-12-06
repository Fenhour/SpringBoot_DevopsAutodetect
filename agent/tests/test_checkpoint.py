from __future__ import annotations

import pytest

from tracepilot.core.checkpoint import CheckpointError, CheckpointStore
from tracepilot.runtime.events import read_events
from tracepilot.runtime.session import AgentSession


def test_checkpoint_roundtrip(tmp_path):
    store = CheckpointStore(tmp_path)
    state = {
        "messages": [{"role": "tool", "content": "ok", "tool_call_id": "c1"}],
        "turn": 3,
        "case_file": {"symptom": "x"},
        "budget": {"turns": 3},
    }
    path = store.save("turn-003", state)
    assert path.is_file()
    loaded = store.load("turn-003")
    assert loaded["turn"] == 3
    assert store.latest()["checkpoint_id"] == "turn-003"
    assert store.list() == ["turn-003"]


def test_checkpoint_rejects_unanswered_tool_calls(tmp_path):
    store = CheckpointStore(tmp_path)
    with pytest.raises(CheckpointError):
        store.save("bad", {
            "messages": [{
                "role": "assistant", "content": "",
                "tool_calls": [{"id": "c1", "name": "query_metrics", "arguments": {}}],
            }],
        })


def test_checkpoint_prunes(tmp_path):
    store = CheckpointStore(tmp_path)
    for i in range(20):
        store.save(f"turn-{i:03d}", {"messages": [], "turn": i})
    assert len(store.list()) <= 15
    assert "turn-019" in store.list()


def test_session_resume_continues_event_seq(seeded_settings, case_c01):
    sid = "resume-seq-test"
    first = AgentSession(
        settings=seeded_settings, provider="replay", case=case_c01, session_id=sid,
    )
    first.run(case_c01["task"])

    resumed = AgentSession(
        settings=seeded_settings, provider="replay", case=case_c01, session_id=sid,
    )
    resumed.run(case_c01["task"], resume=True)

    events = read_events(seeded_settings.runs_dir / sid / "events.jsonl")
    seqs = [e["seq"] for e in events]
    assert seqs == sorted(seqs)
    assert len(seqs) == len(set(seqs))
    assert any(e["type"] == "session_resume" for e in events)
