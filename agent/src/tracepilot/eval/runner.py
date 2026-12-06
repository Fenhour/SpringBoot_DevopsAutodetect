from __future__ import annotations

import json
import shutil
import tempfile
import time
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from tracepilot.config import Settings
from tracepilot.eval.dataset import load_cases
from tracepilot.eval.gate import CaseResult, classify_case, wilson_interval
from tracepilot.eval.scorers import JudgeScorer, score_run
from tracepilot.runtime.session import AgentSession


def _avg(values: list[float]) -> float:
    return round(sum(values) / len(values), 4) if values else 0.0


def run_case(
    case: dict[str, Any], *, provider: str, k: int, settings: Settings,
    judge: JudgeScorer | None = None,
) -> dict[str, Any]:
    outcomes = []
    runs = []
    errors = []
    for i in range(k):
        tmp = Path(tempfile.mkdtemp(prefix="tracepilot-eval-"))
        db_copy = tmp / "tracepilot.db"
        shutil.copy2(settings.db_path, db_copy)
        session = None
        try:
            session = AgentSession(
                settings=settings,
                provider=provider,
                case=case,
                db_path=db_copy,
                auto_approve=False,
                session_id=f"eval-{case['id']}-{int(time.time())}-{i}",
            )
            result = session.run(case["task"])
            events = session.events(0)
            outcome = score_run(case, result, events, judge)
            outcomes.append(outcome)
            runs.append({
                "passed": outcome.passed,
                "value": outcome.value,
                "status": result.status,
                "turns": result.turns,
                "cost_usd": float(result.cost_usd),
                "duration_ms": result.duration_ms,
                "tokens": int((result.usage or {}).get("total_tokens", 0)
                              if isinstance(result.usage, dict) else 0),
                "diagnosis": result.diagnosis,
                "scores": {s.name: s.passed for s in outcome.scores},
                "tools_used": outcome.detail.get("tools_used", []),
                "session_id": session.session_id,
            })
        except Exception as exc:
            errors.append(f"{type(exc).__name__}: {exc}")
            outcomes.append(SimpleNamespace(passed=False, value=0.0, scores=[], detail={}))
            runs.append({"passed": False, "value": 0.0, "status": "error",
                         "error": str(exc), "turns": 0, "cost_usd": 0.0,
                         "duration_ms": 0, "tokens": 0, "diagnosis": None,
                         "scores": {}, "tools_used": []})
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    passes = sum(1 for o in outcomes if o.passed)
    score_names = ["root_cause", "evidence", "trajectory"]
    score_rates = {
        name: round(sum(1 for o in outcomes
                        if any(s.name == name and s.passed for s in o.scores)) / len(outcomes), 3)
        for name in score_names
    }
    return {
        "case_id": case["id"],
        "incident_id": case.get("incident_id"),
        "title": case.get("title"),
        "kind": case.get("kind", "probabilistic"),
        "difficulty": case.get("difficulty", "medium"),
        "passes": passes,
        "n": len(outcomes),
        "pass_rate": round(passes / len(outcomes), 3) if outcomes else 0.0,
        "pass_at_k": passes > 0,
        "pass_pow_k": passes == len(outcomes),
        "value": round(sum(o.value for o in outcomes) / len(outcomes), 4) if outcomes else 0.0,
        "wilson_ci": wilson_interval(passes, len(outcomes)) if outcomes else (0.0, 1.0),
        "score_rates": score_rates,
        "avg_turns": _avg([r.get("turns", 0) for r in runs]),
        "avg_cost_usd": _avg([r.get("cost_usd", 0.0) for r in runs]),
        "avg_tokens": _avg([r.get("tokens", 0) for r in runs]),
        "avg_duration_ms": _avg([r.get("duration_ms", 0) for r in runs]),
        "expected": {
            "service": case["expected"]["service"],
            "category": case["expected"]["category"],
        },
        "runs": runs,
        "errors": errors,
    }


def _markdown(report: dict[str, Any]) -> str:
    lines = [
        f"# TracePilot Eval Report",
        "",
        f"- provider: `{report['provider']}` / model: `{report['model']}`",
        f"- k: {report['k']}  |  cases: {len(report['cases'])}  |  verdict: **{report['verdict']}**",
        f"- generated: {report['generated_at']}",
        "",
        "| case | kind | expected | actual | pass | turns | cost | verdict |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for c in report["cases"]:
        last = c["runs"][-1] if c["runs"] else {}
        diag = last.get("diagnosis") or {}
        actual = f"{diag.get('service', '-')}/{diag.get('category', '-')}"
        exp = f"{c['expected']['service']}/{c['expected']['category']}"
        lines.append(
            f"| {c['case_id']} | {c['kind']} | {exp} | {actual} | "
            f"{c['passes']}/{c['n']} | {c['avg_turns']} | ${c['avg_cost_usd']:.4f} | "
            f"{report['verdicts'][c['case_id']][0]} |"
        )
    lines.append("")
    lines.append("## 分项通过率")
    lines.append("")
    lines.append("| case | root_cause | evidence | trajectory | note |")
    lines.append("|---|---|---|---|---|")
    for c in report["cases"]:
        rates = c["score_rates"]
        note = report["verdicts"][c["case_id"]][1]
        lines.append(
            f"| {c['case_id']} | {rates.get('root_cause', 0)} | "
            f"{rates.get('evidence', 0)} | {rates.get('trajectory', 0)} | {note} |"
        )
    if report.get("regressions"):
        lines.extend(["", "## 回归", ""])
        for r in report["regressions"]:
            lines.append(f"- {r['case_id']}: {r['baseline_rate']} -> {r['current_rate']}")
    return "\n".join(lines)


def run_eval(
    *, provider: str, k: int, settings: Settings, case_ids: list[str] | None = None,
    baseline_path: Path | None = None, update_baseline: bool = False,
    judge_llm: Any = None,
) -> dict[str, Any]:
    cases = load_cases(settings.evals_dir / "cases.jsonl")
    if case_ids:
        wanted = set(case_ids)
        cases = [c for c in cases if c["id"] in wanted]
    baseline_path = baseline_path or settings.evals_dir / "baseline.json"
    baseline = json.loads(baseline_path.read_text(encoding="utf-8")) \
        if baseline_path.is_file() else {}
    judge = JudgeScorer(judge_llm) if judge_llm else None

    results = []
    verdicts: dict[str, list[str]] = {}
    regressions = []
    for case in cases:
        r = run_case(case, provider=provider, k=k, settings=settings, judge=judge)
        results.append(r)
        b = (baseline.get("cases") or {}).get(case["id"], {})
        threshold = 1.0 if r["kind"] == "deterministic" \
            else float(case["expected"].get("pass_threshold", 0.67))
        cr = CaseResult(
            case_id=case["id"], kind=r["kind"], passes=r["passes"], n=r["n"],
            threshold=threshold,
            baseline_passes=b.get("passes"), baseline_n=b.get("n"),
        )
        verdict, reason = classify_case(cr)
        if r["n"] < 5 and r["pass_rate"] < threshold and verdict == "PASS":
            verdict = "BLOCK"
            reason = f"小样本通过率 {r['passes']}/{r['n']} < 阈值 {threshold:.2f}"
        verdicts[case["id"]] = [verdict, reason]
        if b and r["pass_rate"] < float(b.get("passes", 0)) / max(int(b.get("n", 1)), 1):
            regressions.append({
                "case_id": case["id"],
                "baseline_rate": round(float(b.get("passes", 0)) / max(int(b.get("n", 1)), 1), 3),
                "current_rate": r["pass_rate"],
            })

    if any(v[0] == "BLOCK" for v in verdicts.values()):
        overall = "BLOCK"
    elif any(v[0] == "WARN" for v in verdicts.values()):
        overall = "WARN"
    else:
        overall = "PASS"

    now = datetime.now()
    report = {
        "generated_at": now.isoformat(timespec="seconds"),
        "provider": provider,
        "model": (settings.llm.model if provider == "live" else provider),
        "k": k,
        "verdict": overall,
        "cases": results,
        "verdicts": verdicts,
        "regressions": regressions,
        "baseline": {
            "provider": baseline.get("provider"),
            "k": baseline.get("k"),
            "path": str(baseline_path),
        },
        "totals": {
            "pass_rate": round(sum(c["passes"] for c in results) /
                               max(sum(c["n"] for c in results), 1), 3),
            "avg_turns": _avg([c["avg_turns"] for c in results]),
            "avg_cost_usd": _avg([c["avg_cost_usd"] for c in results]),
            "total_cost_usd": round(sum(c["avg_cost_usd"] * c["n"] for c in results), 4),
        },
    }
    settings.reports_dir.mkdir(parents=True, exist_ok=True)
    stamp = now.strftime("%Y%m%d-%H%M%S")
    json_path = settings.reports_dir / f"eval-{stamp}.json"
    json_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    (settings.reports_dir / "latest.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    md_path = settings.reports_dir / f"eval-{stamp}.md"
    md_path.write_text(_markdown(report), encoding="utf-8")
    (settings.reports_dir / "latest.md").write_text(_markdown(report), encoding="utf-8")

    if update_baseline and overall != "BLOCK":
        baseline_payload = {
            "version": 1,
            "provider": provider,
            "k": k,
            "updated_at": now.isoformat(timespec="seconds"),
            "cases": {
                c["case_id"]: {"passes": c["passes"], "n": c["n"], "value": c["value"]}
                for c in results
            },
        }
        baseline_path.write_text(json.dumps(baseline_payload, ensure_ascii=False, indent=2),
                                 encoding="utf-8")
        report["baseline_updated"] = str(baseline_path)

    report["json_path"] = str(json_path)
    report["md_path"] = str(md_path)
    return report
