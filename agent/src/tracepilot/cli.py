from __future__ import annotations

import json
from pathlib import Path
from typing import Optional

import typer
from rich.console import Console
from rich.panel import Panel
from rich.table import Table

from tracepilot.autodetect import detect, diagnose_finding, finding_case, scan as run_scan
from tracepilot.config import Settings
from tracepilot.data.db import Database
from tracepilot.data.seed import seed as seed_db
from tracepilot.eval.dataset import case_by_id, case_by_incident, load_cases
from tracepilot.eval.runner import run_eval
from tracepilot.integrations.spring import sync as sync_spring
from tracepilot.llm.openai_compat import OpenAICompatClient
from tracepilot.runtime.session import AgentSession

app = typer.Typer(add_completion=False, help="TracePilot — 可观测性数据驱动的排障 Agent")
console = Console()


def _settings() -> Settings:
    s = Settings.from_env()
    s.ensure_dirs()
    if s.spring.backend == "spring" and not Database(s.db_path).is_seeded():
        from tracepilot.integrations.spring import ensure_catalog

        ensure_catalog(Database(s.db_path), s)
    return s


def _cases(s: Settings):
    return load_cases(s.evals_dir / "cases.jsonl")


@app.command()
def seed(reset: bool = typer.Option(False, "--reset", help="删除并重建离线评测数据库")):
    """加载离线评测数据，仅用于回归测试，不是生产数据源。"""
    s = _settings()
    stats = seed_db(s.db_path, s.evals_dir, reset=reset)
    console.print(Panel.fit(json.dumps(stats, ensure_ascii=False, indent=2), title="fixture loaded"))


@app.command()
def sync(
    minutes: int = typer.Option(120, "--minutes", help="回溯分钟数"),
    bucket: int = typer.Option(300, "--bucket", help="指标聚合桶（秒）"),
    max_logs: int = typer.Option(5000, "--max-logs", help="最多导入日志条数"),
):
    """从 ClickHouse 同步 SpringBoot_DevOps 的可观测性数据。"""
    s = _settings()
    result = sync_spring(s, minutes=minutes, bucket_seconds=bucket, max_logs=max_logs)
    console.print(Panel.fit(json.dumps(result, ensure_ascii=False, indent=2), title="同步完成"))


@app.command("scan")
def scan_cmd(
    auto_diagnose: bool = typer.Option(False, "--diagnose", help="对检出的异常自动运行 Agent"),
    provider: str = typer.Option("live", "--provider", help="自动诊断使用的模型 provider"),
    no_sync: bool = typer.Option(False, "--no-sync", help="跳过 ClickHouse 同步"),
):
    """自动巡检：同步数据、检测异常，可选自动诊断。"""
    s = _settings()
    result = run_scan(s, auto_diagnose=auto_diagnose, provider=provider, sync_first=not no_sync)
    if result.get("sync"):
        console.print(f"[dim]同步 {result['sync']['logs']} 条日志 / "
                      f"{result['sync']['metrics']} 个指标点[/dim]")
    if not result["findings"]:
        console.print("[green]未发现异常[/green]")
    for f in result["findings"]:
        console.print(f"[bold]{f['id']}[/bold] [{f['severity']}] {f['title']}")
        console.print(f"  [dim]{f['summary']}[/dim]")
    for d in result["diagnoses"]:
        diag = d.get("diagnosis") or {}
        console.print(
            f"[green]{d['finding_id']}[/green] → {diag.get('service', '?')}/"
            f"{diag.get('category', '?')} ({d['status']}, {d['turns']} turns)"
        )


@app.command("findings")
def findings_cmd(limit: int = typer.Option(20, "--limit")):
    """列出最近的自动巡检结果。"""
    s = _settings()
    db = Database(s.db_path)
    if not s.db_path.is_file():
        raise typer.BadParameter("数据库未初始化，先运行 tracepilot sync")
    table = Table(title="自动巡检结果")
    for col in ("id", "severity", "service", "status", "summary"):
        table.add_column(col)
    for f in db.list_findings(limit):
        table.add_row(f["id"], f["severity"], f["service"], f["status"], f["summary"][:80])
    console.print(table)


@app.command("services")
def services_cmd():
    """列出已接入的服务拓扑。"""
    s = _settings()
    if not s.db_path.is_file():
        from tracepilot.integrations.spring import ensure_catalog

        ensure_catalog(Database(s.db_path), s)
    table = Table(title="服务拓扑")
    table.add_column("service")
    table.add_column("tier")
    table.add_column("owner")
    table.add_column("dependencies")
    for svc in Database(s.db_path).list_services():
        table.add_row(svc["name"], str(svc["tier"]), svc["owner"], ", ".join(svc["dependencies"]))
    console.print(table)


@app.command("list")
def list_cases():
    """列出最近发现或离线评测用例。"""
    s = _settings()
    if s.spring.backend == "spring":
        db = Database(s.db_path)
        table = Table(title="自动巡检结果")
        for col in ("id", "severity", "service", "status", "summary"):
            table.add_column(col)
        for f in db.list_findings(20):
            table.add_row(f["id"], f["severity"], f["service"], f["status"], f["summary"][:80])
        console.print(table)
        console.print(f"数据库: {s.db_path}")
        return
    stats = Database(s.db_path).stats() if s.db_path.is_file() else {}
    if not stats:
        seed_db(s.db_path, s.evals_dir)
    table = Table(title="离线评测用例")
    table.add_column("case")
    table.add_column("incident")
    table.add_column("title")
    table.add_column("kind")
    table.add_column("difficulty")
    for c in _cases(s):
        table.add_row(c["id"], c["incident_id"], c["title"], c["kind"], c["difficulty"])
    console.print(table)
    console.print(f"数据库: {s.db_path}")


def _resolve_case(s: Settings, incident: Optional[str], case_id: Optional[str]):
    if s.spring.backend == "spring":
        key = case_id or incident
        if key:
            finding = Database(s.db_path).get_finding(key)
            if finding:
                return finding_case(finding)
        return None
    cases = _cases(s)
    if case_id:
        return case_by_id(cases, case_id)
    if incident:
        return case_by_incident(cases, incident)
    return None


@app.command()
def run(
    incident: Optional[str] = typer.Option(None, "--incident", "-i", help="按 incident_id 运行"),
    case_id: Optional[str] = typer.Option(None, "--case", "-c", help="按 case_id 运行"),
    task: Optional[str] = typer.Option(None, "--task", "-t", help="自定义任务（live 模式）"),
    provider: str = typer.Option("live", "--provider", "-p", help="live | replay | naive"),
    auto_approve: bool = typer.Option(False, "--auto-approve", help="自动批准写操作（仅限本地，慎用）"),
    interactive_approval: bool = typer.Option(
        False, "--interactive-approval", help="遇到写操作时在终端询问"
    ),
    resume: bool = typer.Option(False, "--resume", help="从最近 checkpoint 恢复"),
    session: Optional[str] = typer.Option(None, "--session", help="恢复时复用原 session_id"),
    as_json: bool = typer.Option(False, "--json", help="输出完整 JSON"),
):
    """运行一次排障会话。"""
    s = _settings()
    if not s.db_path.is_file():
        seed_db(s.db_path, s.evals_dir)
    case = _resolve_case(s, incident, case_id)
    if provider != "live" and not case:
        raise typer.BadParameter("replay/naive 模式必须指定 --incident 或 --case")
    if resume and not session:
        candidates = [
            p for p in s.runs_dir.iterdir()
            if p.is_dir() and (p / "checkpoints").is_dir() and not p.name.startswith("eval-")
            and p.name != "mcp"
        ]
        if not candidates:
            raise typer.BadParameter("没有可恢复的 session")
        session = max(candidates, key=lambda p: p.stat().st_mtime).name
    agent_session = AgentSession(
        settings=s, provider=provider, case=case, session_id=session,
        auto_approve=auto_approve, interactive_approval=interactive_approval,
    )

    def printer(ev):
        p = ev.payload
        if ev.type == "tool_call":
            console.print(f"  [cyan]→ {p.get('name')}[/cyan] "
                          f"[dim]{str(p.get('args_preview', ''))[:160]}[/dim]")
        elif ev.type == "tool_result":
            mark = "[red]✗[/red]" if p.get("is_error") else "[green]✓[/green]"
            console.print(f"  {mark} {p.get('name')} [dim]{p.get('duration_ms')}ms[/dim]")
        elif ev.type == "compaction":
            console.print(f"  [yellow]↻ 上下文压缩[/yellow] {p.get('before_tokens')} → "
                          f"{p.get('after_tokens')} tokens")
        elif ev.type == "policy_decision" and p.get("verdict") != "allow":
            console.print(f"  [magenta]⚖ 策略 {p.get('verdict')}[/magenta] {p.get('reason')}")
        elif ev.type == "turn_end":
            u = p.get("usage", {})
            console.print(f"  [dim]turn {p.get('turn')}: in={u.get('input_tokens')} "
                          f"out={u.get('output_tokens')} {p.get('latency_ms')}ms[/dim]")
        elif ev.type == "diagnosis_submitted":
            console.print(f"  [bold green]✓ 诊断已提交[/bold green] "
                          f"{p.get('service')}/{p.get('category')}")

    agent_session.bus.subscribe(printer)
    console.print(f"[bold]TracePilot[/bold] session={agent_session.session_id} provider={provider}")
    if case:
        console.print(f"[dim]{case['title']}[/dim]\n{case['task']}\n")
    result = agent_session.run(task, resume=resume)
    if as_json:
        console.print_json(json.dumps(result.to_dict(), ensure_ascii=False, default=str))
        return

    console.print()
    console.print(Panel.fit(
        f"状态: [bold]{result.status}[/bold]\n"
        f"轮次: {result.turns}  成本: ${result.cost_usd:.4f}  "
        f"耗时: {result.duration_ms}ms\n"
        f"tokens: {result.usage.get('total_tokens', 0)}",
        title="运行结果",
    ))
    if result.diagnosis:
        d = result.diagnosis
        console.print(Panel(
            f"[bold]{d['root_cause']}[/bold]\n\n{d['summary']}\n\n"
            f"置信度: {d['confidence']}  严重度: {d['severity']}",
            title=f"诊断: {d['service']} / {d['category']}",
        ))
        ev_table = Table(title="证据")
        ev_table.add_column("#", width=3)
        ev_table.add_column("source")
        ev_table.add_column("detail")
        for i, e in enumerate(d.get("evidence", []), 1):
            ev_table.add_row(str(i), e.get("source", ""), e.get("detail", ""))
        console.print(ev_table)
        if d.get("remediation"):
            console.print("[bold]处置建议[/bold]")
            for i, r in enumerate(d["remediation"], 1):
                console.print(f"  {i}. {r}")
    elif result.final_answer:
        console.print(Panel(result.final_answer, title="未提交结构化诊断"))
    m = result.metrics
    console.print(
        f"[dim]工具 {m.get('tool_calls')} 次 / 失败 {m.get('tool_errors')} / "
        f"压缩 {m.get('compactions')} 次 / 策略拒绝 {m.get('policy_denials')} 次[/dim]"
    )
    console.print(f"[dim]运行目录: {agent_session.run_dir}[/dim]")


@app.command()
def trace(session_id: str, otel: bool = typer.Option(False, "--otel", help="输出 OTLP JSON")):
    """打印一次会话的 Span 树。"""
    s = _settings()
    run_dir = s.runs_dir / session_id
    if otel:
        path = run_dir / "otel.json"
        if not path.is_file():
            raise typer.BadParameter(f"未找到 {path}")
        console.print_json(path.read_text(encoding="utf-8"))
        return
    path = run_dir / "trace.json"
    if not path.is_file():
        raise typer.BadParameter(f"未找到 {path}")
    tree = json.loads(path.read_text(encoding="utf-8"))

    def walk(nodes, depth=0):
        for n in nodes:
            status = "✗" if n.get("status") == "error" else "·"
            color = "red" if n.get("status") == "error" else "white"
            console.print(
                "  " * depth + f"[{color}]{status} {n['name']}[/{color}] "
                f"[dim]{n.get('duration_ms')}ms[/dim] "
                f"{json.dumps(n.get('attributes', {}), ensure_ascii=False)[:140]}"
            )
            walk(n.get("children", []), depth + 1)

    console.print(f"[bold]trace_id[/bold] {tree.get('trace_id')}  session {session_id}")
    walk(tree.get("roots", []))


@app.command()
def metrics(session_id: str):
    """打印一次会话的效果/效率/行为健康指标。"""
    s = _settings()
    run_dir = s.runs_dir / session_id
    for name in ("metrics.json", "result.json"):
        path = run_dir / name
        if path.is_file():
            console.print(Panel.fit(path.read_text(encoding="utf-8"), title=name))
    if not (run_dir / "metrics.json").is_file():
        raise typer.BadParameter(f"未找到 session {session_id}")


@app.command("eval")
def eval_cmd(
    provider: str = typer.Option("replay", "--provider", "-p", help="replay | live | naive"),
    k: int = typer.Option(1, "--k", "-k", help="每个用例采样次数"),
    case: list[str] = typer.Option([], "--case", "-c", help="只跑指定 case，可重复"),
    judge: bool = typer.Option(False, "--judge", help="启用 LLM-as-Judge（需要 live key）"),
    update_baseline: bool = typer.Option(False, "--update-baseline", help="通过后更新基线"),
    fail_on_block: bool = typer.Option(True, "--fail-on-block/--no-fail", help="BLOCK 时退出码 1"),
):
    """运行 golden set 回归评测。"""
    s = _settings()
    if not s.db_path.is_file():
        seed_db(s.db_path, s.evals_dir)
    judge_llm = None
    if judge:
        if provider != "live":
            console.print("[yellow]--judge 仅在 live 模式启用；已忽略[/yellow]")
        else:
            judge_llm = OpenAICompatClient(s.llm)
    report = run_eval(
        provider=provider, k=k, settings=s, case_ids=case or None,
        update_baseline=update_baseline, judge_llm=judge_llm,
    )
    table = Table(title=f"Eval {report['verdict']}  provider={provider} k={k}")
    table.add_column("case")
    table.add_column("kind")
    table.add_column("pass")
    table.add_column("turns")
    table.add_column("cost")
    table.add_column("verdict")
    table.add_column("reason")
    for c in report["cases"]:
        v, reason = report["verdicts"][c["case_id"]]
        table.add_row(
            c["case_id"], c["kind"], f"{c['passes']}/{c['n']}",
            str(c["avg_turns"]), f"${c['avg_cost_usd']:.4f}", v, reason,
        )
    console.print(table)
    if report.get("regressions"):
        console.print("[red]回归:[/red]")
        for r in report["regressions"]:
            console.print(f"  - {r['case_id']}: {r['baseline_rate']} → {r['current_rate']}")
    console.print(f"report: {report['md_path']}")
    if fail_on_block and report["verdict"] == "BLOCK":
        raise typer.Exit(1)


@app.command()
def serve(host: str = "127.0.0.1", port: int = 8000):
    """启动 Web 控制台（FastAPI + SSE + Trace 面板）。"""
    import uvicorn

    uvicorn.run("tracepilot.api.app:app", host=host, port=port, reload=False)


@app.command()
def mcp(
    transport: str = typer.Option("stdio", "--transport", help="stdio | sse"),
    port: int = typer.Option(8765, "--port", help="SSE 端口"),
):
    """启动 MCP Server（默认 stdio，可接 Claude Code/Desktop）。"""
    from tracepilot.mcp.server import main as mcp_main

    mcp_main(transport=transport, port=port)


@app.command()
def info():
    """显示配置与数据统计。"""
    s = _settings()
    db = Database(s.db_path)
    payload = {
        "root": str(s.root),
        "db": str(s.db_path),
        "stats": db.stats() if s.db_path.is_file() else "未初始化，运行 tracepilot seed",
        "provider": s.llm.provider,
        "model": s.llm.model,
        "base_url": s.llm.base_url,
        "api_key_configured": bool(s.llm.api_key),
        "budgets": {
            "max_turns": s.budget.max_turns,
            "max_context_tokens": s.budget.max_context_tokens,
            "max_total_tokens": s.budget.max_total_tokens,
            "max_cost_usd": s.budget.max_cost_usd,
        },
    }
    console.print_json(json.dumps(payload, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    app()
