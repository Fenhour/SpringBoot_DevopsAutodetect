from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


def load_cases(path: str | Path) -> list[dict[str, Any]]:
    p = Path(path)
    if not p.is_file():
        raise FileNotFoundError(f"eval cases not found: {p}. Run `tracepilot seed` first.")
    cases = [json.loads(line) for line in p.read_text(encoding="utf-8").splitlines() if line.strip()]
    return sorted(cases, key=lambda c: c["id"])


def case_by_id(cases: list[dict[str, Any]], case_id: str) -> dict[str, Any]:
    for c in cases:
        if c["id"] == case_id:
            return c
    raise KeyError(case_id)


def case_by_incident(cases: list[dict[str, Any]], incident_id: str) -> dict[str, Any]:
    for c in cases:
        if c["incident_id"] == incident_id:
            return c
    raise KeyError(incident_id)


@dataclass
class Score:
    name: str
    passed: bool
    value: float
    detail: str
    hard_fail: bool = False


@dataclass
class CaseOutcome:
    case_id: str
    passed: bool
    value: float
    scores: list[Score] = field(default_factory=list)
    detail: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "case_id": self.case_id,
            "passed": self.passed,
            "value": round(self.value, 4),
            "scores": [
                {"name": s.name, "passed": s.passed, "value": round(s.value, 4),
                 "detail": s.detail, "hard_fail": s.hard_fail}
                for s in self.scores
            ],
            "detail": self.detail,
        }
