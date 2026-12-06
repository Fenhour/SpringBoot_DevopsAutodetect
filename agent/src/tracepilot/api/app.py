from __future__ import annotations

import asyncio
import json
import threading
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from tracepilot.autodetect import finding_case, scan as run_scan
from tracepilot.config import Settings
from tracepilot.data.db import Database
from tracepilot.data.seed import seed
from tracepilot.eval.dataset import case_by_id, case_by_incident, load_cases
from tracepilot.integrations.spring import ClickHouseClient, ensure_catalog, sync as sync_spring
from tracepilot.runtime.session import AgentSession

STATIC_DIR = Path(__file__).parent / "static"
TERMINAL = {"success", "incomplete", "budget_aborted", "no_progress", "failed", "cancelled"}


class SessionManager:
    def __init__(self, settings: Settings):
        self.settings = settings
        self.sessions: dict[str, AgentSession] = {}
        self.lock = threading.Lock()

    def create(self, *, case: dict | None, provider: str, auto_approve: bool,
               task: str | None) -> AgentSession:
        session = AgentSession(
            settings=self.settings, provider=provider, case=case,
            auto_approve=auto_approve,
        )
        with self.lock:
            self.sessions[session.session_id] = session
            if len(self.sessions) > 80:
                oldest = sorted(self.sessions.values(), key=lambda s: s.session_id)[0]
                if oldest.status in TERMINAL:
                    self.sessions.pop(oldest.session_id, None)
        thread = threading.Thread(
            target=session.run, kwargs={"task": task}, daemon=True,
            name=f"tracepilot-{session.session_id}",
        )
        thread.start()
        return session

    def get(self, session_id: str) -> AgentSession:
        with self.lock:
            session = self.sessions.get(session_id)
        if not session:
            raise HTTPException(404, "session not found")
        return session


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = Settings.from_env()
    settings.ensure_dirs()
    db = Database(settings.db_path)
    if settings.spring.backend == "spring":
        ensure_catalog(db, settings)
        try:
            db.set_meta("last_clickhouse_ok", "1" if ClickHouseClient(settings.spring).ping() else "0")
        except Exception:
            db.set_meta("last_clickhouse_ok", "0")
    elif not settings.db_path.is_file() or not db.is_seeded():
        seed(settings.db_path, settings.evals_dir)
    app.state.settings = settings
    app.state.db = db
    app.state.cases = load_cases(settings.evals_dir / "cases.jsonl")
    app.state.sessions = SessionManager(settings)
    scan_task = None
    if settings.spring.backend == "spring" and settings.spring.auto_scan_seconds > 0:
        scan_task = asyncio.create_task(_auto_scan_loop(settings))
    yield
    if scan_task:
        scan_task.cancel()


async def _auto_scan_loop(settings: Settings) -> None:
    while True:
        await asyncio.sleep(max(30, settings.spring.auto_scan_seconds))
        try:
            await asyncio.to_thread(run_scan, settings, auto_diagnose=False, sync_first=True)
        except Exception:
            pass


app = FastAPI(title="TracePilot", version="1.0.0", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


class CreateSession(BaseModel):
    case_id: str | None = None
    incident_id: str | None = None
    finding_id: str | None = None
    task: str | None = None
    provider: str = Field(default="live", pattern="^(live|replay|naive)$")
    auto_approve: bool = False


@app.get("/")
def index():
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/api/health")
def health():
    return {"ok": True, "ts": time.time()}


@app.get("/api/cases")
def cases(request: Request):
    settings = request.app.state.settings
    if settings.spring.backend == "spring":
        return [
            {
                "id": f["id"], "incident_id": f["id"], "title": f["title"],
                "task": finding_case(f)["task"], "difficulty": f["severity"],
                "kind": "detected", "window_start": None,
                "window_end": finding_case(f)["window_end"],
                "status": f["status"], "service": f["service"],
            }
            for f in request.app.state.db.list_findings(50)
        ]
    return [
        {
            "id": c["id"], "incident_id": c["incident_id"], "title": c["title"],
            "task": c["task"], "difficulty": c["difficulty"], "kind": c["kind"],
            "window_start": c["window_start"], "window_end": c["window_end"],
        }
        for c in request.app.state.cases
    ]


@app.get("/api/services")
def services(request: Request):
    return request.app.state.db.list_services()


@app.get("/api/spring/health")
def spring_health(request: Request):
    settings = request.app.state.settings
    client = ClickHouseClient(settings.spring)
    stats = request.app.state.db.stats()
    return {
        "backend": settings.spring.backend,
        "clickhouse": client.ping(),
        "url": settings.spring.clickhouse_url,
        "database": settings.spring.clickhouse_database,
        "services": len(settings.spring.services()),
        "log_rows": stats.get("access_log", 0),
        "findings": stats.get("findings", 0),
    }


@app.get("/api/findings")
def findings(request: Request, limit: int = 50):
    return request.app.state.db.list_findings(limit)


@app.post("/api/sync")
def sync_data(request: Request):
    settings = request.app.state.settings
    try:
        return sync_spring(settings, request.app.state.db)
    except Exception as exc:
        raise HTTPException(502, f"{type(exc).__name__}: {exc}")


@app.post("/api/autodetect/scan")
def autodetect_scan(request: Request, diagnose: bool = False):
    settings = request.app.state.settings
    try:
        return run_scan(settings, auto_diagnose=diagnose, sync_first=True)
    except Exception as exc:
        raise HTTPException(502, f"{type(exc).__name__}: {exc}")


@app.post("/api/sessions")
def create_session(body: CreateSession, request: Request):
    settings = request.app.state.settings
    if body.finding_id or (settings.spring.backend == "spring" and (body.case_id or body.incident_id)):
        key = body.finding_id or body.case_id or body.incident_id
        finding = request.app.state.db.get_finding(key)
        if not finding:
            raise HTTPException(404, "finding not found")
        case = finding_case(finding)
    else:
        cases_ = request.app.state.cases
        case = None
        try:
            if body.case_id:
                case = case_by_id(cases_, body.case_id)
            elif body.incident_id:
                case = case_by_incident(cases_, body.incident_id)
        except KeyError:
            raise HTTPException(404, "case not found")
    if body.provider != "live" and not case:
        raise HTTPException(400, "replay/naive 模式需要 case_id、incident_id 或 finding_id")
    try:
        session = request.app.state.sessions.create(
            case=case, provider=body.provider, auto_approve=body.auto_approve,
            task=body.task or (case or {}).get("task"),
        )
    except Exception as exc:
        raise HTTPException(400, f"{type(exc).__name__}: {exc}")
    return {"session_id": session.session_id, "status": session.status,
            "provider": body.provider, "case_id": (case or {}).get("id")}


@app.get("/api/sessions/{session_id}")
def get_session(session_id: str, request: Request):
    return request.app.state.sessions.get(session_id).snapshot()


@app.get("/api/sessions/{session_id}/events")
async def session_events(session_id: str, request: Request, after: int = 0):
    session = request.app.state.sessions.get(session_id)

    async def gen():
        last = after
        idle = 0
        while True:
            if await request.is_disconnected():
                break
            events = session.events(last)
            for ev in events:
                last = ev["seq"]
                yield f"id: {last}\ndata: {json.dumps(ev, ensure_ascii=False, default=str)}\n\n"
            if session.status in TERMINAL and not session.events(last):
                break
            idle += 1
            if idle % 40 == 0:
                yield ": keep-alive\n\n"
            await asyncio.sleep(0.25)

    return StreamingResponse(
        gen(), media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no",
                 "Connection": "keep-alive"},
    )


@app.get("/api/sessions/{session_id}/trace")
def session_trace(session_id: str, request: Request, format: str = "tree"):
    session = request.app.state.sessions.get(session_id)
    if format == "otel":
        return JSONResponse(session.projector.to_otel())
    return session.projector.tree()


@app.get("/api/sessions/{session_id}/metrics")
def session_metrics(session_id: str, request: Request):
    session = request.app.state.sessions.get(session_id)
    return {"metrics": session.metrics.snapshot(), "trace": session.projector.summary()}


@app.post("/api/sessions/{session_id}/cancel")
def cancel_session(session_id: str, request: Request):
    session = request.app.state.sessions.get(session_id)
    session.cancel()
    return {"session_id": session_id, "status": session.status}


@app.get("/api/eval/latest")
def latest_eval(request: Request):
    path = request.app.state.settings.reports_dir / "latest.json"
    if not path.is_file():
        raise HTTPException(404, "no eval report yet; run `tracepilot eval`")
    return json.loads(path.read_text(encoding="utf-8"))


@app.get("/api/eval/report")
def eval_markdown(request: Request):
    path = request.app.state.settings.reports_dir / "latest.md"
    if not path.is_file():
        raise HTTPException(404, "no eval report yet")
    return JSONResponse({"markdown": path.read_text(encoding="utf-8")})
