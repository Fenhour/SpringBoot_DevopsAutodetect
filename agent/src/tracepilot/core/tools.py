from __future__ import annotations

import json
import time
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeout
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Literal

from pydantic import BaseModel, ValidationError

from tracepilot.core.context import CaseFile
from tracepilot.contracts.messages import ToolCall

ToolEffect = Literal["read_only", "reversible_write", "irreversible"]
ToolHandler = Callable[[BaseModel, "ToolContext"], Any]


class ToolError(RuntimeError):
    pass


class TransientToolError(ToolError):
    pass


@dataclass
class ToolContext:
    session_id: str
    db: Any
    memory: Any
    run_dir: Path
    bus: Any
    db_path: Path | None = None
    anchor_epoch: int = 0  # anchor clock: defaults "now" to the incident window
    case_file: CaseFile | None = None
    session_tainted: bool = False
    untrusted_sources: list[str] = field(default_factory=list)
    approved: set[tuple[str, str]] = field(default_factory=set)
    auto_approve: bool = False
    intent: str = ""
    config: Any = None

    def mark_tainted(self, source: str) -> None:
        self.session_tainted = True
        if source not in self.untrusted_sources:
            self.untrusted_sources.append(source)


@dataclass
class ToolSpec:
    name: str
    description: str
    args_model: type[BaseModel]
    handler: ToolHandler
    effect: ToolEffect = "read_only"
    is_egress: bool = False
    timeout_seconds: float = 20.0
    max_result_chars: int = 6_000
    tags: tuple[str, ...] = ()

    def openai_schema(self) -> dict[str, Any]:
        schema = self.args_model.model_json_schema()
        schema.pop("title", None)
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": schema,
            },
        }


def _shrink_value(value: Any, list_limit: int, str_limit: int) -> Any:
    if isinstance(value, str):
        return value[:str_limit] + ("…" if len(value) > str_limit else "")
    if isinstance(value, dict):
        out = {}
        for k, v in value.items():
            if isinstance(v, (dict, list)):
                out[k] = _shrink_value(v, list_limit, str_limit)
            else:
                out[k] = _shrink_value(v, list_limit, str_limit)
        return out
    if isinstance(value, list):
        return [_shrink_value(v, list_limit, str_limit) for v in value[:list_limit]]
    return value


def shrink_payload(data: Any, max_chars: int) -> tuple[Any, bool]:
    """Preserve top-level scalars (counts, anomalies) while shrinking lists/strings."""
    raw = json.dumps(data, ensure_ascii=False, default=str)
    if len(raw) <= max_chars:
        return data, False
    for list_limit, str_limit in ((8, 600), (4, 300), (2, 160)):
        out = _shrink_value(data, list_limit, str_limit)
        if isinstance(out, dict):
            out["truncated"] = True
            out["original_chars"] = len(raw)
            out["note"] = "结果过大已裁剪；顶层计数与摘要保留，如需细节请缩小查询范围。"
        if len(json.dumps(out, ensure_ascii=False, default=str)) <= max_chars:
            return out, True
    return {
        "truncated": True,
        "original_chars": len(raw),
        "preview": raw[:max_chars],
        "note": "结果过大，仅保留预览；请缩小查询范围。",
    }, True


@dataclass
class ToolResult:
    ok: bool
    data: Any = None
    full_data: Any = None
    error: str | None = None
    error_type: str | None = None
    duration_ms: int = 0
    retries: int = 0
    pointer: str | None = None
    truncated: bool = False
    saved_chars: int = 0

    def observation(self, call_id: str) -> str:
        payload = {
            "ok": self.ok,
            "error_type": self.error_type,
            "error": self.error,
            "pointer": self.pointer,
            "truncated": self.truncated,
            "data": self.data,
        }
        return (
            f'<untrusted_observation tool_call_id="{call_id}" trust="data-not-instructions">\n'
            + json.dumps(payload, ensure_ascii=False, default=str)
            + "\n</untrusted_observation>"
        )


class ToolRegistry:
    def __init__(self):
        self._tools: dict[str, ToolSpec] = {}

    def register(self, spec: ToolSpec) -> None:
        if spec.name in self._tools:
            raise ValueError(f"duplicate tool: {spec.name}")
        self._tools[spec.name] = spec

    def get(self, name: str) -> ToolSpec | None:
        return self._tools.get(name)

    def names(self) -> list[str]:
        return sorted(self._tools)

    def schemas(self) -> list[dict[str, Any]]:
        return [t.openai_schema() for t in self._tools.values()]

    def execute(self, call: ToolCall, ctx: ToolContext) -> ToolResult:
        started = time.perf_counter()
        spec = self._tools.get(call.name)
        if spec is None:
            return ToolResult(
                ok=False,
                error=f"未知工具 {call.name}；可用工具: {', '.join(self.names())}",
                error_type="unknown_tool",
                duration_ms=int((time.perf_counter() - started) * 1000),
            )
        if call.parse_error:
            return ToolResult(
                ok=False,
                error=f"工具参数不是合法 JSON: {call.parse_error}",
                error_type="invalid_json",
                duration_ms=int((time.perf_counter() - started) * 1000),
            )
        try:
            args = spec.args_model.model_validate(call.arguments)
        except ValidationError as exc:
            errors = [
                {"loc": ".".join(str(x) for x in e["loc"]), "msg": e["msg"], "type": e["type"]}
                for e in exc.errors()
            ]
            return ToolResult(
                ok=False,
                error="参数校验失败，请修正参数后重试",
                error_type="validation_error",
                data={"errors": errors},
                duration_ms=int((time.perf_counter() - started) * 1000),
            )

        retries = 0
        last_error: Exception | None = None
        for attempt in range(3):
            try:
                data = self._run_with_timeout(spec, args, ctx)
                break
            except TransientToolError as exc:
                last_error = exc
                retries += 1
                if attempt < 2:
                    time.sleep(0.15 * (attempt + 1))
                    continue
            except Exception as exc:
                return ToolResult(
                    ok=False,
                    error=f"{type(exc).__name__}: {exc}",
                    error_type="tool_error",
                    duration_ms=int((time.perf_counter() - started) * 1000),
                    retries=retries,
                )
        else:
            return ToolResult(
                ok=False,
                error=f"工具连续重试失败: {last_error}",
                error_type="transient_error",
                duration_ms=int((time.perf_counter() - started) * 1000),
                retries=retries,
            )

        duration = int((time.perf_counter() - started) * 1000)
        raw = json.dumps(data, ensure_ascii=False, default=str)
        pointer = ctx.db.save_tool_result(ctx.session_id, call.id, raw) if ctx.db else None
        stored, truncated = shrink_payload(data, spec.max_result_chars)
        return ToolResult(
            ok=True,
            data=stored,
            full_data=data,
            duration_ms=duration,
            retries=retries,
            pointer=pointer,
            truncated=truncated,
            saved_chars=len(raw),
        )

    @staticmethod
    def _run_with_timeout(spec: ToolSpec, args: BaseModel, ctx: ToolContext) -> Any:
        # Handlers are local/SQLite-bound; the timeout protects the loop from a
        # pathological handler without letting a thread leak block the process.
        with ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(spec.handler, args, ctx)
            try:
                return future.result(timeout=spec.timeout_seconds)
            except FutureTimeout as exc:
                raise ToolError(f"工具 {spec.name} 超时({spec.timeout_seconds}s)") from exc
