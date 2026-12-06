from __future__ import annotations

import hashlib
import json
import re
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx
import yaml

from tracepilot.config import Settings, SpringSettings
from tracepilot.data.db import Database, TZ, now_epoch, to_epoch, to_iso

CATALOG_VERSION = "spring-catalog-v1"
_IDENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_METRICS = (
    "pv", "qps", "error_rate", "error_count", "http_5xx", "http_4xx",
    "slow_count", "p95", "p99", "avg", "success_rate",
)


class ClickHouseError(RuntimeError):
    pass


class ClickHouseClient:
    """Read-only ClickHouse HTTP client.

    The bundled ``devops_agent`` user has ``readonly=1`` and SELECT-only grants;
    this client additionally keeps queries parameterised and bounded.
    """

    def __init__(self, cfg: SpringSettings):
        self.cfg = cfg
        self.url = cfg.clickhouse_url.rstrip("/")
        if not _IDENT.match(cfg.clickhouse_database):
            raise ClickHouseError("invalid ClickHouse database name")
        self.database = cfg.clickhouse_database

    def query(self, sql: str, params: dict[str, Any] | None = None) -> list[dict[str, Any]]:
        query_params = {
            "database": self.database,
            "default_format": "JSON",
        }
        for key, value in (params or {}).items():
            query_params[f"param_{key}"] = str(value)
        try:
            resp = httpx.post(
                self.url,
                params=query_params,
                content=sql.encode("utf-8"),
                auth=(self.cfg.clickhouse_user, self.cfg.clickhouse_password),
                timeout=self.cfg.timeout_seconds,
            )
        except httpx.HTTPError as exc:
            raise ClickHouseError(f"ClickHouse 连接失败: {exc}") from exc
        if resp.status_code >= 400:
            raise ClickHouseError(
                f"ClickHouse 查询失败 HTTP {resp.status_code}: {resp.text[:400]}"
            )
        try:
            return list(resp.json().get("data") or [])
        except ValueError as exc:
            raise ClickHouseError(f"ClickHouse 返回非 JSON: {resp.text[:200]}") from exc

    def ping(self) -> bool:
        try:
            self.query("SELECT 1 AS ok")
            return True
        except ClickHouseError:
            return False

    def metric_rows(self, log_name: str, minutes: int, bucket_seconds: int) -> list[dict[str, Any]]:
        if not _IDENT.match(log_name):
            raise ClickHouseError("invalid service name")
        bucket_seconds = max(30, min(int(bucket_seconds), 3600))
        minutes = max(1, min(int(minutes), 24 * 60))
        sql = f"""
            SELECT toUnixTimestamp(toStartOfInterval(timestamp, INTERVAL {bucket_seconds} SECOND)) AS ts,
                   count() AS pv,
                   countIf(http_status >= 400 OR (biz_code IS NOT NULL AND biz_code != '0')) AS errs,
                   countIf(http_status >= 500) AS http_5xx,
                   countIf(http_status >= 400 AND http_status < 500) AS http_4xx,
                   countIf(cost_ms > {{slow:UInt32}}) AS slow_count,
                   quantile(0.95)(cost_ms) AS p95,
                   quantile(0.99)(cost_ms) AS p99,
                   avg(cost_ms) AS avg_ms
            FROM access_log
            WHERE service_name = {{svc:String}}
              AND timestamp >= now() - INTERVAL {minutes} MINUTE
            GROUP BY ts
            ORDER BY ts
        """
        return self.query(
            sql, {"svc": log_name, "slow": self.cfg.slow_request_ms}
        )

    def log_rows(self, log_name: str, minutes: int, limit: int) -> list[dict[str, Any]]:
        if not _IDENT.match(log_name):
            raise ClickHouseError("invalid service name")
        minutes = max(1, min(int(minutes), 24 * 60))
        limit = max(1, min(int(limit), 50_000))
        sql = f"""
            SELECT toUnixTimestamp64Milli(timestamp) AS ts_ms,
                   trace_id, service_name, client_ip, method, uri, cost_ms,
                   http_status, biz_code, req_params, res_body, level
            FROM access_log
            WHERE service_name = {{svc:String}}
              AND timestamp >= now() - INTERVAL {minutes} MINUTE
            ORDER BY timestamp DESC
            LIMIT {limit}
        """
        return self.query(sql, {"svc": log_name})


def _load_yaml(path: Path, key: str) -> list[dict[str, Any]]:
    if not path.is_file():
        return []
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    return list(data.get(key) or [])


def _catalog_dir(settings: Settings) -> Path:
    return settings.spring.config_path.parent


def ensure_catalog(db: Database, settings: Settings) -> None:
    """Load service topology, runbooks, historical incidents and deployments."""
    db.init_schema()
    services = settings.spring.services()
    base = _catalog_dir(settings)
    runbooks = _load_yaml(base / "runbooks.yaml", "runbooks")
    incidents = _load_yaml(base / "incidents.yaml", "incidents")
    deployments = _load_yaml(base / "deployments.yaml", "deployments")

    with db.connect() as conn:
        for svc in services:
            conn.execute(
                "INSERT INTO services(name,tier,owner,description,dependencies) "
                "VALUES(?,?,?,?,?) ON CONFLICT(name) DO UPDATE SET "
                "tier=excluded.tier, owner=excluded.owner, description=excluded.description, "
                "dependencies=excluded.dependencies",
                (
                    svc["name"], int(svc.get("tier", 2)), svc.get("owner", ""),
                    svc.get("description", ""), json.dumps(svc.get("dependencies") or []),
                ),
            )
        for rb in runbooks:
            conn.execute(
                "INSERT INTO runbooks(id,title,tags,content) VALUES(?,?,?,?) "
                "ON CONFLICT(id) DO UPDATE SET title=excluded.title, tags=excluded.tags, "
                "content=excluded.content",
                (rb["id"], rb.get("title", ""), json.dumps(rb.get("tags") or []), rb.get("content", "")),
            )
        for inc in incidents:
            fingerprint = hashlib.sha1(
                f"{inc.get('service')}|{inc.get('category')}|{inc.get('symptom')}".encode("utf-8")
            ).hexdigest()
            ts = now_epoch()
            conn.execute(
                "INSERT INTO episodic_memory(fingerprint,external_id,service,category,symptom,"
                "root_cause,fix,tags,source,source_session,confidence,verified,seen_count,"
                "created_at,last_seen) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?) "
                "ON CONFLICT(fingerprint) DO UPDATE SET external_id=excluded.external_id, "
                "service=excluded.service, category=excluded.category, symptom=excluded.symptom, "
                "root_cause=excluded.root_cause, fix=excluded.fix, tags=excluded.tags, "
                "confidence=excluded.confidence, verified=excluded.verified, "
                "last_seen=excluded.last_seen",
                (
                    fingerprint, inc.get("id"), inc.get("service", "unknown"),
                    inc.get("category", "unknown"), inc.get("symptom", ""),
                    inc.get("root_cause", ""), json.dumps(inc.get("fix") or [], ensure_ascii=False)
                    if isinstance(inc.get("fix"), list) else str(inc.get("fix") or ""),
                    json.dumps(inc.get("tags") or []), "historical",
                    None, float(inc.get("confidence", 0.8)),
                    int(bool(inc.get("verified", True))), 1, ts, ts,
                ),
            )
        conn.execute("DELETE FROM deployments")
        for dep in deployments:
            deployed_at = to_epoch(dep.get("deployed_at"))
            conn.execute(
                "INSERT INTO deployments(service_name,version,deployed_at,deployed_at_iso,"
                "operator,summary) VALUES(?,?,?,?,?,?)",
                (
                    dep.get("service", ""), dep.get("version", ""), deployed_at,
                    to_iso(deployed_at), dep.get("operator", "release"), dep.get("summary", ""),
                ),
            )
    db.set_meta("seed_version", CATALOG_VERSION)
    db.set_meta("spring_catalog", str(settings.spring.config_path))


def _insert_metrics(conn, service: str, rows: list[dict[str, Any]], bucket_seconds: int) -> int:
    count = 0
    for row in rows:
        ts = int(row["ts"])
        pv = int(row.get("pv") or 0)
        errs = int(row.get("errs") or 0)
        values = {
            "pv": pv,
            "api_calls": pv,
            "qps": round(pv / max(bucket_seconds, 1), 4),
            "error_rate": round(errs / pv, 6) if pv else 0.0,
            "success_rate": round(1 - errs / pv, 6) if pv else 1.0,
            "error_count": errs,
            "http_5xx": int(row.get("http_5xx") or 0),
            "http_4xx": int(row.get("http_4xx") or 0),
            "slow_count": int(row.get("slow_count") or 0),
            "p95": round(float(row.get("p95") or 0), 3),
            "p99": round(float(row.get("p99") or 0), 3),
            "avg": round(float(row.get("avg_ms") or 0), 3),
        }
        for metric, value in values.items():
            conn.execute(
                "INSERT INTO metrics(service_name,metric,ts,value) VALUES(?,?,?,?)",
                (service, metric, ts, value),
            )
            count += 1
    return count


def _insert_logs(conn, service: str, rows: list[dict[str, Any]]) -> int:
    count = 0
    for row in rows:
        ts_ms = int(row.get("ts_ms") or 0)
        if not ts_ms:
            continue
        ts = ts_ms // 1000
        status = int(row.get("http_status") or 0)
        biz_code = "" if row.get("biz_code") is None else str(row.get("biz_code"))
        level = str(row.get("level") or "").upper()
        if not level:
            level = "ERROR" if status >= 500 or (biz_code not in ("", "0")) else (
                "WARN" if status >= 400 else "INFO"
            )
        body = str(row.get("res_body") or "")[:500]
        message = (
            f"{row.get('method', '')} {row.get('uri', '')} -> {status}"
            f" ({int(row.get('cost_ms') or 0)}ms)"
            + (f" {body}" if body else "")
        )
        conn.execute(
            "INSERT INTO access_log(ts,timestamp,service_name,level,trace_id,client_ip,method,"
            "uri,cost_ms,http_status,biz_code,message,req_params,res_body) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                ts, to_iso(ts), service, level, str(row.get("trace_id") or ""),
                str(row.get("client_ip") or ""), str(row.get("method") or ""),
                str(row.get("uri") or ""), int(row.get("cost_ms") or 0), status,
                biz_code, message,
                str(row.get("req_params") or ""), str(row.get("res_body") or ""),
            ),
        )
        count += 1
    return count


def _insert_spans(conn, logs: list[dict[str, Any]], dependencies: dict[str, list[str]]) -> int:
    by_trace: dict[str, list[dict[str, Any]]] = {}
    for row in logs:
        trace_id = str(row.get("trace_id") or "")
        if trace_id:
            by_trace.setdefault(trace_id, []).append(row)

    inserted = 0
    for trace_id, rows in by_trace.items():
        services = {str(r.get("service_name") or "") for r in rows}
        roots = {
            svc for svc in services
            if not any(svc in (dependencies.get(other) or []) for other in services if other != svc)
        }
        root_service = "topbiz" if "topbiz" in roots else (
            next(iter(roots)) if roots else min(services)
        )
        root_span_id = None
        spans = []
        for idx, row in enumerate(rows):
            ts_ms = int(row.get("ts_ms") or 0)
            service = str(row.get("service_name") or "")
            span_id = hashlib.sha1(
                f"{trace_id}|{service}|{ts_ms}|{row.get('uri')}|{idx}".encode("utf-8")
            ).hexdigest()[:16]
            if root_span_id is None and service == root_service:
                root_span_id = span_id
            status = int(row.get("http_status") or 0)
            biz_code = "" if row.get("biz_code") is None else str(row.get("biz_code"))
            is_error = status >= 400 or biz_code not in ("", "0")
            spans.append((span_id, row, service, is_error))
        root_span_id = root_span_id or spans[0][0]
        for span_id, row, service, is_error in spans:
            parent = None if span_id == root_span_id else root_span_id
            error_message = (
                str(row.get("res_body") or "")[:300] or f"HTTP {row.get('http_status')}"
            ) if is_error else None
            attributes = json.dumps(
                {
                    "method": row.get("method"), "uri": row.get("uri"),
                    "http_status": row.get("http_status"), "biz_code": row.get("biz_code"),
                    "client_ip": row.get("client_ip"), "level": row.get("level"),
                    "trace_id": trace_id,
                },
                ensure_ascii=False,
            )
            conn.execute(
                "INSERT OR REPLACE INTO spans(trace_id,span_id,parent_span_id,service_name,"
                "operation,start_ts,duration_ms,status,error_message,attributes) "
                "VALUES(?,?,?,?,?,?,?,?,?,?)",
                (
                    trace_id, span_id, parent, service,
                    f"{row.get('method', '')} {row.get('uri', '')}".strip(),
                    int(row.get("ts_ms") or 0), int(row.get("cost_ms") or 0),
                    "error" if is_error else "ok", error_message, attributes,
                ),
            )
            inserted += 1
    return inserted


def sync(
    settings: Settings,
    db: Database | None = None,
    *,
    minutes: int | None = None,
    bucket_seconds: int | None = None,
    max_logs: int | None = None,
) -> dict[str, Any]:
    """Pull a rolling window of ClickHouse access logs into the Agent evidence DB."""
    cfg = settings.spring
    minutes = int(minutes or cfg.sync_minutes)
    bucket_seconds = int(bucket_seconds or cfg.sync_bucket_seconds)
    max_logs = int(max_logs or cfg.max_logs)
    db = db or Database(settings.db_path)
    ensure_catalog(db, settings)
    client = ClickHouseClient(cfg)
    started = time.time()
    start = now_epoch() - minutes * 60

    with db.connect() as conn:
        conn.execute("DELETE FROM metrics WHERE ts >= ?", (start,))
        conn.execute("DELETE FROM access_log WHERE ts >= ?", (start,))
        conn.execute("DELETE FROM spans WHERE start_ts >= ?", (start * 1000,))

    metrics_count = 0
    logs_count = 0
    all_logs: list[dict[str, Any]] = []
    dependencies = {
        s["name"]: list(s.get("dependencies") or []) for s in cfg.services()
    }
    per_service = max(1, max_logs // max(len(cfg.services()), 1))
    for svc in cfg.services():
        name = svc["name"]
        log_name = svc.get("log_name") or name
        metric_rows = client.metric_rows(log_name, minutes, bucket_seconds)
        log_rows = client.log_rows(log_name, minutes, per_service)
        with db.connect() as conn:
            metrics_count += _insert_metrics(conn, name, metric_rows, bucket_seconds)
            logs_count += _insert_logs(conn, name, log_rows)
        for row in log_rows:
            row["service_name"] = name
        all_logs.extend(log_rows)

    with db.connect() as conn:
        spans_count = _insert_spans(conn, all_logs, dependencies)

    db.set_meta("last_sync", str(now_epoch()))
    db.set_meta("last_sync_window_minutes", str(minutes))
    return {
        "ok": True,
        "services": len(cfg.services()),
        "metrics": metrics_count,
        "logs": logs_count,
        "spans": spans_count,
        "window_minutes": minutes,
        "bucket_seconds": bucket_seconds,
        "duration_ms": int((time.time() - started) * 1000),
        "synced_at": datetime.now(TZ).isoformat(timespec="seconds"),
    }
