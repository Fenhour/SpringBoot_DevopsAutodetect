from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

from tracepilot.contracts.messages import Message


class CheckpointError(RuntimeError):
    pass


class CheckpointStore:
    def __init__(self, run_dir: Path):
        self.dir = Path(run_dir) / "checkpoints"
        self.dir.mkdir(parents=True, exist_ok=True)

    def save(self, checkpoint_id: str, state: dict[str, Any]) -> Path:
        messages = state.get("messages", [])
        if messages:
            last = messages[-1]
            if last.get("role") == "assistant" and last.get("tool_calls"):
                raise CheckpointError("checkpoint must be at a turn boundary; last assistant "
                                      "message still has unanswered tool_calls")
        path = self.dir / f"{checkpoint_id}.json"
        tmp = path.with_suffix(".json.tmp")
        payload = {
            "checkpoint_id": checkpoint_id,
            "created_at": time.time(),
            **state,
        }
        tmp.write_text(json.dumps(payload, ensure_ascii=False, default=str), encoding="utf-8")
        tmp.replace(path)
        self._prune()
        return path

    def load(self, checkpoint_id: str) -> dict[str, Any]:
        path = self.dir / f"{checkpoint_id}.json"
        if not path.is_file():
            raise CheckpointError(f"checkpoint not found: {checkpoint_id}")
        return json.loads(path.read_text(encoding="utf-8"))

    def latest(self) -> dict[str, Any] | None:
        files = sorted(self.dir.glob("*.json"), key=lambda p: p.stat().st_mtime)
        if not files:
            return None
        return json.loads(files[-1].read_text(encoding="utf-8"))

    def list(self) -> list[str]:
        return sorted(p.stem for p in self.dir.glob("*.json"))

    def _prune(self, keep: int = 15) -> None:
        files = sorted(self.dir.glob("*.json"), key=lambda p: p.stat().st_mtime)
        for path in files[:-keep]:
            path.unlink(missing_ok=True)

    @staticmethod
    def rebuild_messages(state: dict[str, Any]) -> list[Message]:
        return [Message.model_validate(m) for m in state.get("messages", [])]
