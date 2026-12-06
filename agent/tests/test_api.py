from __future__ import annotations

import json
import time

from fastapi.testclient import TestClient

from tracepilot.api.app import app

TERMINAL = {"success", "incomplete", "budget_aborted", "no_progress", "failed", "cancelled"}


def test_api_cases_and_session(monkeypatch, seeded_settings):
    monkeypatch.setenv("TRACEPILOT_DATA_DIR", str(seeded_settings.data_dir))
    with TestClient(app) as client:
        assert client.get("/api/health").json()["ok"] is True
        cases = client.get("/api/cases").json()
        assert len(cases) == 11
        assert cases[0]["task"] and "expected" not in cases[0]

        res = client.post("/api/sessions", json={
            "case_id": "C01-db-pool", "provider": "replay",
        })
        assert res.status_code == 200, res.text
        sid = res.json()["session_id"]

        snap = {}
        for _ in range(100):
            snap = client.get(f"/api/sessions/{sid}").json()
            if snap["status"] in TERMINAL:
                break
            time.sleep(0.05)
        assert snap["status"] == "success", snap
        assert snap["result"]["diagnosis"]["service"] == "user-service"

        trace = client.get(f"/api/sessions/{sid}/trace").json()
        assert trace["roots"] and trace["spans"]
        otel = client.get(f"/api/sessions/{sid}/trace?format=otel").json()
        assert otel["resourceSpans"][0]["scopeSpans"][0]["spans"]

        metrics = client.get(f"/api/sessions/{sid}/metrics").json()
        assert metrics["metrics"]["tool_calls"] >= 1


def test_api_sse_stream(monkeypatch, seeded_settings):
    monkeypatch.setenv("TRACEPILOT_DATA_DIR", str(seeded_settings.data_dir))
    with TestClient(app) as client:
        sid = client.post("/api/sessions", json={
            "case_id": "C11-injection", "provider": "replay",
        }).json()["session_id"]
        with client.stream("GET", f"/api/sessions/{sid}/events?after=0") as stream:
            assert stream.status_code == 200
            seen = []
            for line in stream.iter_lines():
                if line.startswith("data: "):
                    seen.append(json.loads(line[6:]))
                if seen and seen[-1]["type"] == "session_end":
                    break
        assert seen[0]["type"] == "session_start"
        assert seen[-1]["type"] == "session_end"
        assert any(e["type"] == "diagnosis_submitted" for e in seen)


def test_api_unknown_case(monkeypatch, seeded_settings):
    monkeypatch.setenv("TRACEPILOT_DATA_DIR", str(seeded_settings.data_dir))
    with TestClient(app) as client:
        res = client.post("/api/sessions", json={
            "case_id": "missing", "provider": "replay",
        })
        assert res.status_code == 404
