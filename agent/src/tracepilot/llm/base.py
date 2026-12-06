from __future__ import annotations

from typing import Any, Protocol, runtime_checkable

from tracepilot.contracts.messages import LLMResponse, Message


class LLMError(RuntimeError):
    pass


@runtime_checkable
class LLMClient(Protocol):
    model: str

    def complete(
        self,
        messages: list[Message],
        tools: list[dict[str, Any]] | None = None,
    ) -> LLMResponse: ...

    def summarize(self, prompt: str, max_tokens: int = 500) -> str: ...
