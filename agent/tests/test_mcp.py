from __future__ import annotations

import asyncio
import json


def _payload(result):
    structured = getattr(result, "structured_content", None)
    if isinstance(structured, dict) and structured:
        if set(structured.keys()) == {"result"} and isinstance(structured["result"], list):
            return structured["result"]
        return structured
    content = getattr(result, "content", None) or []
    if content:
        text = getattr(content[0], "text", None)
        if text:
            try:
                return json.loads(text)
            except json.JSONDecodeError:
                return {"ok": False, "error": text}
    return {}


def test_mcp_server_exposes_readonly_tools(monkeypatch, seeded_settings, case_c01):
    monkeypatch.setenv("TRACEPILOT_DATA_DIR", str(seeded_settings.data_dir))
    from tracepilot.mcp.server import build_server

    server = build_server()
    names = {t.name for t in asyncio.run(server.list_tools())}
    assert {"list_incidents", "query_metrics", "search_logs", "get_trace",
            "list_deployments", "search_runbooks", "recall_similar_incidents",
            "run_readonly_sql"} <= names
    assert "create_incident_ticket" not in names

    incidents = _payload(asyncio.run(server.call_tool("list_incidents", {})))
    assert len(incidents) == 11

    metrics = _payload(asyncio.run(server.call_tool("query_metrics", {
        "service": "user-service", "metric": "db_pool_used", "minutes": 90,
        "anchor": case_c01["window_end"],
    })))
    assert metrics.get("anomaly") is True
    assert metrics.get("stats", {}).get("max", 0) > 0.9


def test_mcp_rejects_unsafe_sql(monkeypatch, seeded_settings):
    monkeypatch.setenv("TRACEPILOT_DATA_DIR", str(seeded_settings.data_dir))
    from tracepilot.mcp.server import build_server

    server = build_server()
    result = asyncio.run(server.call_tool("run_readonly_sql", {
        "sql": "DROP TABLE metrics",
    }))
    out = _payload(result)
    assert out.get("ok") is False
    assert "SELECT" in out.get("error", "")
