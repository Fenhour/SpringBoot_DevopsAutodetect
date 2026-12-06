from __future__ import annotations

import math
import re
import sqlite3
from pathlib import Path
from typing import Any

from tracepilot.core.tools import ToolContext, ToolError
from tracepilot.data.db import now_epoch, to_epoch, to_iso

ALLOWED_TABLES = {
    "services", "access_log", "metrics", "deployments", "spans", "runbooks",
    "episodic_memory", "tickets", "tool_results", "findings",
}
WRITE_KEYWORDS = re.compile(
    r"\b(insert|update|delete|drop|alter|create|truncate|attach|detach|pragma|vacuum|"
    r"replace|grant|revoke|reindex|analyze)\b", re.IGNORECASE,
)
TABLE_REF = re.compile(r"\b(?:from|join)\s+([a-zA-Z_][a-zA-Z0-9_]*)", re.IGNORECASE)


def validate_readonly_sql(sql: str) -> str:
    text = (sql or "").strip()
    if not text:
        raise ToolError("SQL 不能为空")
    if ";" in text or "--" in text or "/*" in text or "*/" in text:
        raise ToolError("只读 SQL 不允许分号、注释或多语句")
    if not re.match(r"(?is)^select\b", text):
        raise ToolError("只允许 SELECT 查询")
    if WRITE_KEYWORDS.search(text):
        raise ToolError("只读 SQL 不允许写操作或元命令")
    tables = {t.lower() for t in TABLE_REF.findall(text)}
    if not tables:
        raise ToolError("查询必须引用白名单内的表")
    illegal = tables - ALLOWED_TABLES
    if illegal:
        raise ToolError(f"表 {sorted(illegal)} 不在只读白名单内；允许: {sorted(ALLOWED_TABLES)}")
    if "sqlite_master" in text.lower():
        raise ToolError("禁止访问 sqlite_master")
    return text


def execute_readonly(db_path: Path, sql: str, max_rows: int) -> dict[str, Any]:
    text = validate_readonly_sql(sql)
    uri = f"file:{Path(db_path).as_posix()}?mode=ro"
    conn = sqlite3.connect(uri, uri=True, timeout=10)
    conn.row_factory = sqlite3.Row
    try:
        cur = conn.execute(text)
        rows = cur.fetchmany(max_rows + 1)
        cols = [d[0] for d in (cur.description or [])]
        truncated = len(rows) > max_rows
        out = []
        for row in rows[:max_rows]:
            out.append({
                c: (v if isinstance(v, (int, float, str, type(None))) else str(v))
                for c, v in zip(cols, tuple(row))
            })
        return {"columns": cols, "rows": out, "row_count": len(out), "truncated": truncated}
    finally:
        conn.close()


def resolve_window(ctx: ToolContext, minutes: int, start: str | None,
                   end: str | None) -> tuple[int, int]:
    try:
        end_epoch = to_epoch(end) if end else (ctx.anchor_epoch or now_epoch())
        start_epoch = to_epoch(start) if start else end_epoch - minutes * 60
    except Exception as exc:
        raise ToolError(f"时间格式无法解析: {exc}") from exc
    if start_epoch > end_epoch:
        start_epoch, end_epoch = end_epoch, start_epoch
    return start_epoch, end_epoch


def _p95(values: list[float]) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    idx = min(len(ordered) - 1, max(0, math.ceil(len(ordered) * 0.95) - 1))
    return ordered[idx]


def query_metrics(args, ctx: ToolContext) -> dict[str, Any]:
    db = ctx.db
    svc = db.get_service(args.service)
    if not svc:
        names = [s["name"] for s in db.list_services()]
        raise ToolError(f"未知服务 {args.service}；可用服务: {', '.join(names)}")
    available = db.metrics_for_service(args.service)
    if args.metric not in available:
        raise ToolError(f"服务 {args.service} 没有指标 {args.metric}；可用: {', '.join(available)}")
    start, end = resolve_window(ctx, args.minutes, args.start, args.end)
    series = db.metric_series(args.service, args.metric, start, end)
    if not series:
        raise ToolError(f"{args.service}/{args.metric} 在 {to_iso(start)} ~ {to_iso(end)} 无数据")
    values = [v for _, v in series]
    baseline = db.metric_baseline(args.service, args.metric, start, minutes=60)
    if baseline is None:
        baseline = values[0]
    peak = max(values)
    trough = min(values)
    deviation = max(abs(peak - baseline), abs(trough - baseline))
    scale = max(abs(baseline), 0.01)
    anomaly = False
    if args.metric == "restart_count":
        anomaly = peak > 0
    elif args.metric == "tls_cert_days_left":
        anomaly = trough <= 7
    else:
        anomaly = deviation / scale >= 0.5 or deviation >= 0.05
    direction = "up" if abs(peak - baseline) >= abs(trough - baseline) else "down"
    threshold = max(scale * 0.3, 0.005)
    anomaly_start = None
    if anomaly:
        for ts, v in series:
            if abs(v - baseline) >= threshold:
                anomaly_start = ts
                break
    stride = max(1, math.ceil(len(series) / 60))
    points = [
        {"t": to_iso(ts), "v": round(v, 4)}
        for i, (ts, v) in enumerate(series)
        if i % stride == 0 or i == len(series) - 1
    ]
    return {
        "service": args.service,
        "metric": args.metric,
        "unit": _unit(args.metric),
        "window": {"start": to_iso(start), "end": to_iso(end)},
        "baseline": round(baseline, 4),
        "stats": {
            "min": round(trough, 4),
            "max": round(peak, 4),
            "avg": round(sum(values) / len(values), 4),
            "p95": round(_p95(values), 4),
            "last": round(values[-1], 4),
        },
        "anomaly": anomaly,
        "direction": direction if anomaly else "flat",
        "anomaly_start": to_iso(anomaly_start) if anomaly_start else None,
        "points": points,
        "note": "points 已降采样；baseline 取窗口前 60 分钟均值",
    }


METRIC_UNITS = {
    "qps": "req/s", "pv": "count", "api_calls": "count", "error_rate": "ratio",
    "success_rate": "ratio", "error_count": "count", "http_5xx": "count",
    "http_4xx": "count", "slow_count": "count", "p95": "ms", "p99": "ms",
    "avg": "ms", "max": "ms", "p95_latency_ms": "ms", "cpu_usage": "ratio",
    "mem_usage": "ratio", "db_pool_used": "ratio",
}


def _unit(metric: str) -> str:
    return METRIC_UNITS.get(metric, "")


def search_logs(args, ctx: ToolContext) -> dict[str, Any]:
    start, end = resolve_window(ctx, args.minutes, None, None)
    total = ctx.db.count_logs(
        service=args.service, keyword=args.keyword, start=start, end=end,
        level=args.level, trace_id=args.trace_id,
    )
    sigs = ctx.db.log_signatures(
        service=args.service, keyword=args.keyword, start=start, end=end, limit=10,
    )
    samples = ctx.db.search_logs(
        service=args.service, level=args.level, keyword=args.keyword,
        trace_id=args.trace_id, start=start, end=end, limit=min(args.limit, 20),
    )
    for s in sigs:
        s["message"] = s["message"][:300]
        s["first_ts"] = to_iso(s["first_ts"])
        s["last_ts"] = to_iso(s["last_ts"])
    for s in samples:
        s["timestamp"] = to_iso(s["ts"])
        s.pop("ts", None)
        s["message"] = s["message"][:500]
        for key in ("req_params", "res_body"):
            if s.get(key) and len(s[key]) > 800:
                s[key] = s[key][:800] + "...[truncated]"
    return {
        "window": {"start": to_iso(start), "end": to_iso(end)},
        "total_matches": total,
        "signatures": sigs,
        "samples": samples,
        "hint": "signatures 按出现次数排序；samples 最多 20 条，字段可能已脱敏。"
                "若要下钻单条链路，用 sample_trace 调 get_trace。",
    }


def get_trace(args, ctx: ToolContext) -> dict[str, Any]:
    spans = ctx.db.get_spans(args.trace_id)
    if not spans:
        raise ToolError(f"trace {args.trace_id} 不存在或无 span 数据")
    by_parent: dict[str | None, list[dict[str, Any]]] = {}
    by_id = {s["span_id"]: s for s in spans}
    for s in spans:
        parent = s["parent_span_id"] if s["parent_span_id"] in by_id else None
        by_parent.setdefault(parent, []).append(s)
    ordered: list[dict[str, Any]] = []

    def walk(parent: str | None, depth: int) -> None:
        for s in sorted(by_parent.get(parent, []), key=lambda x: x["start_ts"]):
            ordered.append({
                "depth": depth,
                "span_id": s["span_id"],
                "service": s["service_name"],
                "operation": s["operation"],
                "start": to_iso(s["start_ts"] / 1000),
                "duration_ms": s["duration_ms"],
                "status": s["status"],
                "error_message": (s["error_message"] or "")[:300] or None,
                "attributes": s["attributes"],
            })
            walk(s["span_id"], depth + 1)

    walk(None, 0)
    errors = [s for s in ordered if s["status"] == "error"]
    return {
        "trace_id": args.trace_id,
        "span_count": len(ordered),
        "duration_ms": max((s["duration_ms"] for s in ordered), default=0),
        "error_spans": errors[:8],
        "tree": ordered[:80],
        "note": "depth 表示调用层级；error_spans 是最深失败点，优先结合 error_message 定位。",
    }


def list_deployments(args, ctx: ToolContext) -> dict[str, Any]:
    end = ctx.anchor_epoch or now_epoch()
    start = end - args.minutes * 60
    rows = ctx.db.list_deployments(args.service, start, end)
    out = []
    for r in rows:
        minutes_before = int((end - r["deployed_at"]) / 60)
        out.append({
            "service": r["service_name"],
            "version": r["version"],
            "deployed_at": r["deployed_at_iso"],
            "minutes_before_anchor": minutes_before,
            "operator": r["operator"],
            "summary": r["summary"],
            "suspicious": minutes_before <= 60,
        })
    return {
        "window": {"start": to_iso(start), "end": to_iso(end)},
        "deployments": out,
        "note": "suspicious=true 表示发布发生在锚点前 60 分钟内，优先核对变更内容。",
    }


def get_service_topology(args, ctx: ToolContext) -> dict[str, Any]:
    svc = ctx.db.get_service(args.service)
    if not svc:
        names = [s["name"] for s in ctx.db.list_services()]
        raise ToolError(f"未知服务 {args.service}；可用服务: {', '.join(names)}")
    all_services = ctx.db.list_services()
    upstream = [s["name"] for s in all_services if args.service in s["dependencies"]]
    return {
        "service": svc["name"],
        "tier": svc["tier"],
        "owner": svc["owner"],
        "description": svc["description"],
        "downstream": svc["dependencies"],
        "upstream": upstream,
        "metrics": ctx.db.metrics_for_service(args.service),
    }


def list_metrics(args, ctx: ToolContext) -> dict[str, Any]:
    if args.service:
        if not ctx.db.get_service(args.service):
            raise ToolError(f"未知服务 {args.service}")
        return {"service": args.service, "metrics": ctx.db.metrics_for_service(args.service)}
    return {
        s["name"]: ctx.db.metrics_for_service(s["name"]) for s in ctx.db.list_services()
    }


def enumerate_services(args, ctx: ToolContext) -> dict[str, Any]:
    return {
        "services": [
            {"name": s["name"], "tier": s["tier"], "owner": s["owner"],
             "dependencies": s["dependencies"]}
            for s in ctx.db.list_services()
        ]
    }
