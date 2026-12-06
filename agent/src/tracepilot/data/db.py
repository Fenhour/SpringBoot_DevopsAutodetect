from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterator

TZ = timezone(timedelta(hours=8))
SEED_VERSION = "2026-12-06.1"

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS services (
    name TEXT PRIMARY KEY,
    tier INTEGER NOT NULL,
    owner TEXT NOT NULL,
    description TEXT NOT NULL,
    dependencies TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS access_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts INTEGER NOT NULL,
    timestamp TEXT NOT NULL,
    service_name TEXT NOT NULL,
    level TEXT NOT NULL,
    trace_id TEXT NOT NULL,
    client_ip TEXT NOT NULL,
    method TEXT NOT NULL,
    uri TEXT NOT NULL,
    cost_ms INTEGER NOT NULL,
    http_status INTEGER NOT NULL,
    biz_code TEXT NOT NULL,
    message TEXT NOT NULL,
    req_params TEXT,
    res_body TEXT
);
CREATE INDEX IF NOT EXISTS idx_log_time ON access_log(ts);
CREATE INDEX IF NOT EXISTS idx_log_service_time ON access_log(service_name, ts);
CREATE INDEX IF NOT EXISTS idx_log_trace ON access_log(trace_id);
CREATE TABLE IF NOT EXISTS metrics (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    service_name TEXT NOT NULL,
    metric TEXT NOT NULL,
    ts INTEGER NOT NULL,
    value REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_metric_series ON metrics(service_name, metric, ts);
CREATE TABLE IF NOT EXISTS deployments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    service_name TEXT NOT NULL,
    version TEXT NOT NULL,
    deployed_at INTEGER NOT NULL,
    deployed_at_iso TEXT NOT NULL,
    operator TEXT NOT NULL,
    summary TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_deploy_service ON deployments(service_name, deployed_at);
CREATE TABLE IF NOT EXISTS spans (
    trace_id TEXT NOT NULL,
    span_id TEXT NOT NULL,
    parent_span_id TEXT,
    service_name TEXT NOT NULL,
    operation TEXT NOT NULL,
    start_ts INTEGER NOT NULL,
    duration_ms INTEGER NOT NULL,
    status TEXT NOT NULL,
    error_message TEXT,
    attributes TEXT,
    PRIMARY KEY (trace_id, span_id)
);
CREATE INDEX IF NOT EXISTS idx_span_trace ON spans(trace_id, start_ts);
CREATE TABLE IF NOT EXISTS runbooks (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    tags TEXT NOT NULL,
    content TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS episodic_memory (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    fingerprint TEXT UNIQUE NOT NULL,
    external_id TEXT,
    service TEXT NOT NULL,
    category TEXT NOT NULL,
    symptom TEXT NOT NULL,
    root_cause TEXT NOT NULL,
    fix TEXT NOT NULL,
    tags TEXT NOT NULL,
    source TEXT NOT NULL,
    source_session TEXT,
    confidence REAL NOT NULL,
    verified INTEGER NOT NULL DEFAULT 0,
    seen_count INTEGER NOT NULL DEFAULT 1,
    created_at INTEGER NOT NULL,
    last_seen INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS tool_results (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT NOT NULL,
    call_id TEXT NOT NULL,
    content TEXT NOT NULL,
    created_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS tickets (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT NOT NULL,
    title TEXT NOT NULL,
    description TEXT NOT NULL,
    severity TEXT NOT NULL,
    status TEXT NOT NULL,
    created_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS findings (
    id TEXT PRIMARY KEY,
    created_at INTEGER NOT NULL,
    service TEXT NOT NULL,
    severity TEXT NOT NULL,
    status TEXT NOT NULL,
    title TEXT NOT NULL,
    summary TEXT NOT NULL,
    evidence TEXT NOT NULL,
    session_id TEXT,
    diagnosis TEXT
);
CREATE INDEX IF NOT EXISTS idx_finding_created ON findings(created_at);
"""


def now_epoch() -> int:
    return int(datetime.now(TZ).timestamp())


def to_epoch(value: str | int | float | datetime | None, default: int | None = None) -> int:
    if value is None:
        return default if default is not None else now_epoch()
    if isinstance(value, (int, float)):
        return int(value)
    if isinstance(value, datetime):
        dt = value
    else:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=TZ)
    return int(dt.timestamp())


def to_iso(epoch: int | float) -> str:
    return datetime.fromtimestamp(int(epoch), TZ).isoformat(timespec="seconds")


class Database:
    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.path, timeout=30)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA foreign_keys=ON")
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()

    def init_schema(self) -> None:
        with self.connect() as conn:
            conn.executescript(SCHEMA)

    def is_seeded(self) -> bool:
        if not self.path.is_file():
            return False
        with self.connect() as conn:
            try:
                row = conn.execute("SELECT value FROM meta WHERE key='seed_version'").fetchone()
            except sqlite3.OperationalError:
                return False
        return bool(row and row["value"])

    def set_meta(self, key: str, value: str) -> None:
        with self.connect() as conn:
            conn.execute(
                "INSERT INTO meta(key,value) VALUES(?,?) "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (key, value),
            )

    def reset(self) -> None:
        with self.connect() as conn:
            for table in (
                "meta", "services", "access_log", "metrics", "deployments", "spans",
                "runbooks", "episodic_memory", "tool_results", "tickets", "findings",
            ):
                conn.execute(f"DROP TABLE IF EXISTS {table}")
        self.init_schema()

    # ---------- catalog ----------
    def list_services(self) -> list[dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute("SELECT * FROM services ORDER BY tier, name").fetchall()
        return [self._service_row(r) for r in rows]

    def get_service(self, name: str) -> dict[str, Any] | None:
        with self.connect() as conn:
            row = conn.execute("SELECT * FROM services WHERE name=?", (name,)).fetchone()
        return self._service_row(row) if row else None

    @staticmethod
    def _service_row(row: sqlite3.Row) -> dict[str, Any]:
        d = dict(row)
        d["dependencies"] = json.loads(d.get("dependencies") or "[]")
        return d

    def dependencies_of(self, name: str) -> list[str]:
        svc = self.get_service(name)
        return svc["dependencies"] if svc else []

    # ---------- metrics ----------
    def metrics_for_service(self, service: str) -> list[str]:
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT DISTINCT metric FROM metrics WHERE service_name=? ORDER BY metric", (service,)
            ).fetchall()
        return [r["metric"] for r in rows]

    def metric_series(self, service: str, metric: str, start: int, end: int) -> list[tuple[int, float]]:
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT ts, value FROM metrics WHERE service_name=? AND metric=? AND ts>=? AND ts<=? "
                "ORDER BY ts",
                (service, metric, start, end),
            ).fetchall()
        return [(int(r["ts"]), float(r["value"])) for r in rows]

    def metric_baseline(self, service: str, metric: str, start: int, minutes: int = 60) -> float | None:
        with self.connect() as conn:
            row = conn.execute(
                "SELECT AVG(value) AS v, COUNT(*) AS n FROM metrics "
                "WHERE service_name=? AND metric=? AND ts>=? AND ts<?",
                (service, metric, start - minutes * 60, start),
            ).fetchone()
        if not row or not row["n"]:
            return None
        return float(row["v"])

    # ---------- logs ----------
    def search_logs(
        self, *, service: str | None, level: str | None, keyword: str | None,
        trace_id: str | None, start: int, end: int, limit: int,
    ) -> list[dict[str, Any]]:
        clauses = ["ts >= ?", "ts <= ?"]
        params: list[Any] = [start, end]
        if service:
            clauses.append("service_name = ?")
            params.append(service)
        if level:
            clauses.append("UPPER(level) = ?")
            params.append(level.upper())
        if trace_id:
            clauses.append("trace_id = ?")
            params.append(trace_id)
        if keyword:
            clauses.append(
                "(message LIKE ? OR uri LIKE ? OR req_params LIKE ? OR res_body LIKE ? OR biz_code LIKE ?)"
            )
            like = f"%{keyword}%"
            params.extend([like] * 5)
        where = " AND ".join(clauses)
        params.append(limit)
        with self.connect() as conn:
            rows = conn.execute(
                f"SELECT * FROM access_log WHERE {where} ORDER BY ts DESC LIMIT ?", params
            ).fetchall()
        return [dict(r) for r in rows]

    def log_signatures(
        self, *, service: str | None, keyword: str | None, start: int, end: int, limit: int = 12,
    ) -> list[dict[str, Any]]:
        clauses = ["ts >= ?", "ts <= ?"]
        params: list[Any] = [start, end]
        if service:
            clauses.append("service_name = ?")
            params.append(service)
        if keyword:
            clauses.append("(message LIKE ? OR uri LIKE ? OR req_params LIKE ? OR res_body LIKE ?)")
            like = f"%{keyword}%"
            params.extend([like] * 4)
        where = " AND ".join(clauses)
        params.append(limit)
        with self.connect() as conn:
            rows = conn.execute(
                f"SELECT message, level, http_status, COUNT(*) AS count, "
                f"MIN(ts) AS first_ts, MAX(ts) AS last_ts, MIN(trace_id) AS sample_trace "
                f"FROM access_log WHERE {where} GROUP BY message, level, http_status "
                f"ORDER BY count DESC LIMIT ?",
                params,
            ).fetchall()
        return [dict(r) for r in rows]

    def count_logs(self, *, service: str | None, keyword: str | None, start: int, end: int,
                   level: str | None = None, trace_id: str | None = None) -> int:
        clauses = ["ts >= ?", "ts <= ?"]
        params: list[Any] = [start, end]
        if service:
            clauses.append("service_name = ?")
            params.append(service)
        if level:
            clauses.append("UPPER(level) = ?")
            params.append(level.upper())
        if trace_id:
            clauses.append("trace_id = ?")
            params.append(trace_id)
        if keyword:
            clauses.append("(message LIKE ? OR uri LIKE ? OR req_params LIKE ? OR res_body LIKE ?)")
            like = f"%{keyword}%"
            params.extend([like] * 4)
        with self.connect() as conn:
            row = conn.execute(
                "SELECT COUNT(*) AS c FROM access_log WHERE " + " AND ".join(clauses), params
            ).fetchone()
        return int(row["c"]) if row else 0

    # ---------- traces ----------
    def get_spans(self, trace_id: str) -> list[dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM spans WHERE trace_id=? ORDER BY start_ts, duration_ms", (trace_id,)
            ).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d["attributes"] = json.loads(d.get("attributes") or "{}")
            out.append(d)
        return out

    # ---------- deployments ----------
    def list_deployments(self, service: str | None, since: int, until: int) -> list[dict[str, Any]]:
        clauses = ["deployed_at >= ?", "deployed_at <= ?"]
        params: list[Any] = [since, until]
        if service:
            clauses.append("service_name = ?")
            params.append(service)
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM deployments WHERE " + " AND ".join(clauses) +
                " ORDER BY deployed_at DESC", params,
            ).fetchall()
        return [dict(r) for r in rows]

    # ---------- knowledge / memory ----------
    def all_runbooks(self) -> list[dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute("SELECT * FROM runbooks ORDER BY id").fetchall()
        return [dict(r) for r in rows]

    def all_memories(self) -> list[dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM episodic_memory ORDER BY seen_count DESC, last_seen DESC"
            ).fetchall()
        return [dict(r) for r in rows]

    def upsert_memory(
        self, *, fingerprint: str, external_id: str, service: str, category: str, symptom: str,
        root_cause: str, fix: str, tags: str, source: str, source_session: str,
        confidence: float, verified: bool,
    ) -> tuple[int, int]:
        now = now_epoch()
        with self.connect() as conn:
            row = conn.execute(
                "SELECT id, seen_count FROM episodic_memory WHERE fingerprint=?", (fingerprint,)
            ).fetchone()
            if row:
                conn.execute(
                    "UPDATE episodic_memory SET seen_count=seen_count+1, last_seen=?, confidence=?, "
                    "verified=MAX(verified, ?) WHERE id=?",
                    (now, confidence, int(verified), row["id"]),
                )
                return int(row["id"]), int(row["seen_count"]) + 1
            cur = conn.execute(
                "INSERT INTO episodic_memory(fingerprint,external_id,service,category,symptom,"
                "root_cause,fix,tags,source,source_session,confidence,verified,seen_count,"
                "created_at,last_seen) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (fingerprint, external_id, service, category, symptom, root_cause, fix, tags,
                 source, source_session, confidence, int(verified), 1, now, now),
            )
            return int(cur.lastrowid), 1

    # ---------- tool pointers ----------
    def save_tool_result(self, session_id: str, call_id: str, content: str) -> str:
        with self.connect() as conn:
            cur = conn.execute(
                "INSERT INTO tool_results(session_id,call_id,content,created_at) VALUES(?,?,?,?)",
                (session_id, call_id, content, now_epoch()),
            )
            rid = int(cur.lastrowid)
        return f"toolres://{rid}"

    def get_tool_result(self, pointer: str) -> str | None:
        if not pointer.startswith("toolres://"):
            return None
        try:
            rid = int(pointer.split("://", 1)[1])
        except ValueError:
            return None
        with self.connect() as conn:
            row = conn.execute("SELECT content FROM tool_results WHERE id=?", (rid,)).fetchone()
        return row["content"] if row else None

    # ---------- tickets ----------
    def insert_ticket(self, session_id: str, title: str, description: str, severity: str) -> int:
        with self.connect() as conn:
            cur = conn.execute(
                "INSERT INTO tickets(session_id,title,description,severity,status,created_at) "
                "VALUES(?,?,?,?,?,?)",
                (session_id, title, description, severity, "open", now_epoch()),
            )
            return int(cur.lastrowid)

    # ---------- findings ----------
    def upsert_finding(self, finding: dict[str, Any]) -> None:
        with self.connect() as conn:
            conn.execute(
                "INSERT INTO findings(id,created_at,service,severity,status,title,summary,"
                "evidence,session_id,diagnosis) VALUES(?,?,?,?,?,?,?,?,?,?) "
                "ON CONFLICT(id) DO UPDATE SET status=excluded.status, summary=excluded.summary, "
                "evidence=excluded.evidence, session_id=COALESCE(excluded.session_id, findings.session_id), "
                "diagnosis=COALESCE(excluded.diagnosis, findings.diagnosis)",
                (
                    finding["id"], int(finding.get("created_at") or now_epoch()),
                    finding["service"], finding.get("severity", "P2"),
                    finding.get("status", "open"), finding.get("title", ""),
                    finding.get("summary", ""),
                    json.dumps(finding.get("evidence") or [], ensure_ascii=False),
                    finding.get("session_id"),
                    json.dumps(finding["diagnosis"], ensure_ascii=False)
                    if finding.get("diagnosis") else None,
                ),
            )

    def list_findings(self, limit: int = 50) -> list[dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM findings ORDER BY created_at DESC LIMIT ?", (limit,)
            ).fetchall()
        out = []
        for row in rows:
            d = dict(row)
            d["evidence"] = json.loads(d.get("evidence") or "[]")
            d["diagnosis"] = json.loads(d["diagnosis"]) if d.get("diagnosis") else None
            out.append(d)
        return out

    def get_finding(self, finding_id: str) -> dict[str, Any] | None:
        with self.connect() as conn:
            row = conn.execute("SELECT * FROM findings WHERE id=?", (finding_id,)).fetchone()
        if not row:
            return None
        d = dict(row)
        d["evidence"] = json.loads(d.get("evidence") or "[]")
        d["diagnosis"] = json.loads(d["diagnosis"]) if d.get("diagnosis") else None
        return d

    def stats(self) -> dict[str, int]:
        with self.connect() as conn:
            out = {}
            for table in ("services", "access_log", "metrics", "deployments", "spans",
                          "runbooks", "episodic_memory", "findings"):
                out[table] = int(conn.execute(f"SELECT COUNT(*) AS c FROM {table}").fetchone()["c"])
        return out
