from __future__ import annotations

import json
import math
from dataclasses import dataclass, field
from typing import Any

from pydantic import BaseModel, Field

from tracepilot.contracts.messages import Message


def estimate_tokens(text: str) -> int:
    if not text:
        return 0
    # CJK is close to 1 token/char; JSON/English is closer to 4 chars/token.
    cjk = sum(1 for ch in text if "一" <= ch <= "鿿")
    other = len(text) - cjk
    return max(1, math.ceil(cjk * 1.1 + other / 4.0))


def messages_tokens(messages: list[Message]) -> int:
    total = 0
    for m in messages:
        total += 4 + estimate_tokens(m.content or "")
        for c in m.tool_calls:
            total += 8 + estimate_tokens(json.dumps(c.arguments, ensure_ascii=False))
    return total


class Evidence(BaseModel):
    id: str
    source: str
    detail: str


class CaseFile(BaseModel):
    symptom: str = ""
    affected_services: list[str] = Field(default_factory=list)
    anomalies: list[str] = Field(default_factory=list)
    error_signatures: list[str] = Field(default_factory=list)
    changes: list[str] = Field(default_factory=list)
    hypotheses: list[str] = Field(default_factory=list)
    evidence: list[Evidence] = Field(default_factory=list)
    references: list[str] = Field(default_factory=list)
    open_questions: list[str] = Field(default_factory=list)
    plan: list[str] = Field(default_factory=list)
    plan_current: int = 0
    notes: str = ""

    def add_evidence(self, source: str, detail: str, keep: int = 12) -> Evidence:
        ev = Evidence(id=f"E{len(self.evidence) + 1}", source=source, detail=detail[:400])
        self.evidence.append(ev)
        if len(self.evidence) > keep:
            self.evidence = self.evidence[-keep:]
            for i, item in enumerate(self.evidence, 1):
                item.id = f"E{i}"
        return ev

    def add_unique(self, field_name: str, value: str, keep: int = 8) -> None:
        values: list[str] = getattr(self, field_name)
        value = value.strip()
        if not value or value in values:
            return
        values.append(value[:300])
        if len(values) > keep:
            setattr(self, field_name, values[-keep:])

    def render(self) -> str:
        lines = ["<case_file>", f"症状: {self.symptom or '未填写'}"]
        if self.affected_services:
            lines.append("受影响服务: " + ", ".join(self.affected_services))
        for label, values in (
            ("异常指标", self.anomalies),
            ("错误签名", self.error_signatures),
            ("相关变更", self.changes),
            ("候选假设", self.hypotheses),
            ("参考知识", self.references),
            ("待验证", self.open_questions),
        ):
            if values:
                lines.append(f"{label}:")
                lines.extend(f"  - {v}" for v in values[-6:])
        if self.plan:
            lines.append("排查计划:")
            for i, step in enumerate(self.plan, 1):
                mark = "→" if i == self.plan_current else " "
                lines.append(f"  {mark} {i}. {step}")
        if self.evidence:
            lines.append("证据台账（提交诊断时必须引用）:")
            lines.extend(f"  {e.id} [{e.source}] {e.detail}" for e in self.evidence[-10:])
        if self.notes:
            lines.append(f"备注: {self.notes[:300]}")
        lines.append("</case_file>")
        return "\n".join(lines)


@dataclass
class ContextBuild:
    messages: list[Message]
    before_tokens: int
    after_tokens: int
    compacted: bool = False
    dropped_messages: int = 0
    summary: str = ""


class ContextManager:
    def __init__(self, max_context_tokens: int = 24_000, compact_ratio: float = 0.72,
                 keep_last: int = 8):
        self.max_context_tokens = max_context_tokens
        self.threshold = int(max_context_tokens * compact_ratio)
        self.keep_last = keep_last

    def build(self, system_prompt: str, task: str, history: list[Message],
              case_file: CaseFile, turn: int) -> ContextBuild:
        system = Message(
            role="system",
            content=system_prompt + "\n\n" + case_file.render(),
        )
        task_msg = Message(role="user", content=task)
        base = [system, task_msg] + history
        before = messages_tokens(base)
        if before <= self.threshold:
            return ContextBuild(base, before, before)

        kept = self._valid_tail(history, self.keep_last)
        dropped = history[: len(history) - len(kept)]
        summary_text = self._summarize(dropped, case_file, turn)
        summary_msg = Message(role="user", content=summary_text)
        compacted = [system, task_msg, summary_msg] + kept
        after = messages_tokens(compacted)
        return ContextBuild(
            messages=compacted,
            before_tokens=before,
            after_tokens=after,
            compacted=True,
            dropped_messages=len(dropped),
            summary=summary_text,
        )

    @staticmethod
    def _valid_tail(history: list[Message], n: int) -> list[Message]:
        if n <= 0:
            return []
        tail = history[-n:]
        # Never start a kept window with orphan tool results: their assistant
        # tool_calls message was dropped. Also never start mid tool-call batch.
        while tail and (tail[0].role == "tool" or
                        (tail[0].role == "assistant" and not tail[0].tool_calls)):
            tail = tail[1:]
        if tail and tail[0].role == "assistant" and tail[0].tool_calls:
            # ensure all tool_call ids are answered in the kept window
            ids = {c.id for c in tail[0].tool_calls}
            answered = {m.tool_call_id for m in tail if m.role == "tool"}
            if not ids.issubset(answered):
                tail = tail[1:]
        return tail

    def _summarize(self, dropped: list[Message], case_file: CaseFile, turn: int) -> str:
        tool_lines: list[str] = []
        for m in dropped:
            if m.role == "assistant" and m.tool_calls:
                tool_lines.extend(f"- 调用 {c.name}({json.dumps(c.arguments, ensure_ascii=False)[:160]})"
                                  for c in m.tool_calls)
            elif m.role == "tool":
                snippet = (m.content or "").replace("\n", " ")[:160]
                tool_lines.append(f"- 观察 {m.name or 'tool'}: {snippet}")
        return (
            f"[上下文压缩摘要 | 第 {turn} 轮触发]\n"
            "较早的对话已被压缩。以下为结构化事实与动作轨迹，后续判断以此为准；"
            "如需细节可重新调用工具或引用 tool_results 指针。\n"
            + case_file.render()
            + "\n已压缩的动作:\n"
            + ("\n".join(tool_lines[-20:]) if tool_lines else "- 无")
        )


def compact_tool_envelope(data: Any, max_chars: int) -> tuple[Any, bool]:
    """Shrink oversized tool payloads before they reach the model."""
    raw = json.dumps(data, ensure_ascii=False, default=str)
    if len(raw) <= max_chars:
        return data, False
    if isinstance(data, dict):
        preview = raw[:max_chars]
        return {
            "truncated": True,
            "note": "结果过大，已截断。请缩小查询范围或使用返回的 pointer 读取完整内容。",
            "preview": preview,
            "original_chars": len(raw),
        }, True
    return {"truncated": True, "preview": raw[:max_chars], "original_chars": len(raw)}, True
