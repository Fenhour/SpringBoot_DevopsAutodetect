from __future__ import annotations

import copy
import json
from typing import Any

from tracepilot.contracts.messages import LLMResponse, ToolCall, Usage
from tracepilot.llm.base import LLMError


class ScriptedLLM:
    """Deterministic response queue used by unit tests and contract tests."""

    def __init__(self, responses: list[LLMResponse], model: str = "scripted"):
        self._responses = list(responses)
        self.model = model
        self.calls: list[list[Any]] = []

    def complete(self, messages, tools=None) -> LLMResponse:
        self.calls.append(copy.deepcopy(messages))
        if not self._responses:
            return LLMResponse(content="[script exhausted]", model=self.model)
        return self._responses.pop(0)

    def summarize(self, prompt: str, max_tokens: int = 500) -> str:
        return "[deterministic summary] " + prompt[:max_tokens]


def _call(name: str, args: dict[str, Any], idx: int) -> ToolCall:
    return ToolCall(id=f"call_replay_{idx}", name=name, arguments=args)


def build_oracle_responses(case: dict[str, Any]) -> list[LLMResponse]:
    """Oracle replay: emits the investigation steps a correct solution needs.

    This is deliberately oracle-driven. It exists to regression-test the
    *harness* (loop, tools, context, events, eval) without an LLM, not to
    measure model intelligence. Live mode uses a real model.
    """
    replay = case.get("replay") or {}
    expected = case.get("expected") or {}
    metric = replay.get("metric") or {}
    log = replay.get("log") or {}
    deploy = replay.get("deployment") or {}
    trace_id = replay.get("trace_id") or ""
    diagnosis = replay.get("diagnosis") or {
        "service": expected.get("service", "unknown"),
        "category": expected.get("category", "unknown"),
        "severity": expected.get("severity", "P2"),
        "confidence": 0.5,
        "root_cause": "insufficient evidence",
        "summary": "offline replay diagnosis",
        "evidence": [],
        "remediation": [],
    }
    plan = [
        "确认告警时间窗与受影响服务",
        "查询异常指标并定位拐点",
        "检索错误日志与错误 trace",
        "核对发布变更与依赖拓扑",
        "检索 runbook 与历史相似故障",
        "汇总证据并提交根因诊断",
    ]
    n = 0
    responses: list[LLMResponse] = []

    def resp(calls: list[ToolCall], content: str = "") -> LLMResponse:
        return LLMResponse(
            content=content,
            tool_calls=calls,
            usage=Usage(input_tokens=900, output_tokens=80),
            model="oracle-replay",
            stop_reason="tool_calls",
            latency_ms=12,
        )

    n += 1
    first_calls = [
        _call("update_plan", {"steps": plan, "current": 1, "notes": "先缩圈：指标 → 日志 → 变更"}, n),
    ]
    if metric:
        first_calls.append(
            _call(
                "query_metrics",
                {
                    "service": metric.get("service"),
                    "metric": metric.get("metric"),
                    "minutes": metric.get("minutes", 90),
                },
                n + 100,
            )
        )
    responses.append(resp(first_calls, "先确认现象：查询关键指标，建立异常时间线。"))

    n += 2
    if log:
        responses.append(
            resp(
                [
                    _call(
                        "search_logs",
                        {
                            "service": log.get("service"),
                            "keyword": log.get("keyword"),
                            "minutes": log.get("minutes", 90),
                            "limit": 30,
                        },
                        n,
                    )
                ],
                "指标已定位异常，下一步抽取错误日志签名。",
            )
        )

    n += 1
    calls: list[ToolCall] = []
    if deploy:
        calls.append(
            _call(
                "list_deployments",
                {"service": deploy.get("service"), "minutes": deploy.get("minutes", 180)},
                n,
            )
        )
    if trace_id:
        calls.append(_call("get_trace", {"trace_id": trace_id}, n + 100))
    if calls:
        responses.append(resp(calls, "核对同期发布变更，并下钻错误 trace 的最深 span。"))

    n += 2
    knowledge_calls = []
    if replay.get("runbook_query"):
        knowledge_calls.append(
            _call("search_runbooks", {"query": replay["runbook_query"], "top_k": 3}, n)
        )
    if replay.get("similar_query"):
        knowledge_calls.append(
            _call(
                "recall_similar_incidents",
                {"symptom": replay["similar_query"], "top_k": 3},
                n + 100,
            )
        )
    if knowledge_calls:
        responses.append(resp(knowledge_calls, "检索处置手册与历史相似事件，交叉验证根因。"))

    n += 2
    responses.append(
        resp([_call("submit_diagnosis", diagnosis, n)], "证据链已闭合，提交结构化诊断。")
    )
    return responses


class OracleReplayLLM:
    def __init__(self, case: dict[str, Any]):
        self.case = case
        self.model = "oracle-replay"
        self._responses = build_oracle_responses(case)
        self.calls: list[list[Any]] = []

    def complete(self, messages, tools=None) -> LLMResponse:
        self.calls.append(copy.deepcopy(messages))
        if not self._responses:
            return LLMResponse(content="[oracle replay exhausted]", model=self.model)
        return self._responses.pop(0)

    def summarize(self, prompt: str, max_tokens: int = 500) -> str:
        return "[oracle replay summary] " + prompt[:max_tokens]


class NaiveReplayLLM:
    """Negative control: confidently submits a diagnosis without evidence."""

    def __init__(self, case: dict[str, Any]):
        self.case = case
        self.model = "naive-replay"
        self._sent = False

    def complete(self, messages, tools=None) -> LLMResponse:
        if not self._sent:
            self._sent = True
            return LLMResponse(
                content="",
                tool_calls=[
                    ToolCall(
                        id="call_naive_1",
                        name="submit_diagnosis",
                        arguments={
                            "service": "unknown-service",
                            "category": "unknown",
                            "severity": "P2",
                            "confidence": 0.99,
                            "root_cause": "看起来像网络问题",
                            "summary": "未查询任何证据，直接给出猜测。",
                            "evidence": [],
                            "remediation": ["重启所有服务"],
                        },
                    )
                ],
                usage=Usage(input_tokens=500, output_tokens=60),
                model=self.model,
                stop_reason="tool_calls",
            )
        return LLMResponse(content="我认为是网络问题。", model=self.model)

    def summarize(self, prompt: str, max_tokens: int = 500) -> str:
        return "summary"


def load_case(path: str) -> dict[str, Any]:
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def ensure_case(case: dict[str, Any]) -> dict[str, Any]:
    if "expected" not in case or "id" not in case:
        raise LLMError(f"invalid replay case: missing id/expected in {case!r}")
    return case
