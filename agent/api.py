"""
FastAPI backend for the web UI.

Serves the built React app (agent/static) and a JSON/SSE API under /api.
Bound to localhost only; requests whose Host/Origin is not localhost are rejected
(protects the local mailbox from other websites and DNS-rebinding).
"""
from __future__ import annotations

import asyncio
import csv
import io
import json
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from fastapi import FastAPI, File, HTTPException, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, PlainTextResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, ValidationError

from agent import config as cfg
from agent import runner, tools
from agent.criteria import Criteria, build_query, tags as criteria_tags, validate
from agent.llm import get_models

LOCAL_HOSTS = {"127.0.0.1", "localhost", "::1", "testserver"}
STATIC_DIR = Path(__file__).resolve().parent / "static"

app = FastAPI(title="Gmail Cleanup Agent", version="1.0.0")
app.add_middleware(CORSMiddleware, allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
                   allow_methods=["*"], allow_headers=["*"])


def _hostname(hostport: str) -> str:
    h = hostport.strip().lower()
    if h.startswith("["):
        return h.split("]")[0].strip("[")
    return h.rsplit(":", 1)[0] if ":" in h else h


@app.middleware("http")
async def local_only(request: Request, call_next):
    host = _hostname(request.headers.get("host", ""))
    origin = request.headers.get("origin")
    bad_origin = bool(origin) and (urlparse(origin).hostname or "") not in LOCAL_HOSTS
    if host not in LOCAL_HOSTS or bad_origin:
        return JSONResponse({"detail": "Forbidden: local access only"}, status_code=403)
    return await call_next(request)


def _bad(msg: str, code: int = 400):
    raise HTTPException(status_code=code, detail=msg)


# ───────────────────────── health / settings ─────────────────────────

@app.get("/api/health")
def health():
    return {"ok": True, "mock": cfg.is_mock(), "data_dir": str(cfg.data_dir())}


class SettingsIn(BaseModel):
    openrouter_api_key: str | None = None
    langsmith_api_key: str | None = None
    langsmith_project: str | None = None
    model: str | None = None
    equivalent_model: str | None = None
    min_age_days: int | None = Field(default=None, ge=1, le=3650)


@app.get("/api/settings")
def get_settings():
    s = cfg.masked_settings()
    proj = s.get("langsmith_project") or "gmail-cleanup-agent"
    s["langsmith_url"] = f"https://smith.langchain.com/projects/{proj}" if s.get("langsmith_api_key_set") else None
    return s


@app.put("/api/settings")
def put_settings(body: SettingsIn):
    updates = {k: v for k, v in body.model_dump().items() if v not in (None, "")}  # blank key = keep existing
    cfg.save_settings(updates)
    return cfg.masked_settings()


@app.get("/api/models")
def models(refresh: bool = False):
    return {"models": get_models(force=refresh)}


# ───────────────────────── MCP / Gmail connection ─────────────────────────

@app.get("/api/mcp")
def mcp_info():
    return tools.mcp_overview()


@app.post("/api/credentials")
async def upload_credentials(file: UploadFile = File(...)):
    raw = await file.read()
    try:
        data = json.loads(raw.decode("utf-8-sig"))
    except Exception:
        _bad("הקובץ אינו JSON תקין.")
    if not isinstance(data, dict) or not ({"installed", "web"} & data.keys()):
        _bad("זה לא נראה כמו credentials.json של Google (חסר המפתח 'installed'). הורידי אותו מ-Google Cloud Console כ-OAuth Desktop App.")
    cfg.credentials_path().write_bytes(raw)
    return {"ok": True}


@app.post("/api/mcp/connect")
def mcp_connect():
    try:
        return tools.gmail_connect()
    except tools.McpError as e:
        _bad(str(e), 502)


@app.post("/api/mcp/disconnect")
def mcp_disconnect():
    try:
        return tools.gmail_disconnect()
    except tools.McpError as e:
        _bad(str(e), 502)


# ───────────────────────── criteria ─────────────────────────

class QueryIn(BaseModel):
    criteria: dict = Field(default_factory=dict)


@app.post("/api/query")
def query_preview(body: QueryIn):
    """Live Gmail query for the form (no LLM, no Gmail call)."""
    settings = cfg.load_settings()
    try:
        crit = Criteria(**{"min_age_days": settings["min_age_days"], **body.criteria})
    except ValidationError as e:
        return {"query": "", "tags": [], "errors": [x["msg"] for x in e.errors()], "warnings": []}
    protected = cfg.load_protected()
    errors, warnings = validate(crit, protected)
    return {"query": build_query(crit, protected), "tags": criteria_tags(crit),
            "errors": errors, "warnings": warnings}


# ───────────────────────── runs ─────────────────────────

class RunIn(BaseModel):
    criteria: dict = Field(default_factory=dict)
    user_text: str = Field(default="", max_length=1000)
    model: str | None = None


@app.post("/api/runs")
def create_run(body: RunIn):
    run = runner.start_run(body.model_dump())
    return {"run_id": run.id}


@app.get("/api/runs/{run_id}/events")
async def run_events(run_id: str, request: Request):
    try:
        run = runner.get_run(run_id)
    except KeyError:
        _bad("ריצה לא נמצאה", 404)
    start = int(request.headers.get("last-event-id", "-1")) + 1

    async def gen():
        i = start
        idle = 0
        while True:
            while i < len(run.events):
                ev = run.events[i]
                i += 1
                idle = 0
                yield f"id: {ev['seq']}\nevent: {ev['type']}\ndata: {json.dumps(ev, ensure_ascii=False)}\n\n"
                if ev["type"] in ("done", "run_error"):
                    return
            if await request.is_disconnected():
                return
            idle += 1
            if idle % 100 == 0:
                yield ": keep-alive\n\n"
            await asyncio.sleep(0.15)

    return StreamingResponse(gen(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


class DecisionIn(BaseModel):
    approved: bool
    selected_ids: list[str] = Field(default_factory=list)
    protect_senders: list[str] = Field(default_factory=list)
    confirm_count: int | None = None


@app.post("/api/runs/{run_id}/resume")
def resume(run_id: str, body: DecisionIn):
    try:
        runner.resume_run(run_id, body.model_dump())
    except KeyError:
        _bad("ריצה לא נמצאה", 404)
    except ValueError as e:
        _bad(str(e), 400)
    return {"ok": True}


@app.post("/api/runs/{run_id}/more")
def more(run_id: str):
    try:
        return runner.load_more(run_id)
    except KeyError:
        _bad("ריצה לא נמצאה", 404)
    except ValueError as e:
        _bad(str(e), 400)
    except tools.McpError as e:
        _bad(str(e), 502)


@app.post("/api/runs/{run_id}/undo")
def undo(run_id: str):
    try:
        return runner.undo_run(run_id)
    except KeyError:
        _bad("ריצה לא נמצאה", 404)
    except ValueError as e:
        _bad(str(e), 400)
    except tools.McpError as e:
        _bad(str(e), 502)


@app.get("/api/runs/{run_id}/report.csv")
def report(run_id: str):
    try:
        text = runner.report_csv(run_id)
    except KeyError:
        _bad("ריצה לא נמצאה", 404)
    return Response(text, media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="cleanup-report-{run_id[:8]}.csv"'})


@app.get("/api/history")
def history():
    return {"history": list(reversed(cfg.load_history()))}


# ───────────────────────── protected senders & profiles (files) ─────────────────────────

@app.get("/api/protected")
def get_protected():
    return {"senders": cfg.load_protected()}


class ProtectedIn(BaseModel):
    senders: list[str]


@app.put("/api/protected")
def put_protected(body: ProtectedIn):
    return {"senders": cfg.save_protected(body.senders)}


def _parse_sender_file(name: str, raw: bytes) -> list[str]:
    text = raw.decode("utf-8-sig", errors="replace")
    if name.lower().endswith(".json"):
        data = json.loads(text)
        if isinstance(data, dict):
            data = data.get("senders", [])
        return [str(x) for x in data]
    out: list[str] = []
    for row in csv.reader(io.StringIO(text)):
        if row and row[0].strip() and row[0].strip().lower() not in ("sender", "email", "שולח"):
            out.append(row[0].strip())
    return out


@app.post("/api/protected/import")
async def import_protected(file: UploadFile = File(...)):
    try:
        senders = _parse_sender_file(file.filename or "", await file.read())
    except Exception:
        _bad("לא הצלחתי לקרוא את הקובץ. נדרש JSON (רשימה) או CSV/טקסט עם שולח בכל שורה.")
    return {"senders": cfg.add_protected(senders), "imported": len(senders)}


@app.get("/api/protected/export")
def export_protected():
    return Response(json.dumps({"senders": cfg.load_protected()}, ensure_ascii=False, indent=2),
                    media_type="application/json",
                    headers={"Content-Disposition": 'attachment; filename="protected-senders.json"'})


@app.get("/api/profiles")
def get_profiles():
    return {"profiles": cfg.load_profiles()}


class ProfileIn(BaseModel):
    name: str
    criteria: dict


@app.put("/api/profiles")
def put_profile(body: ProfileIn):
    try:
        Criteria(**body.criteria)
        return {"profiles": cfg.save_profile(body.name, body.criteria)}
    except (ValidationError, ValueError) as e:
        _bad(str(e))


@app.delete("/api/profiles/{name}")
def del_profile(name: str):
    return {"profiles": cfg.delete_profile(name)}


@app.post("/api/profiles/import")
async def import_profiles(file: UploadFile = File(...)):
    try:
        data = json.loads((await file.read()).decode("utf-8-sig"))
        if "criteria" in data and isinstance(data["criteria"], dict):       # single exported profile
            data = {data.get("name") or Path(file.filename or "profile").stem: data["criteria"]}
        for name, crit in data.items():
            Criteria(**crit)
            cfg.save_profile(name, crit)
    except Exception:
        _bad("קובץ הפרופילים אינו תקין.")
    return {"profiles": cfg.load_profiles()}


@app.get("/api/profiles/export")
def export_profiles():
    return Response(json.dumps(cfg.load_profiles(), ensure_ascii=False, indent=2), media_type="application/json",
                    headers={"Content-Disposition": 'attachment; filename="cleanup-profiles.json"'})


# ───────────────────────── static React build ─────────────────────────

if STATIC_DIR.exists():
    app.mount("/", StaticFiles(directory=str(STATIC_DIR), html=True), name="static")
else:
    @app.get("/")
    def no_ui():
        return PlainTextResponse(
            "ה-UI עדיין לא נבנה. הריצי: cd frontend && npm install && npm run build   (או npm run dev לפיתוח).")
