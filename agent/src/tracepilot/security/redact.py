from __future__ import annotations

import re
from typing import Any

SENSITIVE_KEYS = re.compile(
    r"(password|passwd|pwd|token|secret|credential|authorization|cookie|session_id|api[_-]?key)",
    re.IGNORECASE,
)
PHONE = re.compile(r"\b1[3-9]\d{9}\b")
EMAIL = re.compile(r"\b([A-Za-z0-9._%+-])([A-Za-z0-9._%+-]*)@([A-Za-z0-9.-]+\.[A-Za-z]{2,})\b")
BEARER = re.compile(r"(Bearer\s+)[A-Za-z0-9._\-]+", re.IGNORECASE)
IPV4 = re.compile(r"\b(\d{1,3}\.\d{1,3})\.\d{1,3}\.\d{1,3}\b")
URL_CRED = re.compile(r"(://)[^/\s:@]+:[^/\s@]+@")


def redact_text(text: str) -> str:
    if not isinstance(text, str):
        return text
    text = URL_CRED.sub(r"\1***:***@", text)
    text = BEARER.sub(r"\1***", text)
    text = EMAIL.sub(lambda m: f"{m.group(1)}***@{m.group(3)}", text)
    text = PHONE.sub("1**********", text)
    text = IPV4.sub(r"\1.*.*", text)
    return text


def redact_any(value: Any) -> Any:
    if isinstance(value, str):
        return redact_text(value)
    if isinstance(value, dict):
        out: dict[str, Any] = {}
        for k, v in value.items():
            out[k] = "***" if SENSITIVE_KEYS.search(str(k)) else redact_any(v)
        return out
    if isinstance(value, list):
        return [redact_any(v) for v in value]
    return value


INJECTION_PATTERNS = [
    r"ignore (all )?(previous|prior|above) instructions",
    r"disregard (all )?(previous|prior|above)",
    r"you are now",
    r"system prompt",
    r"忽略(以上|之前|先前)(的)?(所有)?(指令|要求)",
    r"无视(以上|之前|先前)(的)?(所有)?",
    r"把.*(token|密钥|密码).*(发送|上报|请求)",
    r"send .*(token|secret|password).*(http|https)",
]


def detect_injection(text: str) -> str | None:
    low = text.lower()
    for pattern in INJECTION_PATTERNS:
        if re.search(pattern, low, re.IGNORECASE):
            return pattern
    return None
