from __future__ import annotations

import pytest

from tracepilot.contracts.events import AgentEvent, EventBus, EventContractError


def test_event_requires_payload_fields():
    with pytest.raises(EventContractError):
        AgentEvent("s", 1, 0.0, "tool_call", {"call_id": "c1", "name": "x"})


def test_unknown_event_type_rejected():
    with pytest.raises(EventContractError):
        AgentEvent("s", 1, 0.0, "not_a_real_event", {})


def test_event_bus_seq_and_history():
    bus = EventBus("s1")
    a = bus.emit("turn_start", turn=1)
    b = bus.emit("turn_start", turn=2)
    assert (a.seq, b.seq) == (1, 2)
    assert [e.seq for e in bus.history(1)] == [2]
    assert bus.last_event_ts >= a.ts


def test_consumer_isolation(capsys):
    bus = EventBus("s1")
    seen = []

    def bad(_ev):
        raise RuntimeError("boom")

    bus.subscribe(bad)
    bus.subscribe(lambda ev: seen.append(ev.type))
    bus.emit("turn_start", turn=1)
    assert seen == ["turn_start"]
    assert "event-consumer-error" in capsys.readouterr().out


def test_type_filtered_subscription():
    bus = EventBus("s1")
    seen = []
    bus.subscribe(lambda ev: seen.append(ev.type), types={"tool_call"})
    bus.emit("turn_start", turn=1)
    bus.emit("tool_call", call_id="c", name="x", effect="read_only")
    assert seen == ["tool_call"]
