from __future__ import annotations

import json
from pathlib import Path

from tracepilot.contracts.events import AgentEvent


class JsonlRecorder:
    def __init__(self, path: Path, truncate: bool = True):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if truncate:
            self.path.write_text("", encoding="utf-8")

    def __call__(self, ev: AgentEvent) -> None:
        with self.path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(ev.to_dict(), ensure_ascii=False, default=str) + "\n")


def read_events(path: Path) -> list[dict]:
    if not Path(path).is_file():
        return []
    return [
        json.loads(line)
        for line in Path(path).read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
