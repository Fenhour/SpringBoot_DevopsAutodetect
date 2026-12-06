from __future__ import annotations

import json
import time
from typing import Any

from openai import OpenAI

from tracepilot.config import LLMConfig
from tracepilot.contracts.messages import LLMResponse, Message, ToolCall, Usage
from tracepilot.llm.base import LLMError


def _to_openai_messages(messages: list[Message]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for m in messages:
        item: dict[str, Any] = {"role": m.role}
        if m.role == "assistant" and m.tool_calls:
            item["content"] = m.content or ""
            item["tool_calls"] = [
                {
                    "id": c.id,
                    "type": "function",
                    "function": {
                        "name": c.name,
                        "arguments": c.raw_arguments
                        if c.raw_arguments is not None
                        else json.dumps(c.arguments, ensure_ascii=False),
                    },
                }
                for c in m.tool_calls
            ]
        else:
            item["content"] = m.content or ""
        if m.role == "tool":
            item["tool_call_id"] = m.tool_call_id or ""
        if m.role == "assistant" and not m.tool_calls:
            item.pop("tool_calls", None)
        out.append(item)
    return out


class OpenAICompatClient:
    """Works with DeepSeek, Qwen, OpenAI and any OpenAI-compatible endpoint."""

    def __init__(self, cfg: LLMConfig):
        if not cfg.api_key:
            raise LLMError(
                "No API key. Set DEEPSEEK_API_KEY, OPENAI_API_KEY or TRACEPILOT_API_KEY, "
                "or run with --provider replay."
            )
        self.cfg = cfg
        self.model = cfg.model
        self._client = OpenAI(
            api_key=cfg.api_key,
            base_url=cfg.base_url,
            timeout=cfg.timeout_seconds,
            max_retries=2,
        )

    def complete(
        self,
        messages: list[Message],
        tools: list[dict[str, Any]] | None = None,
    ) -> LLMResponse:
        started = time.perf_counter()
        kwargs: dict[str, Any] = {
            "model": self.cfg.model,
            "messages": _to_openai_messages(messages),
            "temperature": self.cfg.temperature,
            "max_tokens": self.cfg.max_output_tokens,
        }
        if tools:
            kwargs["tools"] = tools
            kwargs["tool_choice"] = "auto"
        try:
            resp = self._client.chat.completions.create(**kwargs)
        except Exception as exc:  # normalize provider errors for the runtime
            raise LLMError(f"LLM request failed: {type(exc).__name__}: {exc}") from exc

        choice = resp.choices[0]
        msg = choice.message
        calls: list[ToolCall] = []
        for tc in msg.tool_calls or []:
            raw = tc.function.arguments or "{}"
            try:
                args = json.loads(raw)
                parse_error = None
            except json.JSONDecodeError as exc:
                args = {}
                parse_error = str(exc)
            calls.append(
                ToolCall(
                    id=tc.id,
                    name=tc.function.name,
                    arguments=args if isinstance(args, dict) else {},
                    raw_arguments=raw,
                    parse_error=parse_error,
                )
            )
        usage_obj = resp.usage
        cached = 0
        if usage_obj is not None:
            cached = int(getattr(usage_obj, "prompt_cache_hit_tokens", 0) or 0)
            details = getattr(usage_obj, "prompt_tokens_details", None)
            if not cached and details is not None:
                cached = int(getattr(details, "cached_tokens", 0) or 0)
        usage = Usage(
            input_tokens=int(getattr(usage_obj, "prompt_tokens", 0) or 0),
            output_tokens=int(getattr(usage_obj, "completion_tokens", 0) or 0),
            cached_input_tokens=cached,
        )
        return LLMResponse(
            content=msg.content,
            tool_calls=calls,
            usage=usage,
            model=resp.model or self.cfg.model,
            stop_reason=choice.finish_reason or "stop",
            latency_ms=int((time.perf_counter() - started) * 1000),
        )

    def summarize(self, prompt: str, max_tokens: int = 500) -> str:
        resp = self._client.chat.completions.create(
            model=self.cfg.model,
            messages=[{"role": "user", "content": prompt}],
            temperature=0.0,
            max_tokens=max_tokens,
        )
        return resp.choices[0].message.content or ""
