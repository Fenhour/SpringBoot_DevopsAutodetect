from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Iterable

EVENT_SCHEMA_VERSION = 1

EVENT_TYPES: tuple[str, ...] = (
    "session_start",
    "session_resume",
    "turn_start",
    "turn_end",
    "tool_call",
    "tool_result",
    "hook_decision",
    "policy_decision",
    "compaction",
    "memory_read",
    "memory_write",
    "retrieval",
    "checkpoint_created",
    "plan_updated",
    "budget_aborted",
    "diagnosis_submitted",
    "session_end",
    "error",
)

REQUIRED_PAYLOAD: dict[str, tuple[str, ...]] = {
    "session_start": ("task", "model", "task_type"),
    "session_resume": ("checkpoint_id", "turn"),
    "turn_start": ("turn",),
    "turn_end": ("turn", "model", "usage", "stop_reason", "latency_ms"),
    "tool_call": ("call_id", "name", "effect"),
    "tool_result": ("call_id", "name", "is_error", "retries", "duration_ms"),
    "hook_decision": ("hook", "tool", "action"),
    "policy_decision": ("tool", "verdict", "rule"),
    "compaction": ("before_tokens", "after_tokens", "dropped_messages"),
    "memory_read": ("kind", "count"),
    "memory_write": ("kind", "memory_id"),
    "retrieval": ("tool", "query", "hits"),
    "checkpoint_created": ("checkpoint_id", "turn"),
    "plan_updated": ("turn", "steps"),
    "budget_aborted": ("reason", "turn"),
    "diagnosis_submitted": ("service", "category", "confidence"),
    "session_end": ("status", "turns", "usage", "cost_usd", "duration_ms"),
    "error": ("where", "message"),
}


class EventContractError(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class AgentEvent:
    session_id: str
    seq: int
    ts: float
    type: str
    payload: dict[str, Any]
    schema_version: int = EVENT_SCHEMA_VERSION

    def __post_init__(self) -> None:
        if self.schema_version != EVENT_SCHEMA_VERSION:
            raise EventContractError(f"unsupported schema_version={self.schema_version}")
        if self.type not in EVENT_TYPES:
            raise EventContractError(f"unknown event type={self.type}")
        missing = [k for k in REQUIRED_PAYLOAD.get(self.type, ()) if k not in self.payload]
        if missing:
            raise EventContractError(f"{self.type} missing payload keys: {missing}")

    def to_dict(self) -> dict[str, Any]:
        return {
            "session_id": self.session_id,
            "seq": self.seq,
            "ts": self.ts,
            "type": self.type,
            "payload": self.payload,
            "schema_version": self.schema_version,
        }


EventHandler = Callable[[AgentEvent], None]


@dataclass
class Subscription:
    handler: EventHandler
    types: set[str] | None = None


class EventBus:
    """Single-writer, multi-consumer event stream.

    The loop is the only producer. Consumers are isolated: one failing consumer
    never breaks the loop or other consumers. Seq is monotonic per session.
    """

    def __init__(self, session_id: str, keep_history: bool = True, start_seq: int = 0):
        self.session_id = session_id
        self.last_event_ts = time.time()
        self._seq = start_seq
        self._lock = threading.RLock()
        self._subs: list[Subscription] = []
        self._history: list[AgentEvent] = []
        self._keep_history = keep_history

    def set_seq(self, seq: int) -> None:
        with self._lock:
            self._seq = max(self._seq, int(seq))

    def subscribe(
        self,
        handler: EventHandler,
        types: Iterable[str] | None = None,
    ) -> None:
        with self._lock:
            self._subs.append(Subscription(handler, set(types) if types else None))

    def emit(self, event_type: str, **payload: Any) -> AgentEvent:
        with self._lock:
            self._seq += 1
            ev = AgentEvent(
                session_id=self.session_id,
                seq=self._seq,
                ts=time.time(),
                type=event_type,
                payload=payload,
            )
            self.last_event_ts = ev.ts
            if self._keep_history:
                self._history.append(ev)
            subs = list(self._subs)
        for sub in subs:
            if sub.types is not None and event_type not in sub.types:
                continue
            try:
                sub.handler(ev)
            except Exception as exc:  # consumer isolation is deliberate
                print(f"[event-consumer-error] {event_type}: {exc}")
        return ev

    def history(self, after_seq: int = 0) -> list[AgentEvent]:
        with self._lock:
            return [e for e in self._history if e.seq > after_seq]

    @property
    def seq(self) -> int:
        with self._lock:
            return self._seq
