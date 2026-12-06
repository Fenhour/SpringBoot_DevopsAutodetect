from __future__ import annotations

import json
import threading
import uuid
from pathlib import Path
from typing import Any

from tracepilot.config import Settings
from tracepilot.contracts.events import EventBus
from tracepilot.core.checkpoint import CheckpointStore
from tracepilot.core.context import ContextManager
from tracepilot.core.hooks import build_default_hooks
from tracepilot.core.loop import AgentLoop, RunResult
from tracepilot.data.db import Database, to_epoch
from tracepilot.data.seed import seed
from tracepilot.llm.base import LLMClient
from tracepilot.llm.openai_compat import OpenAICompatClient
from tracepilot.llm.scripted import NaiveReplayLLM, OracleReplayLLM
from tracepilot.memory.store import MemoryStore
from tracepilot.rag.embeddings import OpenAIEmbedder
from tracepilot.runtime.events import JsonlRecorder
from tracepilot.runtime.trace import SessionMetrics, TraceProjector
from tracepilot.security.pep import (
    AutoApproveApprover,
    CliApprover,
    DenyApprover,
    PolicyPEP,
)
from tracepilot.security.policy import PolicyEngine
from tracepilot.tools.registry import build_registry


class AgentSession:
    def __init__(
        self,
        *,
        settings: Settings | None = None,
        provider: str = "live",
        case: dict[str, Any] | None = None,
        db_path: str | Path | None = None,
        auto_approve: bool = False,
        interactive_approval: bool = False,
        session_id: str | None = None,
    ):
        self.settings = settings or Settings.from_env()
        self.settings.ensure_dirs()
        self.provider = provider
        self.case = case
        self.session_id = session_id or uuid.uuid4().hex
        self.run_dir = self.settings.runs_dir / self.session_id
        self.run_dir.mkdir(parents=True, exist_ok=True)
        self.db_path = Path(db_path or self.settings.db_path)
        self.db = Database(self.db_path)
        if not self.db.is_seeded():
            if self.settings.spring.backend == "spring":
                from tracepilot.integrations.spring import ensure_catalog

                ensure_catalog(self.db, self.settings)
            else:
                seed(self.db_path, self.settings.evals_dir)

        embedder = None
        if self.settings.embedding_model and self.settings.embedding_api_key:
            embedder = OpenAIEmbedder(
                self.settings.embedding_model,
                self.settings.embedding_base_url or self.settings.llm.base_url,
                self.settings.embedding_api_key,
            )
        self.memory = MemoryStore(self.db, embedder=embedder)

        self.events_path = self.run_dir / "events.jsonl"
        self.resume_seq = self._last_recorded_seq()
        self.bus = EventBus(self.session_id, start_seq=self.resume_seq)
        self.projector = TraceProjector(self.session_id)
        self.metrics = SessionMetrics()
        self.recorder = JsonlRecorder(self.events_path, truncate=self.resume_seq == 0)
        self.bus.subscribe(self.recorder)
        self.bus.subscribe(self.projector)
        self.bus.subscribe(self.metrics)

        self.checkpoints = CheckpointStore(self.run_dir)
        self.hooks = build_default_hooks()
        self.pdp = PolicyEngine.from_yaml(self.settings.policy_path)
        if auto_approve:
            approver = AutoApproveApprover()
        elif interactive_approval:
            approver = CliApprover()
        else:
            approver = DenyApprover()
        self.pep = PolicyPEP(self.pdp, approver=approver)

        self.tools = build_registry()
        self.llm: LLMClient = self._build_llm(provider)
        self.anchor_epoch = self._anchor_epoch()
        self.system_prompt = self.settings.prompt("system.md")
        self.result: RunResult | None = None
        self.status = "created"
        self.error: str | None = None
        self.cancel_event = threading.Event()
        self._lock = threading.Lock()

        self.loop = AgentLoop(
            llm=self.llm,
            tools=self.tools,
            hooks=self.hooks,
            pep=self.pep,
            bus=self.bus,
            context=ContextManager(self.settings.budget.max_context_tokens),
            checkpoints=self.checkpoints,
            projector=self.projector,
            metrics=self.metrics,
            memory=self.memory,
            db=self.db,
            run_dir=self.run_dir,
            settings=self.settings,
            system_prompt=self.system_prompt,
            anchor_epoch=self.anchor_epoch,
            auto_approve=auto_approve,
            intent=(self.case or {}).get("title", "") if self.case else "",
            cancel_event=self.cancel_event,
        )

    def _last_recorded_seq(self) -> int:
        if not self.events_path.is_file():
            return 0
        for line in reversed(self.events_path.read_text(encoding="utf-8").splitlines()):
            if line.strip():
                try:
                    return int(json.loads(line).get("seq", 0))
                except (ValueError, json.JSONDecodeError):
                    return 0
        return 0

    def _build_llm(self, provider: str) -> LLMClient:
        if provider == "live":
            return OpenAICompatClient(self.settings.llm)
        if not self.case:
            raise ValueError(f"provider={provider} requires a replay case")
        if provider == "naive":
            return NaiveReplayLLM(self.case)
        return OracleReplayLLM(self.case)

    def _anchor_epoch(self) -> int:
        if self.case and self.case.get("window_end"):
            return to_epoch(self.case["window_end"]) + 300
        return 0

    def run(self, task: str | None = None, *, resume: bool = False) -> RunResult:
        with self._lock:
            self.status = "running"
        text = task or (self.case or {}).get("task") or "请诊断当前故障"
        resume_state = None
        if resume:
            resume_state = self.checkpoints.latest()
            if not resume_state:
                raise RuntimeError("no checkpoint to resume")
            self.bus.set_seq(int(resume_state.get("seq", 0)))
        try:
            result = self.loop.run(text, resume=resume_state)
            self.result = result
            self.status = result.status
            return result
        except Exception as exc:
            self.status = "failed"
            self.error = f"{type(exc).__name__}: {exc}"
            raise

    def cancel(self) -> None:
        self.cancel_event.set()
        self.status = "cancelling"

    def events(self, after_seq: int = 0) -> list[dict[str, Any]]:
        return [e.to_dict() for e in self.bus.history(after_seq)]

    def snapshot(self) -> dict[str, Any]:
        return {
            "session_id": self.session_id,
            "status": self.status,
            "error": self.error,
            "provider": self.provider,
            "anchor_epoch": self.anchor_epoch,
            "case_id": (self.case or {}).get("id"),
            "incident_id": (self.case or {}).get("incident_id"),
            "task": (self.case or {}).get("task"),
            "result": self.result.to_dict() if self.result else None,
            "metrics": self.metrics.snapshot(),
            "trace": self.projector.tree(),
        }
