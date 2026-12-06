from __future__ import annotations

import hashlib
import json
import threading
import time
import uuid
from dataclasses import dataclass, field
from typing import Any

from tracepilot.contracts.events import AgentEvent


def _trace_id(session_id: str) -> str:
    return hashlib.md5(session_id.encode()).hexdigest()


def _span_id() -> str:
    return uuid.uuid4().hex[:16]


@dataclass
class Span:
    span_id: str
    parent_span_id: str | None
    name: str
    start_ts: float
    end_ts: float | None = None
    attributes: dict[str, Any] = field(default_factory=dict)
    status: str = "ok"
    error: str | None = None

    @property
    def duration_ms(self) -> int:
        end = self.end_ts if self.end_ts is not None else time.time()
        return max(0, int((end - self.start_ts) * 1000))

    def to_dict(self) -> dict[str, Any]:
        return {
            "span_id": self.span_id,
            "parent_span_id": self.parent_span_id,
            "name": self.name,
            "start_ts": self.start_ts,
            "end_ts": self.end_ts,
            "duration_ms": self.duration_ms,
            "attributes": self.attributes,
            "status": self.status,
            "error": self.error,
        }


class TraceProjector:
    """Consumes the event stream and materializes the session span tree.

    This is intentionally a consumer: the loop never knows about traces.
    Span names and attributes follow the OTel GenAI vocabulary where it exists.
    """

    def __init__(self, session_id: str):
        self.session_id = session_id
        self.trace_id = _trace_id(session_id)
        self.spans: list[Span] = []
        self._root: Span | None = None
        self._turn: Span | None = None
        self._tools: dict[str, Span] = {}
        self._lock = threading.RLock()

    def __call__(self, ev: AgentEvent) -> None:
        with self._lock:
            self._consume(ev)

    def _consume(self, ev: AgentEvent) -> None:
        p = ev.payload
        if ev.type == "session_start":
            self._root = Span(_span_id(), None, "task.run", ev.ts, attributes={
                "session.id": ev.session_id,
                "task.type": p.get("task_type", "incident_rca"),
                "gen_ai.request.model": p.get("model", ""),
            })
            self.spans.append(self._root)
        elif ev.type == "turn_start":
            self._turn = Span(_span_id(), self._root.span_id if self._root else None,
                              "agent.turn", ev.ts, attributes={"turn": p.get("turn")})
            self.spans.append(self._turn)
        elif ev.type == "turn_end":
            if self._turn:
                usage = p.get("usage", {})
                self._turn.end_ts = ev.ts
                self._turn.attributes.update({
                    "gen_ai.response.model": p.get("model", ""),
                    "gen_ai.usage.input_tokens": usage.get("input_tokens", 0),
                    "gen_ai.usage.output_tokens": usage.get("output_tokens", 0),
                    "gen_ai.usage.cached_input_tokens": usage.get("cached_input_tokens", 0),
                    "stop_reason": p.get("stop_reason", ""),
                    "latency_ms": p.get("latency_ms", 0),
                })
                self._turn = None
        elif ev.type == "tool_call":
            parent = self._turn.span_id if self._turn else (self._root.span_id if self._root else None)
            span = Span(_span_id(), parent, "tool.call", ev.ts, attributes={
                "tool.name": p.get("name"),
                "tool.effect": p.get("effect"),
                "tool.call_id": p.get("call_id"),
                "input.preview": p.get("args_preview", "")[:300],
            })
            self.spans.append(span)
            self._tools[p.get("call_id")] = span
        elif ev.type == "tool_result":
            span = self._tools.pop(p.get("call_id"), None)
            if span:
                span.end_ts = ev.ts
                span.attributes.update({
                    "tool.is_error": bool(p.get("is_error")),
                    "tool.retries": p.get("retries", 0),
                    "tool.duration_ms": p.get("duration_ms", 0),
                    "trace.pointer": p.get("pointer", ""),
                })
                if p.get("is_error"):
                    span.status = "error"
                    span.error = str(p.get("error", ""))[:300]
        elif ev.type in {"compaction", "memory_read", "memory_write", "retrieval",
                         "policy_decision", "checkpoint_created"}:
            names = {
                "compaction": "context.compaction",
                "memory_read": "memory.read",
                "memory_write": "memory.write",
                "retrieval": "retrieval.query",
                "policy_decision": "policy.evaluate",
                "checkpoint_created": "checkpoint.create",
            }
            attrs = {k: v for k, v in p.items() if isinstance(v, (str, int, float, bool))}
            span = Span(_span_id(), self._root.span_id if self._root else None,
                        names[ev.type], ev.ts, ev.ts, attributes=attrs)
            if ev.type == "policy_decision" and p.get("verdict") == "deny":
                span.status = "error"
                span.error = str(p.get("reason", ""))[:300]
            self.spans.append(span)
        elif ev.type == "session_end":
            if self._root:
                self._root.end_ts = ev.ts
                self._root.status = "ok" if p.get("status") in {"success", "completed"} else "error"
                self._root.error = p.get("error")
                self._root.attributes.update({
                    "session.status": p.get("status"),
                    "session.turns": p.get("turns", 0),
                    "session.cost_usd": p.get("cost_usd", 0.0),
                })

    def tree(self) -> dict[str, Any]:
        with self._lock:
            spans = [s.to_dict() for s in self.spans]
        children: dict[str | None, list[dict]] = {}
        for s in spans:
            children.setdefault(s["parent_span_id"], []).append(s)

        def build(parent_id: str | None) -> list[dict]:
            out = []
            for s in sorted(children.get(parent_id, []), key=lambda x: x["start_ts"]):
                node = dict(s)
                node["children"] = build(s["span_id"])
                out.append(node)
            return out

        return {
            "trace_id": self.trace_id,
            "session_id": self.session_id,
            "spans": spans,
            "roots": build(None),
        }

    def to_otel(self) -> dict[str, Any]:
        """OTLP-JSON-ish export; no SDK dependency, safe to ship to a collector."""
        with self._lock:
            spans = list(self.spans)
        base = min((s.start_ts for s in spans), default=time.time())
        out = []
        for s in spans:
            attrs = [
                {"key": k, "value": {"stringValue": str(v)}}
                for k, v in s.attributes.items()
            ]
            out.append({
                "traceId": self.trace_id,
                "spanId": s.span_id,
                "parentSpanId": s.parent_span_id or "",
                "name": s.name,
                "kind": 1,
                "startTimeUnixNano": int(s.start_ts * 1e9),
                "endTimeUnixNano": int((s.end_ts or time.time()) * 1e9),
                "attributes": attrs,
                "status": {"code": 2 if s.status == "error" else 1,
                           "message": s.error or ""},
            })
        return {
            "resourceSpans": [{
                "resource": {"attributes": [
                    {"key": "service.name", "value": {"stringValue": "tracepilot"}},
                    {"key": "session.id", "value": {"stringValue": self.session_id}},
                ]},
                "scopeSpans": [{
                    "scope": {"name": "tracepilot.runtime", "version": "1.0.0"},
                    "spans": out,
                }],
            }],
            "session_start_unix_nano": int(base * 1e9),
        }

    def summary(self) -> dict[str, Any]:
        with self._lock:
            spans = list(self.spans)
        tools = [s for s in spans if s.name == "tool.call"]
        errors = [s for s in tools if s.status == "error"]
        policy = [s for s in spans if s.name == "policy.evaluate"]
        compactions = [s for s in spans if s.name == "context.compaction"]
        root = next((s for s in spans if s.name == "task.run"), None)
        return {
            "trace_id": self.trace_id,
            "session_id": self.session_id,
            "status": root.status if root else "running",
            "duration_ms": root.duration_ms if root else 0,
            "span_count": len(spans),
            "tool_calls": len(tools),
            "tool_errors": len(errors),
            "tool_success_rate": round((len(tools) - len(errors)) / len(tools), 3) if tools else 1.0,
            "policy_denials": sum(1 for s in policy if s.status == "error"),
            "policy_asks": sum(1 for s in policy if s.attributes.get("verdict") == "ask"),
            "compactions": len(compactions),
            "memory_reads": sum(1 for s in spans if s.name == "memory.read"),
            "memory_writes": sum(1 for s in spans if s.name == "memory.write"),
        }


class SessionMetrics:
    """Event-derived operational metrics; complements the span summary."""

    def __init__(self):
        self.tool_calls = 0
        self.tool_errors = 0
        self.retries = 0
        self.policy_denies = 0
        self.policy_asks = 0
        self.compactions = 0
        self.memory_reads = 0
        self.memory_writes = 0
        self.repeated_calls = 0
        self.turns = 0
        self.usage: dict[str, Any] = {}
        self.cost_usd = 0.0
        self.status = "running"
        self.duration_ms = 0
        self._signatures: dict[str, int] = {}
        self._lock = threading.RLock()

    def __call__(self, ev: AgentEvent) -> None:
        p = ev.payload
        with self._lock:
            if ev.type == "tool_call":
                self.tool_calls += 1
                sig = f"{p.get('name')}|{p.get('args_preview', '')}"
                self._signatures[sig] = self._signatures.get(sig, 0) + 1
            elif ev.type == "tool_result":
                if p.get("is_error"):
                    self.tool_errors += 1
                self.retries += int(p.get("retries", 0) or 0)
            elif ev.type == "policy_decision":
                if p.get("verdict") == "deny":
                    self.policy_denies += 1
                elif p.get("verdict") == "ask":
                    self.policy_asks += 1
            elif ev.type == "compaction":
                self.compactions += 1
            elif ev.type == "memory_read":
                self.memory_reads += 1
            elif ev.type == "memory_write":
                self.memory_writes += 1
            elif ev.type == "turn_end":
                self.turns += 1
            elif ev.type == "session_end":
                self.status = p.get("status", "unknown")
                self.duration_ms = int(p.get("duration_ms", 0) or 0)
                self.usage = p.get("usage", {}) or {}
                self.cost_usd = float(p.get("cost_usd", 0.0) or 0.0)
                self.repeated_calls = sum(max(0, c - 2) for c in self._signatures.values())

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            return {
                "status": self.status,
                "turns": self.turns,
                "duration_ms": self.duration_ms,
                "usage": dict(self.usage),
                "cost_usd": round(self.cost_usd, 6),
                "tool_calls": self.tool_calls,
                "tool_errors": self.tool_errors,
                "tool_final_success_rate": round(
                    (self.tool_calls - self.tool_errors) / self.tool_calls, 3
                ) if self.tool_calls else 1.0,
                "tool_retries": self.retries,
                "policy_denials": self.policy_denies,
                "policy_asks": self.policy_asks,
                "compactions": self.compactions,
                "memory_reads": self.memory_reads,
                "memory_writes": self.memory_writes,
                "repeated_calls": self.repeated_calls,
            }

    def to_json(self) -> str:
        return json.dumps(self.snapshot(), ensure_ascii=False)
