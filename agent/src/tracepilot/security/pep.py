from __future__ import annotations

import sys
from dataclasses import dataclass
from typing import Any, Protocol

from tracepilot.core.hooks import HookDecision
from tracepilot.security.policy import PolicyEngine


class Approver(Protocol):
    def ask(self, intent: str, operation: str, impact: str, advice: str,
            timeout_seconds: int = 600) -> bool: ...


@dataclass
class DenyApprover:
    def ask(self, intent: str, operation: str, impact: str, advice: str,
            timeout_seconds: int = 600) -> bool:
        return False


@dataclass
class AutoApproveApprover:
    """Only for tests that explicitly opt in. Not a production default."""

    def ask(self, intent: str, operation: str, impact: str, advice: str,
            timeout_seconds: int = 600) -> bool:
        return True


@dataclass
class CliApprover:
    def ask(self, intent: str, operation: str, impact: str, advice: str,
            timeout_seconds: int = 600) -> bool:
        if not sys.stdin.isatty():
            print("[approval] 非交互环境，按 fail-closed 拒绝")
            return False
        print("\n=== 需要人工确认 ===")
        print(f"意图: {intent}")
        print(f"操作: {operation}")
        print(f"影响: {impact}")
        print(f"建议: {advice}")
        try:
            answer = input("批准执行? [y/N] ").strip().lower()
        except (EOFError, KeyboardInterrupt):
            return False
        return answer in {"y", "yes"}


class PolicyPEP:
    """PreToolUse policy enforcement point with approval memory."""

    def __init__(self, pdp: PolicyEngine, approver: Approver | None = None,
                 ask_timeout: int = 600):
        self.pdp = pdp
        self.approver = approver or DenyApprover()
        self.ask_timeout = ask_timeout

    def pre_tool_use(self, tool_name: str, tool_input: dict[str, Any],
                     ctx: Any, effect: str, is_egress: bool = False) -> HookDecision:
        policy_ctx = {
            "effect": effect,
            "tool_is_egress": is_egress,
            "session_tainted": bool(ctx.session_tainted),
            "param_from_untrusted": bool(ctx.session_tainted and is_egress),
            "env": "prod",
        }
        decision = self.pdp.evaluate(tool_name, tool_input, policy_ctx)
        if getattr(ctx, "bus", None):
            ctx.bus.emit(
                "policy_decision",
                tool=tool_name,
                verdict=decision.verdict,
                rule=decision.rule,
                reason=decision.reason,
                escalated=decision.escalated,
                tainted=bool(ctx.session_tainted),
            )
        if decision.verdict == "allow":
            return HookDecision("allow")
        if decision.verdict == "deny":
            return HookDecision("deny", reason=f"策略拒绝: {decision.reason}")

        # ask: read-only/low-risk tools never reach here by policy design.
        key = (tool_name, effect)
        if key in ctx.approved:
            return HookDecision("allow")
        if getattr(ctx, "auto_approve", False):
            ctx.approved.add(key)
            return HookDecision("allow")
        approved = self.approver.ask(
            intent=ctx.intent or "完成当前排障任务",
            operation=self._render(tool_name, tool_input),
            impact=f"副作用={effect}; 会话污点={bool(ctx.session_tainted)}",
            advice=decision.reason,
            timeout_seconds=self.ask_timeout,
        )
        if approved:
            ctx.approved.add(key)
            return HookDecision("allow")
        return HookDecision(
            "deny",
            reason="操作未获人工批准（驳回或超时）。请改用只读方式，或说明为何必须执行。",
        )

    @staticmethod
    def _render(tool: str, params: dict[str, Any]) -> str:
        args = ", ".join(f"{k}={str(v)[:100]}" for k, v in params.items())
        return f"{tool}({args})"
