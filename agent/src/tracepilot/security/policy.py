from __future__ import annotations

import fnmatch
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

import yaml

Verdict = Literal["allow", "ask", "deny"]
_RANK = {"deny": 2, "ask": 1, "allow": 0}


@dataclass
class PolicyRule:
    tool: str
    decision: Verdict
    param_patterns: dict[str, str] = field(default_factory=dict)
    context_conditions: dict[str, Any] = field(default_factory=dict)
    reason: str = ""

    def matches(self, tool: str, params: dict[str, Any], ctx: dict[str, Any]) -> bool:
        if not fnmatch.fnmatch(tool, self.tool):
            return False
        for key, pattern in self.param_patterns.items():
            if not re.search(pattern, str(params.get(key, "")), re.IGNORECASE):
                return False
        for key, expected in self.context_conditions.items():
            if ctx.get(key) != expected:
                return False
        return True


@dataclass
class PolicyDecision:
    verdict: Verdict
    reason: str
    rule: str = "default"
    escalated: bool = False


class PolicyEngine:
    """PDP: policy is data, deny wins, default is explicit and never allow."""

    def __init__(self, rules: list[PolicyRule], default: Verdict = "ask"):
        self.rules = rules
        self.default = default

    @classmethod
    def from_yaml(cls, path: Path) -> "PolicyEngine":
        raw = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
        rules = [
            PolicyRule(
                tool=r["tool"],
                decision=r["decision"],
                param_patterns=r.get("param_patterns", {}) or {},
                context_conditions=r.get("context_conditions", {}) or {},
                reason=r.get("reason", ""),
            )
            for r in raw.get("rules", [])
        ]
        return cls(rules, default=raw.get("default", "ask"))

    def evaluate(self, tool: str, params: dict[str, Any], ctx: dict[str, Any]) -> PolicyDecision:
        hits = [r for r in self.rules if r.matches(tool, params, ctx)]
        if hits:
            top = max(hits, key=lambda r: _RANK[r.decision])
            decision = PolicyDecision(top.decision, top.reason, rule=f"tool={top.tool}")
        else:
            decision = PolicyDecision(self.default, "未匹配任何规则，走默认策略", rule="default")

        # Escalation 1: parameters derived from untrusted content.
        if ctx.get("param_from_untrusted") and decision.verdict != "deny":
            decision.verdict = "ask" if decision.verdict == "allow" else "deny"
            decision.escalated = True
            decision.reason += "；参数来源不可信，自动升一级"
        # Escalation 2: session taint + egress = information-flow violation.
        if ctx.get("session_tainted") and ctx.get("tool_is_egress") and decision.verdict != "deny":
            decision = PolicyDecision(
                "deny",
                "会话已接触疑似注入内容，外向写操作被信息流策略拒绝",
                rule="taint-egress",
                escalated=True,
            )
        return decision
