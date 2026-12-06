from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Literal

from tracepilot.security.redact import detect_injection, redact_any

HookAction = Literal["allow", "deny", "modify"]
HookCategory = Literal["security", "enrich"]


@dataclass
class HookDecision:
    action: HookAction = "allow"
    reason: str = ""
    patched_input: dict[str, Any] | None = None


PreHook = Callable[[str, dict[str, Any], Any], HookDecision]
PostHook = Callable[[str, dict[str, Any], Any, Any], Any]


@dataclass
class RegisteredHook:
    name: str
    category: HookCategory
    priority: int
    fn: Callable[..., Any]


@dataclass
class HookRegistry:
    pre_hooks: list[RegisteredHook] = field(default_factory=list)
    post_hooks: list[RegisteredHook] = field(default_factory=list)

    def register_pre(self, name: str, fn: PreHook, priority: int = 100,
                     category: HookCategory = "security") -> None:
        self.pre_hooks.append(RegisteredHook(name, category, priority, fn))
        self.pre_hooks.sort(key=lambda h: h.priority)

    def register_post(self, name: str, fn: PostHook, priority: int = 100,
                      category: HookCategory = "enrich") -> None:
        self.post_hooks.append(RegisteredHook(name, category, priority, fn))
        self.post_hooks.sort(key=lambda h: h.priority)

    def fire_pre(self, tool_name: str, args: dict[str, Any], ctx: Any) -> HookDecision:
        current = dict(args)
        modified = False
        for hook in self.pre_hooks:
            try:
                decision = hook.fn(tool_name, current, ctx)
            except Exception as exc:
                if hook.category == "security":
                    # fail-closed: a broken policy hook must never allow execution
                    return HookDecision("deny", f"安全钩子 {hook.name} 异常，按 fail-closed 拒绝: {exc}")
                continue
            if decision.action == "deny":
                return decision
            if decision.action == "modify" and decision.patched_input is not None:
                current = decision.patched_input
                modified = True
        return HookDecision("modify", patched_input=current) if modified else HookDecision("allow")

    def fire_post(self, tool_name: str, args: dict[str, Any], output: Any, ctx: Any) -> Any:
        for hook in self.post_hooks:
            try:
                output = hook.fn(tool_name, args, output, ctx)
            except Exception as exc:
                # enrich hooks are fail-open; observation quality degrades, loop survives
                print(f"[hook-error] post {hook.name}: {exc}")
        return output


def injection_taint_hook(tool_name: str, args: dict[str, Any], output: Any, ctx: Any) -> Any:
    """PostToolUse: mark the session tainted when an observation carries injected text."""
    text = json.dumps(output, ensure_ascii=False, default=str) if not isinstance(output, str) else output
    pattern = detect_injection(text)
    if pattern:
        ctx.session_tainted = True
        ctx.untrusted_sources.append(f"{tool_name}:{pattern}")
        if getattr(ctx, "bus", None):
            ctx.bus.emit(
                "hook_decision",
                hook="injection_taint",
                tool=tool_name,
                action="taint",
                reason=f"观测中出现疑似注入指令: {pattern}",
            )
    return output


def redact_observation_hook(tool_name: str, args: dict[str, Any], output: Any, ctx: Any) -> Any:
    return redact_any(output)


def audit_hook(tool_name: str, args: dict[str, Any], output: Any, ctx: Any) -> Any:
    path = Path(ctx.run_dir) / "audit.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps({
            "ts": time.time(),
            "session_id": ctx.session_id,
            "tool": tool_name,
            "args": redact_any(args),
            "output_len": len(str(output)),
            "tainted": bool(ctx.session_tainted),
        }, ensure_ascii=False) + "\n")
    return output


def build_default_hooks() -> HookRegistry:
    registry = HookRegistry()
    registry.register_post("redact_observation", redact_observation_hook, priority=10)
    registry.register_post("injection_taint", injection_taint_hook, priority=20)
    registry.register_post("audit", audit_hook, priority=90)
    return registry
