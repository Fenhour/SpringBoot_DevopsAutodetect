from __future__ import annotations

import dataclasses
import json

from tracepilot.config import BudgetConfig
from tracepilot.contracts.events import EventBus
from tracepilot.contracts.messages import LLMResponse, ToolCall, Usage
from tracepilot.core.checkpoint import CheckpointStore
from tracepilot.core.context import ContextManager
from tracepilot.core.hooks import build_default_hooks
from tracepilot.core.loop import AgentLoop
from tracepilot.data.db import Database, to_epoch
from tracepilot.llm.scripted import ScriptedLLM
from tracepilot.memory.store import MemoryStore
from tracepilot.runtime.trace import SessionMetrics, TraceProjector
from tracepilot.security.pep import DenyApprover, PolicyPEP
from tracepilot.security.policy import PolicyEngine
from tracepilot.tools.registry import build_registry


def _usage() -> Usage:
    return Usage(input_tokens=900, output_tokens=80)


def _tool_resp(*calls: ToolCall) -> LLMResponse:
    return LLMResponse(content="", tool_calls=list(calls), usage=_usage(),
                       model="scripted", stop_reason="tool_calls")


def _final(text: str) -> LLMResponse:
    return LLMResponse(content=text, usage=_usage(), model="scripted", stop_reason="stop")


def _submit(evidence_count: int = 2) -> ToolCall:
    evidence = [
        {"source": "query_metrics(user-service, db_pool_used)",
         "detail": "db_pool_used rose from 0.35 to 0.99"},
        {"source": "search_logs(user-service, connection pool)",
         "detail": "connection pool exhausted appeared 60 times"},
        {"source": "list_deployments(user-service)",
         "detail": "v1.4.2 changed db.pool.max_size 50 -> 5"},
    ][:evidence_count]
    return ToolCall(id=f"submit-{evidence_count}", name="submit_diagnosis", arguments={
        "service": "user-service",
        "category": "resource_exhaustion",
        "severity": "P1",
        "confidence": 0.9,
        "root_cause": "db.pool.max_size was reduced to 5, exhausting the pool",
        "summary": "The connection pool is exhausted after a config change, causing 5xx and latency.",
        "evidence": evidence,
        "remediation": ["rollback db.pool.max_size"],
    })


def make_loop(settings, case, responses, tmp_path, *, max_turns=12, max_context=24_000):
    s = dataclasses.replace(settings, budget=BudgetConfig(
        max_turns=max_turns, max_context_tokens=max_context,
    ))
    bus = EventBus("test-session")
    projector = TraceProjector("test-session")
    metrics = SessionMetrics()
    bus.subscribe(projector)
    bus.subscribe(metrics)
    db = Database(s.db_path)
    loop = AgentLoop(
        llm=ScriptedLLM(responses),
        tools=build_registry(),
        hooks=build_default_hooks(),
        pep=PolicyPEP(PolicyEngine.from_yaml(s.policy_path), DenyApprover()),
        bus=bus,
        context=ContextManager(max_context),
        checkpoints=CheckpointStore(tmp_path / "run"),
        projector=projector,
        metrics=metrics,
        memory=MemoryStore(db),
        db=db,
        run_dir=tmp_path / "run",
        settings=s,
        system_prompt="You are TracePilot.",
        anchor_epoch=to_epoch(case["window_end"]) + 300,
    )
    return loop, bus, tmp_path / "run"


def test_loop_success_and_event_contract(seeded_settings, case_c01, tmp_path):
    loop, bus, run_dir = make_loop(seeded_settings, case_c01, [
        _tool_resp(ToolCall(id="c1", name="query_metrics", arguments={
            "service": "user-service", "metric": "db_pool_used", "minutes": 90,
        })),
        _tool_resp(_submit(2)),
    ], tmp_path)
    result = loop.run(case_c01["task"])
    assert result.status == "success"
    assert result.diagnosis["service"] == "user-service"
    assert result.turns == 2
    events = bus.history()
    assert [e.seq for e in events] == sorted(e.seq for e in events)
    assert events[0].type == "session_start"
    assert events[-1].type == "session_end"
    calls = {e.payload["call_id"] for e in events if e.type == "tool_call"}
    results_ = {e.payload["call_id"] for e in events if e.type == "tool_result"}
    assert calls == results_
    assert any(e.type == "diagnosis_submitted" for e in events)
    assert any(p.name.startswith("turn-") for p in (run_dir / "checkpoints").glob("*.json"))
    assert (run_dir / "trace.json").is_file()
    assert (run_dir / "otel.json").is_file()


def test_loop_without_tool_call_is_incomplete(seeded_settings, case_c01, tmp_path):
    loop, _bus, _ = make_loop(seeded_settings, case_c01, [_final("no tools")], tmp_path)
    result = loop.run(case_c01["task"])
    assert result.status == "incomplete"
    assert result.final_answer == "no tools"
    assert result.diagnosis is None


def test_stop_hook_rejects_thin_evidence_then_accepts(seeded_settings, case_c01, tmp_path):
    loop, bus, _ = make_loop(seeded_settings, case_c01, [
        _tool_resp(_submit(1)),
        _tool_resp(_submit(2)),
    ], tmp_path)
    result = loop.run(case_c01["task"])
    assert result.status == "success"
    rejected = [e for e in bus.history()
                if e.type == "tool_result" and e.payload.get("error_type") == "stop_rejected"]
    assert len(rejected) == 1


def test_policy_denial_is_observation_and_loop_continues(seeded_settings, case_c01, tmp_path):
    loop, bus, _ = make_loop(seeded_settings, case_c01, [
        _tool_resp(ToolCall(id="sql1", name="run_readonly_sql",
                            arguments={"sql": "DROP TABLE metrics"})),
        _tool_resp(_submit(2)),
    ], tmp_path)
    result = loop.run(case_c01["task"])
    assert result.status == "success"
    denied = [e for e in bus.history()
              if e.type == "tool_result" and e.payload.get("call_id") == "sql1"]
    assert denied and denied[0].payload["is_error"] is True
    assert denied[0].payload["error_type"] == "policy_denied"


def test_max_turns_gets_a_finalization_turn(seeded_settings, case_c01, tmp_path):
    loop, _bus, _ = make_loop(seeded_settings, case_c01, [
        _tool_resp(ToolCall(id="c1", name="query_metrics", arguments={
            "service": "user-service", "metric": "db_pool_used", "minutes": 90,
        })),
        _tool_resp(_submit(2)),
    ], tmp_path, max_turns=1)
    result = loop.run(case_c01["task"])
    assert result.status == "success"
    assert result.turns == 2


def test_budget_abort_without_evidence(seeded_settings, case_c01, tmp_path):
    loop, bus, _ = make_loop(seeded_settings, case_c01, [
        _tool_resp(ToolCall(id="p1", name="update_plan", arguments={
            "steps": ["look"], "current": 0,
        })),
    ], tmp_path, max_turns=1)
    result = loop.run(case_c01["task"])
    assert result.status == "budget_aborted"
    assert any(e.type == "budget_aborted" for e in bus.history())


def test_cancel_is_honoured(seeded_settings, case_c01, tmp_path):
    loop, _bus, _ = make_loop(seeded_settings, case_c01, [], tmp_path)
    loop.cancel_event.set()
    result = loop.run(case_c01["task"])
    assert result.status == "cancelled"


def test_compaction_event_when_context_is_small(seeded_settings, case_c01, tmp_path):
    long_detail = "x" * 1200
    calls = [
        _tool_resp(ToolCall(id=f"c{i}", name="run_readonly_sql",
                            arguments={"sql": "SELECT * FROM metrics LIMIT 1"}))
        for i in range(3)
    ]
    loop, bus, _ = make_loop(seeded_settings, case_c01, calls, tmp_path,
                             max_context=50)
    result = loop.run(case_c01["task"])
    assert result.status in {"incomplete", "budget_aborted", "no_progress"}
    assert any(e.type == "compaction" for e in bus.history())
