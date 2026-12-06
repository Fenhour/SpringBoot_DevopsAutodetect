from __future__ import annotations

import hashlib
import json
import random
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from tracepilot.data.catalog import (
    BASE_VALUES,
    HISTORICAL_INCIDENTS,
    RUNBOOKS,
    SERVICE_METRICS,
    SERVICES,
)
from tracepilot.data.db import SEED_VERSION, Database, TZ, to_epoch, to_iso
from tracepilot.data.scenarios import SCENARIOS, trace_id_for


def _rng(seed_text: str) -> random.Random:
    return random.Random(hashlib.md5(seed_text.encode()).hexdigest())


def _clamp(metric: str, value: float) -> float:
    if metric in {"error_rate", "cpu_usage", "mem_usage", "db_pool_used", "http_429_rate",
                  "http_401_rate", "http_502_rate", "dns_error_rate", "disk_usage",
                  "write_error_rate"}:
        return max(0.0, min(1.0, value))
    if metric == "tls_cert_days_left":
        return max(0.0, value)
    if metric in {"restart_count", "kafka_lag"}:
        return max(0.0, round(value))
    return max(0.0, value)


def _round(metric: str, value: float) -> float:
    if metric in {"restart_count", "tls_cert_days_left"}:
        return float(round(value))
    if metric in {"qps", "p95_latency_ms", "p99_latency_ms", "redis_latency_ms",
                  "clickhouse_query_p95_ms", "db_lock_wait_ms", "kafka_lag"}:
        return round(value, 1)
    return round(value, 4)


def _generate_metrics(conn, scenario: dict[str, Any], start: int, duration_min: int) -> None:
    rng = _rng(scenario["case_id"] + ":metrics")
    end = start + duration_min * 60
    baseline_start = start - 120 * 60
    step = 180  # 3-minute resolution keeps the fixture DB small
    anomalies = {
        (a[0], a[1]): {"peak": float(a[2]), "pattern": a[3], "offset": int(a[4])}
        for a in scenario.get("anomalies", [])
    }
    rows = []
    for service, metrics in SERVICE_METRICS.items():
        factor = 0.9 + (int(hashlib.md5(service.encode()).hexdigest()[:4], 16) % 20) / 100
        for metric in metrics:
            base = BASE_VALUES.get(metric, 1.0) * factor
            anomaly = anomalies.get((service, metric))
            for ts in range(baseline_start, end + 1, step):
                value = base * (1 + rng.uniform(-0.05, 0.05))
                if anomaly and ts >= start + anomaly["offset"] * 60:
                    elapsed = max(0, ts - (start + anomaly["offset"] * 60))
                    pattern = anomaly["pattern"]
                    if pattern in {"step_up", "step_down"}:
                        progress = 1.0
                    elif pattern == "spike":
                        progress = min(1.0, elapsed / 300.0)
                    else:
                        progress = min(1.0, elapsed / max(duration_min * 60, 1))
                    value = base + (anomaly["peak"] - base) * progress
                    value += (anomaly["peak"] - base) * rng.uniform(-0.015, 0.015)
                value = _round(metric, _clamp(metric, value))
                rows.append((service, metric, ts, value))
    conn.executemany(
        "INSERT INTO metrics(service_name,metric,ts,value) VALUES(?,?,?,?)", rows
    )


def _generate_logs(conn, scenario: dict[str, Any], start: int, duration_min: int) -> None:
    rng = _rng(scenario["case_id"] + ":logs")
    end = start + duration_min * 60
    error_traces = [trace_id_for(scenario["case_id"])] + [
        hashlib.md5(f"{scenario['case_id']}:error:{i}".encode()).hexdigest() for i in range(1, 3)
    ]
    normal_traces = [
        hashlib.md5(f"{scenario['case_id']}:normal:{i}".encode()).hexdigest() for i in range(5)
    ]
    rows = []
    for template in scenario.get("logs", []):
        count = int(template.get("count", 1))
        span = max(end - start - 120, 60)
        for i in range(count):
            offset = 60 + int(span * (i + 0.5) / count) + rng.randint(-20, 20)
            ts = start + max(30, min(offset, duration_min * 60 - 30))
            level = template["level"].upper()
            trace_id = error_traces[i % len(error_traces)] if level in {"ERROR", "WARN"} \
                else normal_traces[i % len(normal_traces)]
            ip = (f"10.20.{rng.randint(0, 40)}.{rng.randint(2, 250)}"
                  if i % 5 else f"203.0.113.{rng.randint(2, 250)}")
            rows.append((
                int(ts), to_iso(ts), template["service"], level, trace_id, ip,
                template.get("method", "GET"), template.get("uri", "/"),
                int(template.get("cost_ms", 100) * (1 + rng.uniform(-0.08, 0.08))),
                int(template.get("status", 200)), str(template.get("biz_code", "0")),
                template["message"],
                json.dumps(template.get("req_params"), ensure_ascii=False)
                if template.get("req_params") is not None else None,
                json.dumps(template.get("res_body"), ensure_ascii=False)
                if template.get("res_body") is not None else None,
            ))
    conn.executemany(
        "INSERT INTO access_log(ts,timestamp,service_name,level,trace_id,client_ip,method,uri,"
        "cost_ms,http_status,biz_code,message,req_params,res_body) "
        "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        rows,
    )


def _span_id(case_id: str, name: str) -> str:
    return hashlib.md5(f"span:{case_id}:{name}".encode()).hexdigest()[:16]


def _generate_traces(conn, scenario: dict[str, Any], start: int, duration_min: int) -> None:
    case_id = scenario["case_id"]
    service = scenario["service"]
    svc = next((s for s in SERVICES if s["name"] == service), None)
    dependency = (svc["dependencies"][0] if svc and svc["dependencies"] else "internal")
    error_traces = [trace_id_for(case_id)] + [
        hashlib.md5(f"{case_id}:error:{i}".encode()).hexdigest() for i in range(1, 3)
    ]
    rows = []
    for ti, trace_id in enumerate(error_traces):
        base_ms = (start + (10 + ti * 4) * 60) * 1000
        gw = _span_id(case_id, f"gw{ti}")
        bff = _span_id(case_id, f"bff{ti}")
        svc_span = _span_id(case_id, f"svc{ti}")
        dep = _span_id(case_id, f"dep{ti}")
        rows.extend([
            (trace_id, gw, None, "gateway", f"HTTP {scenario.get('method', 'GET')} /api/v1/...",
             base_ms, 3300 + ti * 120, "error",
             "upstream returned 5xx / handshake failure",
             json.dumps({"http.status_code": 502, "peer.service": "bff-service"}, ensure_ascii=False)),
            (trace_id, bff, gw, "bff-service", "proxy -> " + service,
             base_ms + 8, 3150 + ti * 110, "error",
             "upstream 5xx", json.dumps({"peer.service": service}, ensure_ascii=False)),
            (trace_id, svc_span, bff, service, "handle request",
             base_ms + 18, 3000 + ti * 100, "error",
             scenario["trace_error_message"],
             json.dumps({"http.status_code": 500, "error.type": scenario["category"]},
                        ensure_ascii=False)),
            (trace_id, dep, svc_span, dependency, "dependency call",
             base_ms + 120, 2800 + ti * 90, "error",
             scenario["trace_error_message"],
             json.dumps({"peer.service": dependency, "db.statement": "SELECT ... LIMIT 100"},
                        ensure_ascii=False)),
        ])
    for ni in range(2):
        trace_id = hashlib.md5(f"{case_id}:normal-trace:{ni}".encode()).hexdigest()
        base_ms = (start + (5 + ni * 7) * 60) * 1000
        gw = _span_id(case_id, f"ngw{ni}")
        bff = _span_id(case_id, f"nbff{ni}")
        svc_span = _span_id(case_id, f"nsvc{ni}")
        rows.extend([
            (trace_id, gw, None, "gateway", "HTTP GET /api/v1/...", base_ms, 95, "ok", None,
             json.dumps({"http.status_code": 200, "peer.service": "bff-service"})),
            (trace_id, bff, gw, "bff-service", "proxy", base_ms + 3, 82, "ok", None,
             json.dumps({"peer.service": service})),
            (trace_id, svc_span, bff, service, "handle request", base_ms + 7, 70, "ok", None,
             json.dumps({"http.status_code": 200})),
        ])
    conn.executemany(
        "INSERT INTO spans(trace_id,span_id,parent_span_id,service_name,operation,start_ts,"
        "duration_ms,status,error_message,attributes) VALUES(?,?,?,?,?,?,?,?,?,?)",
        rows,
    )


def _category_from_tags(tags: str) -> str:
    t = tags.lower()
    if "connection-pool" in t:
        return "resource_exhaustion"
    if "deploy" in t:
        return "bad_deployment"
    if "clickhouse" in t or "slow-query" in t:
        return "slow_dependency"
    if "redis" in t:
        return "dependency_degradation"
    if "oom" in t or "memory-leak" in t:
        return "memory_leak"
    if "rate-limit" in t:
        return "misconfiguration"
    if "tls" in t or "certificate" in t:
        return "certificate_expiry"
    if "dns" in t:
        return "network_dns"
    if "lock" in t:
        return "database_lock"
    if "disk" in t:
        return "capacity"
    return "unknown"


def _fingerprint(service: str, category: str, root_cause: str) -> str:
    return hashlib.md5(f"{service}|{category}|{root_cause[:80]}".encode()).hexdigest()


def _insert_catalog(db: Database) -> None:
    with db.connect() as conn:
        conn.executemany(
            "INSERT OR REPLACE INTO services(name,tier,owner,description,dependencies) "
            "VALUES(?,?,?,?,?)",
            [(s["name"], s["tier"], s["owner"], s["description"],
              json.dumps(s["dependencies"], ensure_ascii=False)) for s in SERVICES],
        )
        conn.executemany(
            "INSERT OR REPLACE INTO runbooks(id,title,tags,content) VALUES(?,?,?,?)",
            [(r["id"], r["title"], ",".join(r["tags"]), r["content"]) for r in RUNBOOKS],
        )
        now = to_epoch("2026-06-01T00:00:00+08:00")
        for h in HISTORICAL_INCIDENTS:
            category = _category_from_tags(h["tags"])
            conn.execute(
                "INSERT OR IGNORE INTO episodic_memory("
                "fingerprint,external_id,service,category,symptom,root_cause,fix,tags,source,"
                "source_session,confidence,verified,seen_count,created_at,last_seen) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (_fingerprint(h["service"], category, h["root_cause"]), h["id"], h["service"], category,
                 f"{h['title']}：{h['symptom']}", h["root_cause"], h["fix"], h["tags"],
                 "seed", "seed", 1.0, 1, 1, to_epoch(h["date"] + "T00:00:00+08:00"), now),
            )


def _insert_scenario(db: Database, scenario: dict[str, Any]) -> None:
    start = to_epoch(scenario["window_start"])
    duration = int(scenario.get("duration_min", 30))
    with db.connect() as conn:
        _generate_metrics(conn, scenario, start, duration)
        _generate_logs(conn, scenario, start, duration)
        _generate_traces(conn, scenario, start, duration)
        conn.executemany(
            "INSERT INTO deployments(service_name,version,deployed_at,deployed_at_iso,operator,summary) "
            "VALUES(?,?,?,?,?,?)",
            [(d["service"], d["version"], start + d["offset_min"] * 60,
              to_iso(start + d["offset_min"] * 60), d["operator"], d["summary"])
             for d in scenario.get("deployments", [])],
        )


def _write_cases(evals_dir: Path) -> None:
    evals_dir.mkdir(parents=True, exist_ok=True)
    lines = []
    for s in SCENARIOS:
        start = to_epoch(s["window_start"])
        end = start + int(s.get("duration_min", 30)) * 60
        case = {
            "id": s["case_id"],
            "incident_id": s["incident_id"],
            "title": s["title"],
            "task": s["task"],
            "kind": (s.get("expected") or {}).get("kind", "probabilistic"),
            "difficulty": s.get("difficulty", "medium"),
            "origin": s.get("origin", ""),
            "window_start": s["window_start"],
            "window_end": to_iso(end),
            "expected": s["expected"],
            "replay": {**s.get("replay", {}), "trace_id": trace_id_for(s["case_id"])},
        }
        lines.append(json.dumps(case, ensure_ascii=False))
    (evals_dir / "cases.jsonl").write_text("\n".join(lines) + "\n", encoding="utf-8")


def seed(db_path: str | Path, evals_dir: str | Path, reset: bool = False) -> dict[str, int]:
    db = Database(db_path)
    evals = Path(evals_dir)
    if reset:
        db.reset()
    else:
        db.init_schema()
    if db.is_seeded():
        if not (evals / "cases.jsonl").is_file():
            _write_cases(evals)
        return db.stats()

    if reset:
        # reset() recreated the schema; catalog and scenarios are loaded below.
        pass
    _insert_catalog(db)
    for scenario in SCENARIOS:
        _insert_scenario(db, scenario)
    db.set_meta("seed_version", SEED_VERSION)
    db.set_meta("seeded_at", datetime.now(TZ).isoformat(timespec="seconds"))
    _write_cases(evals)
    return db.stats()


if __name__ == "__main__":
    import sys

    root = Path(__file__).resolve().parents[3]
    stats = seed(root / "data" / "tracepilot.db", root / "evals", reset="--reset" in sys.argv)
    print(json.dumps(stats, ensure_ascii=False, indent=2))
