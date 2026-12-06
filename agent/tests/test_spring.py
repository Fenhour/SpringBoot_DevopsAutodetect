from __future__ import annotations

from tracepilot.autodetect import detect
from tracepilot.config import Settings
from tracepilot.data.db import Database, now_epoch
from tracepilot.integrations.spring import (
    ClickHouseClient,
    _insert_logs,
    _insert_metrics,
    _insert_spans,
    ensure_catalog,
    sync,
)


def _settings(tmp_path) -> Settings:
    s = Settings.from_env()
    s.data_dir = tmp_path / "data"
    s.runs_dir = tmp_path / "runs"
    s.reports_dir = tmp_path / "reports"
    s.db_path = s.data_dir / "tracepilot.db"
    s.data_dir.mkdir(parents=True)
    return s


def test_catalog_loads_spring_topology(tmp_path):
    s = _settings(tmp_path)
    db = Database(s.db_path)
    ensure_catalog(db, s)

    names = [x["name"] for x in db.list_services()]
    assert set(names) == {"topbiz", "user-service", "message-service", "log-service"}
    assert db.dependencies_of("topbiz") == ["user-service", "message-service", "log-service"]
    assert len(db.all_runbooks()) >= 6
    assert len(db.all_memories()) >= 5
    assert db.stats()["deployments"] == 4


def test_ingest_builds_metrics_logs_and_spans(tmp_path):
    s = _settings(tmp_path)
    db = Database(s.db_path)
    ensure_catalog(db, s)
    ts = now_epoch() // 300 * 300
    rows = [{"ts": ts, "pv": 100, "errs": 0, "http_5xx": 0, "http_4xx": 0,
             "slow_count": 1, "p95": 120, "p99": 200, "avg_ms": 80}]
    logs = [{
        "ts_ms": ts * 1000, "trace_id": "t-1", "client_ip": "127.0.0.1",
        "method": "GET", "uri": "/api/v1/users/1", "cost_ms": 120,
        "http_status": 200, "biz_code": None, "req_params": "", "res_body": "",
        "level": None,
    }]
    with db.connect() as conn:
        _insert_metrics(conn, "user-service", rows, 300)
        _insert_logs(conn, "user-service", logs)
    with db.connect() as conn:
        logs[0]["service_name"] = "user-service"
        _insert_spans(conn, logs, {"topbiz": [], "user-service": []})

    assert db.metric_series("user-service", "p95", ts, ts) == [(ts, 120.0)]
    found = db.search_logs(service="user-service", level=None, keyword=None,
                           trace_id="t-1", start=ts - 1, end=ts + 1, limit=10)
    assert len(found) == 1
    assert db.get_spans("t-1")[0]["status"] == "ok"


def test_detect_flags_error_rate_spike(tmp_path):
    s = _settings(tmp_path)
    db = Database(s.db_path)
    ensure_catalog(db, s)
    end = now_epoch() // 300 * 300
    with db.connect() as conn:
        for i in range(12):
            ts = end - (11 - i) * 300
            err = 0.0 if i < 8 else 0.2
            p95 = 100.0 if i < 8 else 2000.0
            conn.execute(
                "INSERT INTO metrics(service_name,metric,ts,value) VALUES(?,?,?,?)",
                ("user-service", "error_rate", ts, err),
            )
            conn.execute(
                "INSERT INTO metrics(service_name,metric,ts,value) VALUES(?,?,?,?)",
                ("user-service", "p95", ts, p95),
            )

    findings = detect(s, db)
    assert findings
    assert findings[0]["service"] == "user-service"
    assert findings[0]["severity"] == "P1"
    assert db.list_findings(10)[0]["id"] == findings[0]["id"]


def test_sync_pulls_clickhouse_window(monkeypatch, tmp_path):
    s = _settings(tmp_path)
    ts = now_epoch() // 300 * 300
    metric = {"ts": ts, "pv": 50, "errs": 1, "http_5xx": 0, "http_4xx": 1,
              "slow_count": 0, "p95": 150, "p99": 300, "avg_ms": 90}
    log = {"ts_ms": ts * 1000, "trace_id": "trace-sync", "service_name": "topbiz",
           "client_ip": "127.0.0.1", "method": "GET", "uri": "/api/v1/users/me",
           "cost_ms": 120, "http_status": 200, "biz_code": None,
           "req_params": "", "res_body": "", "level": None}
    monkeypatch.setattr(ClickHouseClient, "metric_rows", lambda self, *a, **k: [metric])
    monkeypatch.setattr(ClickHouseClient, "log_rows", lambda self, *a, **k: [log])

    result = sync(s, minutes=60, bucket_seconds=300, max_logs=40)
    db = Database(s.db_path)
    assert result["services"] == 4
    assert result["metrics"] == 4 * 12
    assert result["logs"] == 4
    assert result["spans"] == 4
    assert db.stats()["access_log"] == 4
    assert db.metric_series("topbiz", "p95", ts, ts) == [(ts, 150.0)]
