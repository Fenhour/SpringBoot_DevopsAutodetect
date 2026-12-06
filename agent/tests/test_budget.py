from __future__ import annotations

from tracepilot.config import BudgetConfig
from tracepilot.contracts.messages import Usage
from tracepilot.core.budget import Budget


def test_budget_aborts_on_turns():
    b = Budget(BudgetConfig(max_turns=2))
    assert b.check() is None
    b.record_turn(Usage(input_tokens=10, output_tokens=5), 0.001)
    b.record_turn(Usage(input_tokens=10, output_tokens=5), 0.001)
    assert "max_turns" in (b.check() or "")


def test_budget_aborts_on_tokens_and_cost():
    b = Budget(BudgetConfig(max_total_tokens=100, max_cost_usd=0.01))
    b.record_turn(Usage(input_tokens=80, output_tokens=30), 0.02)
    reason = b.check() or ""
    assert "max_total_tokens" in reason or "max_cost_usd" in reason


def test_budget_snapshot_keeps_cached_tokens():
    b = Budget(BudgetConfig())
    b.record_turn(Usage(input_tokens=100, output_tokens=20, cached_input_tokens=40), 0.001)
    snap = b.state.snapshot()
    assert snap["cached_input_tokens"] == 40
    assert snap["total_tokens"] == 120
