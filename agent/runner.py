"""
Run orchestration shared by the API (SSE) and the evals.

A run is one execution of the graph in a background thread. Progress is
published as an ordered event list; the graph pauses at the HITL interrupt and
continues after `resume_run()` supplies the user's decision.
"""
from __future__ import annotations

import csv
import io
import threading
import time
import uuid
from typing import Any, Callable

from langgraph.types import Command

from agent import config as cfg
from agent import events, tools
from agent.graph import compile_graph
from agent.llm import LLMError, totals
from agent.nodes import STRONG_CONFIRM_OVER
from agent import analysis

_graph = None
_graph_lock = threading.Lock()
RUNS: dict[str, "Run"] = {}


def get_graph():
    global _graph
    with _graph_lock:
        if _graph is None:
            _graph = compile_graph()
        return _graph


class Run:
    def __init__(self, params: dict):
        self.id = uuid.uuid4().hex
        self.params = params
        self.events: list[dict] = []
        self.phase = "running"          # running | awaiting_approval | done | error
        self.preview: dict | None = None
        self.final: dict | None = None
        self.started = time.time()
        self.cond = threading.Condition()

    def emit(self, ev: dict) -> None:
        with self.cond:
            ev = {**ev, "seq": len(self.events)}
            self.events.append(ev)
            self.cond.notify_all()

    def set_phase(self, phase: str) -> None:
        with self.cond:
            self.phase = phase
            self.cond.notify_all()

    def wait_for(self, phases: tuple[str, ...], timeout: float = 600) -> str:
        with self.cond:
            self.cond.wait_for(lambda: self.phase in phases, timeout)
            return self.phase

    @property
    def config(self) -> dict:
        return {"configurable": {"thread_id": self.id}}


def get_run(run_id: str) -> Run:
    run = RUNS.get(run_id)
    if not run:
        raise KeyError(run_id)
    return run


def _friendly(e: Exception) -> tuple[str, str]:
    if isinstance(e, LLMError):
        return str(e), "llm"
    if isinstance(e, tools.McpError):
        return str(e), "mcp"
    return f"אירעה שגיאה בלתי צפויה: {e.__class__.__name__}: {e}", "internal"


def _drive(run: Run, graph_input: Any) -> None:
    graph = get_graph()
    events.register(run.id, run.emit)
    try:
        for _ in graph.stream(graph_input, config=run.config, stream_mode="updates"):
            pass
        snap = graph.get_state(run.config)
        values = snap.values
        steps = values.get("usage_steps", [])
        if snap.next:
            payload = next(i.value for t in snap.tasks for i in t.interrupts)
            run.preview = payload
            run.set_phase("awaiting_approval")
            run.emit({"type": "awaiting_approval", "preview": payload,
                      "usage": {"steps": steps, "totals": totals(steps)}})
        else:
            result = dict(values.get("result") or {})
            ok_ids = result.pop("ok_ids", [])
            run.final = {"status": values.get("status", "done"), "summary": values.get("summary", ""),
                         "result": result, "ok_count": len(ok_ids),
                         "usage": {"steps": steps, "totals": totals(steps)},
                         "elapsed_s": round(time.time() - run.started, 1),
                         "query": values.get("query"), "warnings": values.get("warnings", [])}
            if values.get("status") in ("done", "partial"):
                cfg.append_history({
                    "ts": time.strftime("%Y-%m-%d %H:%M:%S"), "run_id": run.id, "query": values.get("query"),
                    "action": result.get("action"), "status": values.get("status"),
                    "succeeded": result.get("succeeded"), "failed": result.get("failed_count"),
                    "cost_actual": totals(steps)["cost_actual"],
                })
            run.set_phase("done")
            run.emit({"type": "done", **run.final})
    except Exception as e:
        message, kind = _friendly(e)
        run.final = {"status": "error", "summary": message, "kind": kind,
                     "usage": {"steps": [], "totals": totals([])}}
        run.set_phase("error")
        run.emit({"type": "run_error", "message": message, "kind": kind, "detail": repr(e)})
    finally:
        events.unregister(run.id)


def start_run(params: dict) -> Run:
    """params: {criteria: dict, user_text: str, model: str | None}"""
    run = Run(params)
    RUNS[run.id] = run
    model = params.get("model") or cfg.load_settings()["model"]
    initial = {"user_text": params.get("user_text", ""), "criteria": params.get("criteria", {}),
               "model": model, "status": "running", "usage_steps": [], "warnings": []}
    run.emit({"type": "run_started", "run_id": run.id, "model": model})
    threading.Thread(target=_drive, args=(run, initial), name=f"run-{run.id[:6]}", daemon=True).start()
    return run


def resume_run(run_id: str, decision: dict) -> Run:
    run = get_run(run_id)
    if run.phase != "awaiting_approval" or not run.preview:
        raise ValueError("הריצה אינה ממתינה לאישור.")
    valid = {e["id"] for e in run.preview["emails"]}
    # ids can be added by load_more(); re-read from the graph state
    valid |= {e["id"] for e in get_graph().get_state(run.config).values.get("emails", [])}
    selected = [i for i in dict.fromkeys(decision.get("selected_ids", [])) if i in valid]
    if decision.get("approved"):
        if not selected:
            raise ValueError("לא נבחרו מיילים.")
        need_strong = len(selected) > STRONG_CONFIRM_OVER or run.preview.get("force_strong_confirm")
        if need_strong and decision.get("confirm_count") != len(selected):
            raise ValueError(f"נדרש אישור מוגבר: יש להקליד את מספר המיילים ({len(selected)}).")
    run.set_phase("running")
    clean = {"approved": bool(decision.get("approved")), "selected_ids": selected,
             "protect_senders": decision.get("protect_senders", [])}
    threading.Thread(target=_drive, args=(run, Command(resume=clean)), daemon=True).start()
    return run


def load_more(run_id: str) -> dict:
    """Fetch the next page of matches while the run waits for approval."""
    run = get_run(run_id)
    if run.phase != "awaiting_approval":
        raise ValueError("הריצה אינה ממתינה לאישור.")
    graph = get_graph()
    values = graph.get_state(run.config).values
    token = values.get("next_page_token")
    if not token:
        return {"emails": [], "has_more": False}
    res = tools.gmail_list_messages(values["query"], 500, token)
    new = analysis.enrich(res.get("emails", []))
    known = {e["id"] for e in values["emails"]}
    new = [e for e in new if e["id"] not in known]
    graph.update_state(run.config, {"emails": values["emails"] + new,
                                    "groups": analysis.group_by_sender(values["emails"] + new),
                                    "next_page_token": res.get("next_page_token")})
    slim = [{k: e.get(k) for k in ("id", "sender", "sender_name", "subject", "date", "size_bytes", "category",
                                     "labels", "why", "risk", "risk_reason")} for e in new]
    return {"emails": slim, "has_more": bool(res.get("next_page_token"))}


def undo_run(run_id: str) -> dict:
    run = get_run(run_id)
    values = get_graph().get_state(run.config).values
    result = values.get("result")
    if not result or not result.get("ok_ids"):
        raise ValueError("אין מה לבטל בריצה הזו.")
    res = tools.gmail_apply(result["action"], result["ok_ids"], result.get("label_name"), undo=True)
    return {"restored": len(res["ok"]), "failed": len(res["failed"])}


def report_csv(run_id: str) -> str:
    run = get_run(run_id)
    values = get_graph().get_state(run.config).values
    result = values.get("result") or {}
    ok = set(result.get("ok_ids", []))
    failed = {f["id"]: f["error"] for f in result.get("failed", [])}
    selected = set((values.get("decision") or {}).get("selected_ids", []))
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["id", "sender", "subject", "date", "size_bytes", "risk", "action", "status", "error"])
    for e in values.get("emails", []):
        if e["id"] in ok:
            status = "done"
        elif e["id"] in failed:
            status = "failed"
        elif e["id"] in selected:
            status = "skipped"
        else:
            status = "not selected"
        w.writerow([e["id"], e["sender"], e["subject"], e["date"], e["size_bytes"], e["risk"],
                    result.get("action", ""), status, failed.get(e["id"], "")])
    return "﻿" + buf.getvalue()  # BOM so Excel opens Hebrew correctly


# ───────────────────────── synchronous helper (evals) ─────────────────────────

def run_sync(params: dict, decide: Callable[[dict], dict] | None = None, timeout: float = 600) -> dict:
    """Run to completion. `decide(preview) -> decision` answers the HITL step (default: decline)."""
    t0 = time.time()
    run = start_run(params)
    phase = run.wait_for(("awaiting_approval", "done", "error"), timeout)
    preview = None
    if phase == "awaiting_approval":
        preview = run.preview
        decision = (decide or (lambda p: {"approved": False}))(preview)
        if decision.get("approved") and "confirm_count" not in decision:
            decision = {**decision, "confirm_count": len(decision.get("selected_ids", []))}
        resume_run(run.id, decision)
        phase = run.wait_for(("done", "error"), timeout)
    return {"run_id": run.id, "phase": phase, "preview": preview, "final": run.final,
            "elapsed_s": round(time.time() - t0, 2)}
