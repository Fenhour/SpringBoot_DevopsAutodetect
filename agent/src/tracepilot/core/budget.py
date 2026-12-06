from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any

from tracepilot.config import BudgetConfig
from tracepilot.contracts.messages import Usage


@dataclass
class BudgetState:
    turns: int = 0
    tool_calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    cached_input_tokens: int = 0
    cost_usd: float = 0.0
    started_at: float = field(default_factory=time.time)

    def record_usage(self, usage: Usage, cost_usd: float) -> None:
        self.input_tokens += usage.input_tokens
        self.output_tokens += usage.output_tokens
        self.cached_input_tokens += usage.cached_input_tokens
        self.cost_usd += cost_usd

    @property
    def total_tokens(self) -> int:
        return self.input_tokens + self.output_tokens

    @property
    def elapsed_seconds(self) -> float:
        return time.time() - self.started_at

    def snapshot(self) -> dict[str, Any]:
        return {
            "turns": self.turns,
            "tool_calls": self.tool_calls,
            "input_tokens": self.input_tokens,
            "output_tokens": self.output_tokens,
            "total_tokens": self.total_tokens,
            "cached_input_tokens": self.cached_input_tokens,
            "cost_usd": round(self.cost_usd, 6),
            "elapsed_seconds": round(self.elapsed_seconds, 3),
        }


class Budget:
    def __init__(self, cfg: BudgetConfig):
        self.cfg = cfg
        self.state = BudgetState()

    def check(self) -> str | None:
        s, c = self.state, self.cfg
        if s.turns >= c.max_turns:
            return f"max_turns({c.max_turns})"
        if s.tool_calls >= c.max_tool_calls:
            return f"max_tool_calls({c.max_tool_calls})"
        if s.total_tokens >= c.max_total_tokens:
            return f"max_total_tokens({c.max_total_tokens})"
        if s.cost_usd >= c.max_cost_usd:
            return f"max_cost_usd({c.max_cost_usd})"
        if s.elapsed_seconds >= c.max_seconds:
            return f"max_seconds({c.max_seconds})"
        return None

    def record_turn(self, usage: Usage, cost_usd: float) -> None:
        self.state.turns += 1
        self.state.record_usage(usage, cost_usd)
