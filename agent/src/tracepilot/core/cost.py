from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from tracepilot.contracts.messages import Usage


@dataclass(slots=True)
class CostLedger:
    pricing: dict[str, Any]
    model: str

    def _rates(self) -> dict[str, float]:
        models = self.pricing.get("models", {})
        rates = models.get(self.model) or models.get("default") or {}
        return {
            "input": float(rates.get("input_per_mtok", 0.5)),
            "cached": float(rates.get("cached_input_per_mtok", 0.1)),
            "output": float(rates.get("output_per_mtok", 1.5)),
        }

    def cost_usd(self, usage: Usage) -> float:
        r = self._rates()
        cached = min(usage.cached_input_tokens, usage.input_tokens)
        uncached = max(usage.input_tokens - cached, 0)
        return (
            uncached / 1_000_000 * r["input"]
            + cached / 1_000_000 * r["cached"]
            + usage.output_tokens / 1_000_000 * r["output"]
        )
