from __future__ import annotations

import hashlib
import time
from statistics import median
from typing import Any

from tracepilot.config import Settings
from tracepilot.data.db import Database, now_epoch, to_iso
from tracepilot.integrations.spring import sync
from tracepilot.runtime.session import AgentSession

LOOKBACK_MINUTES = 60
WINDOW_SECONDS = 300


def _series(db: Database, service: str, metric: str, start: int, end: int) -> list[tuple[int, float]]:
    return db.metric_series(service, metric, start, end)


def _split(series: list[tuple[int, float]]) -> tuple[list[float], list[float]]:
    if len(series) < 2:
        return [v for _, v in series], [v for _, v in series]
    mid = max(1, len(series) // 2)
    return [v for _, v in series[:mid]], [v for _, v in series[mid:]]


def detect(settings: Settings, db: Database | None = None) -> list[dict[str, Any]]:
    db = db or Database(settings.db_path)
    end = now_epoch()
    start = end - LOOKBACK_MINUTES * 60
    findings: list[dict[str, Any]] = []

    for svc in db.list_services():
        name = svc["name"]
        errs = _series(db, name, "error_rate", start, end)
        p95s = _series(db, name, "p95", start, end)
        qps = _series(db, name, "qps", start, end)
        if not errs and not p95s:
            continue

        err_base, err_cur = _split(errs)
        p95_base, p95_cur = _split(p95s)
        qps_base, qps_cur = _split(qps)
        evidence: list[dict[str, Any]] = []
        reasons: list[str] = []
        severity = "P3"

        err_peak = max(err_cur) if err_cur else 0.0
        err_ref = median(err_base) if err_base else 0.0
        if err_peak >= 0.05 and (err_ref <= 0.001 or err_peak >= err_ref * 2):
            severity = "P1" if err_peak >= 0.2 else "P2"
            reasons.append(f"错误率峰值 {err_peak:.2%}，基线 {err_ref:.2%}")
            evidence.append({
                "metric": "error_rate", "value": round(err_peak, 4),
                "baseline": round(err_ref, 4), "window": "最近 60 分钟",
            })

        p95_peak = max(p95_cur) if p95_cur else 0.0
        p95_ref = median(p95_base) if p95_base else 0.0
        if p95_peak >= max(1000.0, p95_ref * 2) and (not err_cur or err_peak < 0.05):
            severity = "P2" if severity == "P3" else severity
            reasons.append(f"P95 峰值 {p95_peak:.0f}ms，基线 {p95_ref:.0f}ms")
            evidence.append({
                "metric": "p95", "value": round(p95_peak, 2),
                "baseline": round(p95_ref, 2), "window": "最近 60 分钟",
            })

        qps_ref = median(qps_base) if qps_base else 0.0
        qps_cur_avg = sum(qps_cur) / len(qps_cur) if qps_cur else 0.0
        if qps_ref >= 1 and qps_cur_avg < qps_ref * 0.4:
            severity = "P2" if severity == "P3" else severity
            reasons.append(f"QPS 从 {qps_ref:.2f} 降至 {qps_cur_avg:.2f}")
            evidence.append({
                "metric": "qps", "value": round(qps_cur_avg, 2),
                "baseline": round(qps_ref, 2), "window": "最近 60 分钟",
            })

        if not reasons:
            continue

        bucket = end // WINDOW_SECONDS
        fingerprint = hashlib.sha1(f"{name}|{bucket}".encode("utf-8")).hexdigest()[:10]
        finding = {
            "id": f"F-{name}-{fingerprint}",
            "created_at": end,
            "service": name,
            "severity": severity,
            "status": "open",
            "title": f"{name} 指标异常：{reasons[0]}",
            "summary": "；".join(reasons),
            "evidence": evidence,
        }
        db.upsert_finding(finding)
        findings.append(finding)
    return findings


def _task_for(finding: dict[str, Any]) -> str:
    lines = [
        f"告警：{finding['service']} 在最近 60 分钟出现异常，请基于可观测性数据做根因诊断。",
        f"异常摘要：{finding['summary']}",
        "要求：先确认现象与异常起点，再核对日志、trace、发布记录和依赖；",
        "诊断必须给出根因服务、类别、严重度、置信度、至少 2 条证据和处置建议。",
    ]
    return "\n".join(lines)


def finding_case(finding: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": finding["id"],
        "incident_id": finding["id"],
        "title": finding["title"],
        "task": _task_for(finding),
        "difficulty": "detected",
        "kind": "probabilistic",
        "window_end": to_iso(finding.get("created_at") or now_epoch()),
    }


def diagnose_finding(settings: Settings, finding: dict[str, Any],
                     provider: str = "live") -> dict[str, Any]:
    case = finding_case(finding)
    session = AgentSession(
        settings=settings, provider=provider, case=case,
        session_id=f"finding-{finding['id']}",
    )
    result = session.run(case["task"])
    db = Database(settings.db_path)
    finding = dict(finding)
    finding["session_id"] = session.session_id
    finding["status"] = result.status
    finding["diagnosis"] = result.diagnosis
    db.upsert_finding(finding)
    return {
        "finding_id": finding["id"],
        "session_id": session.session_id,
        "status": result.status,
        "turns": result.turns,
        "cost_usd": round(result.cost_usd, 6),
        "diagnosis": result.diagnosis,
    }


def scan(settings: Settings, *, auto_diagnose: bool = False,
         provider: str = "live", sync_first: bool = True) -> dict[str, Any]:
    started = time.time()
    sync_result = None
    if sync_first:
        sync_result = sync(settings)
    findings = detect(settings)
    diagnoses = []
    if auto_diagnose:
        if not settings.llm.api_key:
            raise RuntimeError("自动诊断需要 TRACEPILOT_API_KEY / DEEPSEEK_API_KEY")
        for finding in findings:
            diagnoses.append(diagnose_finding(settings, finding, provider=provider))
    return {
        "ok": True,
        "sync": sync_result,
        "findings": findings,
        "diagnoses": diagnoses,
        "duration_ms": int((time.time() - started) * 1000),
    }
