from __future__ import annotations

import pytest

from tracepilot.contracts.events import EventBus
from tracepilot.contracts.messages import ToolCall
from tracepilot.core.context import CaseFile
from tracepilot.core.tools import (
    ToolContext,
    ToolRegistry,
    ToolSpec,
    TransientToolError,
)
from tracepilot.data.db import Database, to_epoch
from tracepilot.memory.store import MemoryStore
from tracepilot.tools.models import NoArgs
from tracepilot.tools.observability import execute_readonly, validate_readonly_sql
from tracepilot.tools.registry import build_registry


@pytest.fixture
def ctx(seeded_settings, case_c01, tmp_path):
    db = Database(seeded_settings.db_path)
    return ToolContext(
        session_id="test-session",
        db=db,
        memory=MemoryStore(db),
        run_dir=tmp_path,
        bus=EventBus("test-session"),
        db_path=seeded_settings.db_path,
        anchor_epoch=to_epoch(case_c01["window_end"]) + 300,
        case_file=CaseFile(symptom="user-service 5xx"),
    )


def test_registry_has_core_tools():
    reg = build_registry()
    names = set(reg.names())
    assert {"query_metrics", "search_logs", "get_trace", "list_deployments",
            "run_readonly_sql", "search_runbooks", "recall_similar_incidents",
            "submit_diagnosis", "update_plan"} <= names
    schema = {s["function"]["name"]: s for s in reg.schemas()}
    assert schema["query_metrics"]["function"]["parameters"]["required"] == ["service", "metric"]


def test_query_metrics_detects_anomaly(ctx, case_c01):
    pos = ctx.db.metric_series("user-service", "db_pool_used",
                               to_epoch(case_c01["window_start"]) - 3600,
                               to_epoch(case_c01["window_end"]))
    assert pos
    res = build_registry().execute(
        ToolCall(id="c1", name="query_metrics", arguments={
            "service": "user-service", "metric": "db_pool_used", "minutes": 90,
        }), ctx)
    assert res.ok
    assert res.data["anomaly"] is True
    assert res.data["stats"]["max"] > 0.9
    assert res.pointer and ctx.db.get_tool_result(res.pointer)


def test_search_logs_and_trace(ctx, case_c01):
    reg = build_registry()
    logs = reg.execute(ToolCall(id="c2", name="search_logs", arguments={
        "service": "user-service", "keyword": "connection pool", "minutes": 90,
    }), ctx)
    assert logs.ok
    assert logs.data["total_matches"] > 0
    assert logs.data["signatures"]
    trace_id = case_c01["replay"]["trace_id"]
    trace = reg.execute(ToolCall(id="c3", name="get_trace", arguments={
        "trace_id": trace_id,
    }), ctx)
    assert trace.ok
    assert trace.data["error_spans"]
    assert trace.data["tree"][0]["service"] == "gateway"


def test_validation_error_and_unknown_tool(ctx):
    reg = build_registry()
    bad = reg.execute(ToolCall(id="c", name="query_metrics",
                               arguments={"service": "user-service"}), ctx)
    assert not bad.ok and bad.error_type == "validation_error"
    unknown = reg.execute(ToolCall(id="c", name="nope", arguments={}), ctx)
    assert not unknown.ok and unknown.error_type == "unknown_tool"


def test_sql_guard_and_readonly_execution(seeded_settings):
    with pytest.raises(Exception):
        validate_readonly_sql("DELETE FROM metrics")
    with pytest.raises(Exception):
        validate_readonly_sql("SELECT * FROM metrics; SELECT * FROM services")
    with pytest.raises(Exception):
        validate_readonly_sql("SELECT * FROM sqlite_master")
    out = execute_readonly(seeded_settings.db_path,
                           "SELECT COUNT(*) AS c FROM metrics", 10)
    assert out["rows"][0]["c"] > 1000
    assert validate_readonly_sql("SELECT * FROM access_log LIMIT 1")


def test_transient_retry():
    calls = {"n": 0}

    def handler(args, ctx):
        calls["n"] += 1
        if calls["n"] < 3:
            raise TransientToolError("temporary")
        return {"ok": True, "n": calls["n"]}

    reg = ToolRegistry()
    reg.register(ToolSpec("flaky", "flaky tool", NoArgs, handler))
    ctx = ToolContext(session_id="s", db=None, memory=None, run_dir=None, bus=None)
    res = reg.execute(ToolCall(id="c", name="flaky", arguments={}), ctx)
    assert res.ok and res.retries == 2
    assert "<untrusted_observation" in res.observation("c")
