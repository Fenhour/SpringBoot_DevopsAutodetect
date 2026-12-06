from __future__ import annotations

import json
import threading
import time
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from tracepilot.config import BudgetConfig, Settings
from tracepilot.contracts.events import EventBus
from tracepilot.contracts.messages import LLMResponse, Message, ToolCall, Usage
from tracepilot.core.budget import Budget
from tracepilot.core.checkpoint import CheckpointStore
from tracepilot.core.context import CaseFile, ContextManager
from tracepilot.core.cost import CostLedger
from tracepilot.core.hooks import HookRegistry
from tracepilot.core.tools import ToolContext, ToolRegistry, ToolResult
from tracepilot.llm.base import LLMClient, LLMError
from tracepilot.runtime.trace import SessionMetrics, TraceProjector
from tracepilot.security.pep import PolicyPEP
from tracepilot.security.redact import redact_any


@dataclass
class LoopState:
    task: str
    messages: list[Message] = field(default_factory=list)
    turn: int = 0
    case_file: CaseFile = field(default_factory=CaseFile)
    diagnosis: dict[str, Any] | None = None
    final_answer: str | None = None
    status: str = "running"
    error: str | None = None
    stop_rejections: int = 0
    last_stop_reason: str = ""
    recent_signatures: deque[str] = field(default_factory=lambda: deque(maxlen=3))

    def signature_progress(self) -> bool:
        return len(self.recent_signatures) == 3 and len(set(self.recent_signatures)) == 1


@dataclass
class RunResult:
    session_id: str
    status: str
    diagnosis: dict[str, Any] | None
    final_answer: str | None
    turns: int
    usage: dict[str, Any]
    cost_usd: float
    duration_ms: int
    metrics: dict[str, Any]
    trace: dict[str, Any]
    messages: list[dict[str, Any]]
    error: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "session_id": self.session_id,
            "status": self.status,
            "diagnosis": self.diagnosis,
            "final_answer": self.final_answer,
            "turns": self.turns,
            "usage": self.usage,
            "cost_usd": round(self.cost_usd, 6),
            "duration_ms": self.duration_ms,
            "metrics": self.metrics,
            "trace": self.trace,
            "messages": self.messages,
            "error": self.error,
        }


class AgentLoop:
    def __init__(
        self,
        *,
        llm: LLMClient,
        tools: ToolRegistry,
        hooks: HookRegistry,
        pep: PolicyPEP,
        bus: EventBus,
        context: ContextManager,
        checkpoints: CheckpointStore,
        projector: TraceProjector,
        metrics: SessionMetrics,
        memory: Any,
        db: Any,
        run_dir: Path,
        settings: Settings,
        system_prompt: str,
        anchor_epoch: int,
        auto_approve: bool = False,
        intent: str = "",
        cancel_event: threading.Event | None = None,
    ):
        self.llm = llm
        self.tools = tools
        self.hooks = hooks
        self.pep = pep
        self.bus = bus
        self.context = context
        self.checkpoints = checkpoints
        self.projector = projector
        self.metrics = metrics
        self.memory = memory
        self.db = db
        self.run_dir = Path(run_dir)
        self.settings = settings
        self.system_prompt = system_prompt
        self.anchor_epoch = anchor_epoch
        self.auto_approve = auto_approve
        self.intent = intent
        self.cancel_event = cancel_event or threading.Event()
        self.cost = CostLedger(settings.pricing(), getattr(llm, "model", settings.llm.model))

    def run(self, task: str, *, resume: dict[str, Any] | None = None) -> RunResult:
        started = time.time()
        if resume:
            state, ctx = self._restore(task, resume)
        else:
            state = LoopState(task=task)
            ctx = self._make_context(state)
        self.bus.emit(
            "session_start",
            task=task[:2000],
            model=getattr(self.llm, "model", "unknown"),
            task_type="incident_rca",
        )
        if resume:
            self.bus.emit("session_resume", checkpoint_id=resume.get("checkpoint_id", ""),
                          turn=state.turn)

        while True:
            if self.cancel_event.is_set():
                state.status = "cancelled"
                self.bus.emit("budget_aborted", reason="user_cancelled", turn=state.turn)
                break
            abort = self.budget.check()
            if abort:
                state.status = "budget_aborted"
                self.bus.emit("budget_aborted", reason=abort, turn=state.turn)
                break

            build = self.context.build(
                self.system_prompt, task, state.messages, state.case_file, state.turn + 1,
            )
            if build.compacted:
                self.bus.emit(
                    "compaction",
                    before_tokens=build.before_tokens,
                    after_tokens=build.after_tokens,
                    dropped_messages=build.dropped_messages,
                    turn=state.turn + 1,
                    summary_pointer="context://compaction-summary",
                )
                # Persist the compacted history so later turns don't re-compact
                # the same dropped prefix every time.
                state.messages = build.messages[2:]
                ctx.case_file = state.case_file

            turn_no = state.turn + 1
            self.bus.emit("turn_start", turn=turn_no)
            try:
                resp = self.llm.complete(build.messages, self.tools.schemas())
            except LLMError as exc:
                state.status = "failed"
                state.error = str(exc)
                self.bus.emit("error", where="llm", message=str(exc)[:500])
                break

            state.last_stop_reason = resp.stop_reason
            if resp.stop_reason == "length":
                self.bus.emit(
                    "error", where="llm_output_truncated",
                    message="模型输出达到 max_tokens，工具参数可能被截断；请精简后重试",
                )
            cost = self.cost.cost_usd(resp.usage)
            self.budget.record_turn(resp.usage, cost)
            state.turn += 1
            self.bus.emit(
                "turn_end",
                turn=state.turn,
                model=resp.model,
                usage=resp.usage.model_dump(),
                stop_reason=resp.stop_reason,
                latency_ms=resp.latency_ms,
                cost_usd=round(cost, 8),
            )

            assistant = Message(
                role="assistant",
                content=resp.content,
                tool_calls=resp.tool_calls,
            )
            state.messages.append(assistant)

            if not resp.tool_calls:
                state.final_answer = resp.content or ""
                state.status = "incomplete"
                self._save_checkpoint(state, ctx)
                break

            for call in resp.tool_calls:
                self._execute_tool(call, state, ctx)

            if state.diagnosis:
                state.status = "success"
                self._save_checkpoint(state, ctx)
                break

            if state.signature_progress():
                state.status = "no_progress"
                self.bus.emit(
                    "budget_aborted", reason="no_progress(3 identical tool calls)", turn=state.turn,
                )
                self._save_checkpoint(state, ctx)
                break

            self._save_checkpoint(state, ctx)

        # Budget/turn exhaustion gets one forced diagnosis turn if evidence exists.
        if state.status in {"budget_aborted", "no_progress"} and not state.diagnosis:
            if self._finalize_with_diagnosis(state, ctx, task):
                state.status = "success"

        if state.diagnosis:
            self._write_memory(state, ctx)

        duration_ms = int((time.time() - started) * 1000)
        usage = self.budget.state.snapshot()
        self.bus.emit(
            "session_end",
            status=state.status,
            turns=state.turn,
            usage=usage,
            cost_usd=round(self.budget.state.cost_usd, 8),
            duration_ms=duration_ms,
            error=state.error,
        )
        self._persist_artifacts(state, ctx, usage, duration_ms)
        return RunResult(
            session_id=self.bus.session_id,
            status=state.status,
            diagnosis=state.diagnosis,
            final_answer=state.final_answer,
            turns=state.turn,
            usage=usage,
            cost_usd=self.budget.state.cost_usd,
            duration_ms=duration_ms,
            metrics=self.metrics.snapshot(),
            trace=self.projector.tree(),
            messages=[m.model_dump() for m in state.messages],
            error=state.error,
        )

    # ---------- setup / restore ----------
    @property
    def budget(self) -> Budget:
        return self._budget

    def _make_context(self, state: LoopState) -> ToolContext:
        ctx = ToolContext(
            session_id=self.bus.session_id,
            db=self.db,
            memory=self.memory,
            run_dir=self.run_dir,
            bus=self.bus,
            db_path=getattr(self.db, "path", None),
            anchor_epoch=self.anchor_epoch,
            case_file=state.case_file,
            auto_approve=self.auto_approve,
            intent=self.intent,
            config=self.settings,
        )
        if not hasattr(self, "_budget"):
            self._budget = Budget(self.settings.budget)
        return ctx

    def _restore(self, task: str, resume: dict[str, Any]) -> tuple[LoopState, ToolContext]:
        state = LoopState(
            task=task,
            messages=[Message.model_validate(m) for m in resume.get("messages", [])],
            turn=int(resume.get("turn", 0)),
            case_file=CaseFile.model_validate(resume.get("case_file") or {}),
            diagnosis=resume.get("diagnosis"),
            final_answer=resume.get("final_answer"),
            stop_rejections=int(resume.get("stop_rejections", 0)),
        )
        self._budget = Budget(self.settings.budget)
        snap = resume.get("budget") or {}
        bs = self._budget.state
        bs.turns = int(snap.get("turns", 0))
        bs.tool_calls = int(snap.get("tool_calls", 0))
        bs.input_tokens = int(snap.get("input_tokens", 0))
        bs.output_tokens = int(snap.get("output_tokens", 0))
        bs.cached_input_tokens = int(snap.get("cached_input_tokens", 0))
        bs.cost_usd = float(snap.get("cost_usd", 0.0))
        bs.started_at = time.time() - float(snap.get("elapsed_seconds", 0.0))
        ctx = self._make_context(state)
        ctx.session_tainted = bool(resume.get("session_tainted", False))
        ctx.untrusted_sources = list(resume.get("untrusted_sources", []))
        ctx.approved = {tuple(x) for x in resume.get("approved", [])}  # type: ignore[arg-type]
        return state, ctx

    # ---------- tool execution ----------
    def _execute_tool(self, call: ToolCall, state: LoopState, ctx: ToolContext) -> None:
        spec = self.tools.get(call.name)
        effect = spec.effect if spec else "read_only"
        is_egress = bool(spec.is_egress) if spec else False
        preview = json.dumps(redact_any(call.arguments), ensure_ascii=False)[:500]
        self.bus.emit(
            "tool_call", call_id=call.id, name=call.name, effect=effect,
            is_egress=is_egress, args_preview=preview,
        )

        decision = self.pep.pre_tool_use(call.name, call.arguments, ctx, effect, is_egress)
        if decision.action == "deny":
            result = ToolResult(ok=False, error=decision.reason, error_type="policy_denied")
            self.bus.emit(
                "hook_decision", hook="policy_pep", tool=call.name, action="deny",
                reason=decision.reason,
            )
            self._emit_result(call, result)
            state.messages.append(self._tool_message(call, result))
            return

        if decision.action == "modify" and decision.patched_input is not None:
            call.arguments = decision.patched_input

        self.budget.state.tool_calls += 1
        result = self.tools.execute(call, ctx)
        if (not result.ok and call.parse_error
                and state.last_stop_reason == "length"):
            result.error = (
                "上次模型输出被 max_tokens 截断，工具参数不是完整 JSON。"
                "请把 summary/evidence 写短一些（summary <= 600 字，evidence <= 5 条），然后重试。"
            )
            result.error_type = "truncated_output"
        if result.ok:
            result.data = self.hooks.fire_post(call.name, call.arguments, result.data, ctx)
            self._update_case_file(call.name, call.arguments, result, state)
            if call.name == "submit_diagnosis":
                ok, why = self._validate_diagnosis(result.data, state)
                if not ok:
                    result = ToolResult(
                        ok=False, error=why, error_type="stop_rejected",
                        duration_ms=result.duration_ms, retries=result.retries,
                        pointer=result.pointer,
                    )
                else:
                    diagnosis = result.data["diagnosis"]
                    state.diagnosis = diagnosis
                    self.bus.emit(
                        "diagnosis_submitted",
                        service=diagnosis["service"],
                        category=diagnosis["category"],
                        confidence=diagnosis["confidence"],
                    )
        self._emit_result(call, result)
        state.messages.append(self._tool_message(call, result))
        if result.error_type not in {
            "invalid_json", "truncated_output", "stop_rejected", "policy_denied",
            "validation_error", "unknown_tool",
        }:
            state.recent_signatures.append(
                call.name + "|" + json.dumps(call.arguments, ensure_ascii=False, sort_keys=True)
            )

    def _emit_result(self, call: ToolCall, result: ToolResult) -> None:
        self.bus.emit(
            "tool_result",
            call_id=call.id,
            name=call.name,
            is_error=not result.ok,
            retries=result.retries,
            duration_ms=result.duration_ms,
            pointer=result.pointer,
            error=(result.error or "")[:500],
            error_type=result.error_type,
            truncated=result.truncated,
        )

    @staticmethod
    def _tool_message(call: ToolCall, result: ToolResult) -> Message:
        return Message(
            role="tool",
            content=result.observation(call.id),
            tool_call_id=call.id,
            name=call.name,
        )

    def _validate_diagnosis(self, data: Any, state: LoopState) -> tuple[bool, str]:
        if not isinstance(data, dict) or "diagnosis" not in data:
            return False, "提交内容缺少 diagnosis 字段"
        d = data["diagnosis"]
        evidence = d.get("evidence") or []
        problems = []
        if len(evidence) < 2:
            problems.append("至少需要 2 条 evidence（指标/日志/变更/trace）")
        if len(str(d.get("root_cause", ""))) < 8:
            problems.append("root_cause 过于笼统")
        if len(str(d.get("summary", ""))) < 20:
            problems.append("summary 过短，需说明现象-证据-结论")
        tool_sources = {"query_metrics", "search_logs", "get_trace", "list_deployments",
                        "run_readonly_sql", "get_service_topology", "search_runbooks"}
        if evidence and not any(
            any(t in str(e.get("source", "")) for t in tool_sources) for e in evidence
        ):
            problems.append("evidence.source 必须标出实际工具来源")
        if problems and state.stop_rejections < 2:
            state.stop_rejections += 1
            return False, "诊断未通过 Stop 校验：" + "；".join(problems) + "。请补充后重试。"
        if problems:
            d["warning"] = "Stop 校验重试上限已到，接受当前诊断：" + "；".join(problems)
        return True, "ok"

    def _update_case_file(self, name: str, args: dict[str, Any], result: ToolResult,
                          state: LoopState) -> None:
        cf = state.case_file
        data = result.full_data if result.full_data is not None else result.data
        if not isinstance(data, dict):
            return
        if name == "query_metrics":
            svc = data.get("service")
            if svc:
                cf.add_unique("affected_services", svc)
            if data.get("anomaly"):
                detail = (
                    f"{data['service']}/{data['metric']} 基线 {data.get('baseline')}，"
                    f"峰值 {data.get('stats', {}).get('max')}，异常起点 {data.get('anomaly_start')}"
                )
                cf.add_unique("anomalies", detail)
                cf.add_evidence(f"query_metrics({data['service']}, {data['metric']})", detail)
        elif name == "search_logs":
            if args.get("service"):
                cf.add_unique("affected_services", args["service"])
            for sig in (data.get("signatures") or [])[:3]:
                cf.add_unique("error_signatures", f"{sig.get('level')} {sig.get('message')}")
            if data.get("signatures"):
                top = data["signatures"][0]
                cf.add_evidence(
                    f"search_logs({args.get('service')}, {args.get('keyword')})",
                    f"最高频错误: {top.get('message')}，出现 {top.get('count')} 次",
                )
        elif name == "get_trace":
            for span in (data.get("error_spans") or [])[:2]:
                cf.add_evidence(
                    f"get_trace({args.get('trace_id')})",
                    f"最深失败 span: {span.get('service')}/{span.get('operation')} "
                    f"{span.get('error_message')}",
                )
        elif name == "list_deployments":
            for dep in (data.get("deployments") or [])[:4]:
                if dep.get("suspicious"):
                    cf.add_unique(
                        "changes",
                        f"{dep.get('service')} {dep.get('version')} 于 {dep.get('deployed_at')} "
                        f"发布: {dep.get('summary')}",
                    )
                    cf.add_evidence(
                        f"list_deployments({dep.get('service')})",
                        f"{dep.get('minutes_before_anchor')} 分钟前变更: {dep.get('summary')}",
                    )
        elif name == "get_service_topology":
            cf.add_unique("affected_services", str(data.get("service")))
        elif name == "run_readonly_sql":
            cf.add_evidence(
                f"run_readonly_sql({str(args.get('sql'))[:80]})",
                f"只读 SQL 返回 {data.get('row_count', 0)} 行",
            )
        elif name == "update_plan":
            cf.plan = list(data.get("steps") or cf.plan)
            cf.plan_current = int(data.get("current", 0))

    # ---------- checkpoint / memory / artifacts ----------
    def _save_checkpoint(self, state: LoopState, ctx: ToolContext) -> None:
        cid = f"turn-{state.turn:03d}"
        try:
            self.checkpoints.save(cid, {
                "messages": [m.model_dump() for m in state.messages],
                "case_file": state.case_file.model_dump(),
                "turn": state.turn,
                "budget": self.budget.state.snapshot(),
                "seq": self.bus.seq,
                "diagnosis": state.diagnosis,
                "final_answer": state.final_answer,
                "stop_rejections": state.stop_rejections,
                "session_tainted": ctx.session_tainted,
                "untrusted_sources": ctx.untrusted_sources,
                "approved": [list(x) for x in ctx.approved],
            })
            self.bus.emit("checkpoint_created", checkpoint_id=cid, turn=state.turn)
        except Exception as exc:
            self.bus.emit("error", where="checkpoint", message=str(exc)[:300])

    def _write_memory(self, state: LoopState, ctx: ToolContext) -> None:
        d = state.diagnosis or {}
        try:
            memory_id, created, seen = self.memory.write_episode(
                service=d.get("service", "unknown"),
                category=d.get("category", "unknown"),
                symptom=state.task,
                root_cause=d.get("root_cause", ""),
                remediation=list(d.get("remediation") or []),
                confidence=float(d.get("confidence", 0.0)),
                session_id=self.bus.session_id,
            )
            self.bus.emit(
                "memory_write", kind="episodic", memory_id=memory_id,
                created=created, seen_count=seen,
            )
        except Exception as exc:
            self.bus.emit("error", where="memory_write", message=str(exc)[:300])

    def _finalize_with_diagnosis(self, state: LoopState, ctx: ToolContext, task: str) -> bool:
        if state.diagnosis or not state.case_file.evidence:
            return False
        if self.budget.state.total_tokens >= self.settings.budget.max_total_tokens:
            return False
        tools = [t for t in self.tools.schemas()
                 if t["function"]["name"] == "submit_diagnosis"]
        if not tools:
            return False
        prompt = (
            "预算即将耗尽。不要调用其他工具，基于 case_file 中已有证据立即调用 "
            "submit_diagnosis 提交最终诊断；如果证据不足，降低 confidence 并列出待验证项。"
        )
        build = self.context.build(self.system_prompt, task, state.messages, state.case_file,
                                   state.turn + 1)
        messages = build.messages + [Message(role="user", content=prompt)]
        self.bus.emit("turn_start", turn=state.turn + 1)
        try:
            resp = self.llm.complete(messages, tools)
        except LLMError as exc:
            self.bus.emit("error", where="finalize_llm", message=str(exc)[:300])
            return False
        cost = self.cost.cost_usd(resp.usage)
        self.budget.record_turn(resp.usage, cost)
        state.turn += 1
        self.bus.emit("turn_end", turn=state.turn, model=resp.model,
                      usage=resp.usage.model_dump(), stop_reason=resp.stop_reason,
                      latency_ms=resp.latency_ms, cost_usd=round(cost, 8))
        state.messages.append(Message(role="assistant", content=resp.content,
                                      tool_calls=resp.tool_calls))
        for call in resp.tool_calls:
            if call.name != "submit_diagnosis":
                continue
            self._execute_tool(call, state, ctx)
            if state.diagnosis:
                return True
        return False

    def _persist_artifacts(self, state: LoopState, ctx: ToolContext,
                           usage: dict[str, Any], duration_ms: int) -> None:
        self.run_dir.mkdir(parents=True, exist_ok=True)
        (self.run_dir / "messages.json").write_text(
            json.dumps([m.model_dump() for m in state.messages], ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        (self.run_dir / "diagnosis.json").write_text(
            json.dumps(state.diagnosis, ensure_ascii=False, indent=2), encoding="utf-8",
        )
        (self.run_dir / "metrics.json").write_text(
            json.dumps(self.metrics.snapshot(), ensure_ascii=False, indent=2), encoding="utf-8",
        )
        (self.run_dir / "trace.json").write_text(
            json.dumps(self.projector.tree(), ensure_ascii=False, indent=2), encoding="utf-8",
        )
        (self.run_dir / "otel.json").write_text(
            json.dumps(self.projector.to_otel(), ensure_ascii=False, indent=2), encoding="utf-8",
        )
        (self.run_dir / "result.json").write_text(
            json.dumps({
                "session_id": self.bus.session_id,
                "status": state.status,
                "diagnosis": state.diagnosis,
                "final_answer": state.final_answer,
                "turns": state.turn,
                "usage": usage,
                "cost_usd": round(self.budget.state.cost_usd, 8),
                "duration_ms": duration_ms,
                "metrics": self.metrics.snapshot(),
                "error": state.error,
            }, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
