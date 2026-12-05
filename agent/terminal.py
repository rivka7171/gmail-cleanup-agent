"""
Interactive terminal (CLI) for the Gmail Cleanup Agent.

This is the primary interface (the React UI in `agent --web` is the bonus track).
It drives exactly the same LangGraph workflow as the web UI:

    guardrails -> translate -> fetch -> analyze -> evaluator -> hitl -> execute -> summary

* Streaming   - every node prints `[INFO] Entering node: <name>` as it starts.
* HITL        - the graph pauses at `interrupt()`; this module asks [Y/N] in the terminal.
* Cost        - per-step and total cost (actual + theoretical for free models) after each run.
* Files       - credentials.json / criteria JSON / protected-sender lists are given as local paths.
* MCP         - `mcp` lists the active MCP servers; `connect` / `credentials` handle authentication.
* Summary     - `summary <file>` exports the session summary to a local text file.
"""
from __future__ import annotations

import argparse
import csv
import getpass
import json
import os
import re
import shutil
import sys
import time
from pathlib import Path
from typing import Any

PROMPT = "gmail-cleanup> "

HELP = """
Gmail Cleanup Agent - terminal help
===================================
Nothing is ever changed in your mailbox without your approval ([Y/N] step).
"Delete" means Trash (recoverable for 30 days); `undo` restores the last run.

Cleaning
  clean [options] [free text]   Find emails and (after approval) clean them.
  <any other text>              Same as `clean <text>` - e.g.  delete newsletters older than a year
  clean                         With no arguments: a short guided questionnaire.

  Options of `clean`:
    --from a.com,b@c.com        only these senders / domains
    --not-from x.com            never these senders
    --older 90d|6m|1y           older than (d=days, w=weeks, m=months, y=years)
    --larger 5 / --smaller 1    size in MB
    --category promotions,social,updates,forums
    --subject word1,word2       subject contains
    --read | --unread           read state
    --attachment yes|no
    --newsletters               newsletters only (has an unsubscribe link)
    --anywhere                  not only the Inbox
    --action trash|archive|label     (default: trash)
    --label NAME                label name for --action label
    --file criteria.json        load criteria from a JSON file (path to a local file)

At the approval step:  Y approve | N cancel | L list | X 1,3-5 deselect | I 2 include
                       XS sender | IS sender | P sender (protect forever) | A all | LOW low-risk only | M more

Results
  undo                          Restore the emails of the last run
  report [file.csv]             Save a per-email CSV report of the last run
  history                       Past runs
  summary [file.txt]            Save a text summary of this session

Connection and settings
  status                        Mode, model, keys, Gmail connection
  mcp                           Active MCP servers and their tools
  credentials [path]            Give the path of Google's credentials.json
  connect | disconnect          Sign in to / out of Gmail (opens the browser once)
  key openrouter|langsmith      Enter an API key (typed hidden)
  model [id]                    Show / set the OpenRouter model;  models [filter] lists them
  minage [days]                 Show / set the minimum email age that is never touched
  protected [list|add X|remove X|import file|export file]

  help | ?                      This help
  exit | quit                   Leave
""".strip("\n")

ACTION_TEXT = {
    "trash": "move to Trash (recoverable for 30 days)",
    "archive": "archive",
    "label": "label",
}

TERMINAL_EVENTS = ("awaiting_approval", "done", "run_error")


# ───────────────────────── output helpers ─────────────────────────

def say(tag: str, msg: str = "") -> None:
    print(f"[{tag}] {msg}" if msg else f"[{tag}]", flush=True)


def info(msg: str) -> None:
    say("INFO", msg)


def warn(msg: str) -> None:
    say("WARN", msg)


def err(msg: str) -> None:
    say("ERROR", msg)


def money(x: float) -> str:
    return f"${x:.6f}" if x and x < 0.01 else f"${x:.4f}"


def size_text(b: int | float | None) -> str:
    b = float(b or 0)
    for unit in ("B", "KB", "MB", "GB"):
        if b < 1024 or unit == "GB":
            return f"{b:.0f}{unit}" if unit == "B" else f"{b:.1f}{unit}"
        b /= 1024
    return f"{b:.1f}GB"


def clip(s: Any, n: int) -> str:
    s = str(s or "").replace("\n", " ")
    return s if len(s) <= n else s[: n - 1] + "…"


def ask(prompt: str) -> str:
    return input(prompt).strip()


def unquote(s: str) -> str:
    s = s.strip()
    if len(s) >= 2 and s[0] == s[-1] and s[0] in "\"'":
        return s[1:-1]
    return s


def split_args(line: str) -> list[str]:
    """Split on whitespace but keep "quoted phrases" together (Windows paths keep their backslashes)."""
    parts = re.findall(r'"[^"]*"|\'[^\']*\'|\S+', line)
    return [unquote(p) for p in parts]


# ───────────────────────── parsing ─────────────────────────

def parse_age_days(text: str) -> int:
    m = re.fullmatch(r"\s*(\d+)\s*([dwmy]?)\s*", text.lower())
    if not m:
        raise ValueError(f"Cannot read the age '{text}'. Use e.g. 90d, 8w, 6m or 1y.")
    n, unit = int(m.group(1)), m.group(2) or "d"
    days = n * {"d": 1, "w": 7, "m": 30, "y": 365}[unit]
    if days < 1:
        raise ValueError("Age must be at least 1 day.")
    return days


def parse_indices(spec: str, limit: int) -> set[int]:
    """'1,3-5' -> {1,3,4,5}; numbers are 1-based and must be within 1..limit."""
    out: set[int] = set()
    for part in re.split(r"[,\s]+", spec.strip()):
        if not part:
            continue
        m = re.fullmatch(r"(\d+)(?:-(\d+))?", part)
        if not m:
            raise ValueError(f"Not a number or range: '{part}'")
        a = int(m.group(1))
        b = int(m.group(2) or a)
        if a > b:
            a, b = b, a
        if a < 1 or b > limit:
            raise ValueError(f"Numbers must be between 1 and {limit}.")
        out.update(range(a, b + 1))
    return out


def _csv_list(s: str) -> list[str]:
    return [x.strip() for x in re.split(r"[,;]", s) if x.strip()]


class _ArgError(ValueError):
    pass


class _Parser(argparse.ArgumentParser):
    def error(self, message):  # argparse would call sys.exit()
        raise _ArgError(message)


def _clean_parser() -> _Parser:
    p = _Parser(prog="clean", add_help=False)
    p.add_argument("--from", dest="senders_include")
    p.add_argument("--not-from", dest="senders_exclude")
    p.add_argument("--older")
    p.add_argument("--larger", type=float)
    p.add_argument("--smaller", type=float)
    p.add_argument("--category")
    p.add_argument("--subject")
    g = p.add_mutually_exclusive_group()
    g.add_argument("--read", action="store_true")
    g.add_argument("--unread", action="store_true")
    p.add_argument("--attachment", choices=["yes", "no"])
    p.add_argument("--newsletters", action="store_true")
    p.add_argument("--anywhere", action="store_true")
    p.add_argument("--action", choices=["trash", "archive", "label"])
    p.add_argument("--label")
    p.add_argument("--file")
    p.add_argument("text", nargs="*")
    return p


def parse_clean_args(tokens: list[str]) -> tuple[dict, str]:
    """Turn `clean` options into (criteria dict, free text). Raises ValueError on bad input."""
    ns = _clean_parser().parse_args(tokens)
    crit: dict[str, Any] = {}
    if ns.file:
        path = Path(ns.file).expanduser()
        if not path.is_file():
            raise ValueError(f"File not found: {path}")
        try:
            data = json.loads(path.read_text(encoding="utf-8-sig"))
        except json.JSONDecodeError as e:
            raise ValueError(f"{path} is not valid JSON: {e}")
        if not isinstance(data, dict):
            raise ValueError("The criteria file must contain a JSON object.")
        inner = data.get("criteria", data)  # accepts a bare criteria object or {"criteria": {...}}
        crit.update(inner if isinstance(inner, dict) else data)
    if ns.senders_include:
        crit["senders_include"] = _csv_list(ns.senders_include)
    if ns.senders_exclude:
        crit["senders_exclude"] = _csv_list(ns.senders_exclude)
    if ns.older:
        crit["older_than_days"] = parse_age_days(ns.older)
    if ns.larger is not None:
        crit["larger_mb"] = ns.larger
    if ns.smaller is not None:
        crit["smaller_mb"] = ns.smaller
    if ns.category:
        crit["categories"] = _csv_list(ns.category)
    if ns.subject:
        crit["subject_words"] = _csv_list(ns.subject)
    if ns.read:
        crit["read_state"] = "read"
    if ns.unread:
        crit["read_state"] = "unread"
    if ns.attachment:
        crit["attachment"] = ns.attachment
    if ns.newsletters:
        crit["newsletter_only"] = True
    if ns.anywhere:
        crit["location"] = "anywhere"
    if ns.action:
        crit["action"] = ns.action
    if ns.label:
        crit["label_name"] = ns.label
    return crit, " ".join(ns.text).strip()


def wizard() -> tuple[dict, str]:
    """Guided questionnaire for `clean` with no arguments. Empty answer = skip."""
    print("Describe what to clean. Press Enter to skip a question.")
    crit: dict[str, Any] = {}
    text = ask("  In a sentence (optional): ")
    senders = ask("  Senders / domains (comma separated): ")
    if senders:
        crit["senders_include"] = _csv_list(senders)
    older = ask("  Older than (e.g. 90d, 6m, 1y): ")
    if older:
        crit["older_than_days"] = parse_age_days(older)
    larger = ask("  Larger than (MB): ")
    if larger:
        crit["larger_mb"] = float(larger)
    cats = ask("  Categories (promotions, social, updates, forums): ")
    if cats:
        crit["categories"] = _csv_list(cats)
    action = ask("  Action [trash/archive/label] (default trash): ").lower()
    if action:
        if action not in ("trash", "archive", "label"):
            raise ValueError("Action must be trash, archive or label.")
        crit["action"] = action
        if action == "label":
            crit["label_name"] = ask("  Label name (default Cleanup): ") or "Cleanup"
    return crit, text


# ───────────────────────── streaming ─────────────────────────

def print_event(ev: dict) -> None:
    t = ev.get("type")
    if t == "run_started":
        info(f"Run started (model: {ev.get('model')})")
    elif t == "node_start":
        info(f"Entering node: {ev.get('node')}  ({ev.get('label', '')})")
    elif t == "node_end":
        info(f"Finished node: {ev.get('node')} in {ev.get('duration_s', 0)}s")
        for s in ev.get("usage") or []:
            print(f"         LLM step '{s.get('step')}': {s.get('total_tokens', 0)} tokens, "
                  f"cost {money(s.get('cost_actual', 0.0))} (theoretical {money(s.get('cost_theoretical', 0.0))})",
                  flush=True)
    elif t == "node_error":
        err(f"Node {ev.get('node')} failed: {ev.get('message')}")
    elif t == "run_error":
        err(ev.get("message", "Unknown error"))


def stream(run, start: int = 0) -> str:
    """Print the run's events live until it reaches approval / done / error. Returns the phase."""
    seen = start
    idle_after_phase = 0
    while True:
        with run.cond:
            run.cond.wait_for(lambda: len(run.events) > seen, timeout=1.0)
            new = run.events[seen:]
            seen = len(run.events)
            phase = run.phase
        for ev in new:
            print_event(ev)
        if any(ev.get("type") in TERMINAL_EVENTS for ev in new):
            return run.phase
        if phase in ("awaiting_approval", "done", "error") and not new:
            idle_after_phase += 1
            if idle_after_phase >= 3:  # terminal phase but its closing event never came
                return phase
        else:
            idle_after_phase = 0


# ───────────────────────── approval (HITL) ─────────────────────────

def show_preview(p: dict) -> None:
    print()
    print("=" * 66)
    print(" APPROVAL NEEDED - nothing has been changed yet")
    print("=" * 66)
    print(f" Action:    {ACTION_TEXT.get(p.get('action'), p.get('action'))}"
          + (f" '{p.get('label_name')}'" if p.get("action") == "label" else ""))
    tags = p.get("criteria_tags") or []
    if tags:
        print(f" Criteria:  {' | '.join(tags)}")
    print(f" Query:     {p.get('query')}")
    more = "  (more available - type M)" if p.get("has_more") else ""
    print(f" Matches:   {p.get('total_estimate', 0)} found, {p.get('shown', 0)} loaded{more}")
    ev = p.get("evaluation") or {}
    if ev:
        gate = "PASSED" if ev.get("passed", True) else "NOT PASSED - strong confirmation required"
        print(f" Safety:    score {ev.get('score', '?')}/5, gate {gate}")
        if ev.get("reason"):
            print(f"            {clip(ev['reason'], 100)}")
    for w in p.get("warnings") or []:
        warn(clip(w, 200))
    groups = p.get("groups") or []
    if groups:
        print("\n Top senders:")
        print(f"   {'count':>5}  {'size':>8}  {'risk':<6}  sender")
        for g in groups[:12]:
            print(f"   {g.get('count', 0):>5}  {size_text(g.get('size_bytes')):>8}  {g.get('risk', ''):<6}  "
                  f"{clip(g.get('sender'), 44)}")
        if len(groups) > 12:
            print(f"   ... and {len(groups) - 12} more senders")


def list_emails(emails: list[dict], selected: set[str], page: int = 1, per: int = 25) -> None:
    start = (page - 1) * per
    chunk = emails[start:start + per]
    if not chunk:
        print("  (no emails on this page)")
        return
    print(f"\n  {'#':>4} sel risk   {'date':<10} {'size':>7}  sender / subject")
    for i, e in enumerate(chunk, start + 1):
        mark = "[x]" if e["id"] in selected else "[ ]"
        print(f"  {i:>4} {mark} {e.get('risk', ''):<6} {str(e.get('date', ''))[:10]:<10} "
              f"{size_text(e.get('size_bytes')):>7}  {clip(e.get('sender'), 28)} - {clip(e.get('subject'), 40)}")
    pages = (len(emails) + per - 1) // per
    print(f"  page {page}/{pages}  (L <page> for another page)")


def default_selection(emails: list[dict]) -> set[str]:
    """Everything except high-risk mail (invoices, security notices, personal senders...)."""
    return {e["id"] for e in emails if e.get("risk") != "high"}


def approval_loop(run, preview: dict) -> dict:
    """Interactive [Y/N] step. Returns the decision dict for runner.resume_run()."""
    from agent import runner

    emails: list[dict] = list(preview["emails"])
    selected = default_selection(emails)
    protect: list[str] = []
    show_preview(preview)
    high = sum(1 for e in emails if e.get("risk") == "high")
    if high:
        info(f"{high} high-risk email(s) are NOT selected by default (type L to review them).")

    def status_line() -> None:
        total_bytes = sum(e.get("size_bytes", 0) for e in emails if e["id"] in selected)
        print(f"\n Selected {len(selected)} of {len(emails)} emails ({size_text(total_bytes)})")

    while True:
        status_line()
        raw = ask(" Approve? [Y]es / [N]o / [L]ist / [X]/[I] edit / [P]rotect / [M]ore / [?]: ")
        cmd, _, arg = raw.partition(" ")
        cmd, arg = cmd.lower(), arg.strip()
        try:
            if cmd in ("n", "no", "cancel", "q"):
                return {"approved": False, "selected_ids": [], "protect_senders": protect}
            if cmd in ("?", "h", "help"):
                print(HELP.split("At the approval step:")[1].split("Results")[0].strip())
            elif cmd in ("l", "list"):
                list_emails(emails, selected, int(arg) if arg.isdigit() else 1)
            elif cmd in ("x", "i"):
                if not arg:
                    raise ValueError(f"Give numbers, e.g.  {cmd.upper()} 1,3-5   (numbers are shown by L)")
                ids = {emails[i - 1]["id"] for i in parse_indices(arg, len(emails))}
                selected = selected - ids if cmd == "x" else selected | ids
            elif cmd in ("xs", "is"):
                if not arg:
                    raise ValueError("Give a sender or domain, e.g.  XS news@shop.com")
                ids = {e["id"] for e in emails if arg.lower() in str(e.get("sender", "")).lower()}
                if not ids:
                    raise ValueError(f"No loaded email matches '{arg}'.")
                selected = selected - ids if cmd == "xs" else selected | ids
            elif cmd in ("p", "protect"):
                if not arg:
                    raise ValueError("Give a sender, e.g.  P boss@company.com")
                sender = arg.lower()
                protect.append(sender)
                selected -= {e["id"] for e in emails if str(e.get("sender", "")).lower() == sender}
                info(f"'{sender}' will be added to the protected list when you approve.")
            elif cmd == "a":
                selected = {e["id"] for e in emails}
            elif cmd == "low":
                selected = {e["id"] for e in emails if e.get("risk") == "low"}
            elif cmd in ("m", "more"):
                if not preview.get("has_more"):
                    info("No more matches to load.")
                else:
                    res = runner.load_more(run.id)
                    new = res.get("emails", [])
                    emails += new
                    selected |= default_selection(new)
                    preview["has_more"] = bool(res.get("has_more"))
                    info(f"Loaded {len(new)} more emails ({len(emails)} total).")
            elif cmd in ("y", "yes"):
                if not selected:
                    warn("Nothing is selected.")
                    continue
                decision = {"approved": True, "selected_ids": sorted(selected), "protect_senders": protect}
                need_strong = len(selected) > preview.get("strong_confirm_over", 100) or preview.get("force_strong_confirm")
                if need_strong:
                    print(f" Strong confirmation: this will {ACTION_TEXT.get(preview['action'])} {len(selected)} emails.")
                    typed = ask(f" Type {len(selected)} to confirm (anything else cancels): ")
                    if typed != str(len(selected)):
                        info("Not confirmed - back to the selection.")
                        continue
                    decision["confirm_count"] = len(selected)
                return decision
            elif cmd == "":
                continue
            else:
                warn("Unknown answer. Type ? for the choices.")
        except ValueError as e:
            warn(str(e))
        except Exception as e:  # e.g. Gmail error while loading more
            err(str(e))


# ───────────────────────── result printing ─────────────────────────

def show_usage(usage: dict | None) -> None:
    steps = (usage or {}).get("steps") or []
    tot = (usage or {}).get("totals") or {}
    print("\n--- Cost and usage ---")
    if not steps:
        print(" No LLM calls were made in this run.")
        return
    print(f" {'step':<14} {'model':<36} {'tokens':>7} {'actual':>10} {'theoretical':>12} {'time':>6}")
    for s in steps:
        print(f" {clip(s.get('step'), 14):<14} {clip(s.get('model'), 36):<36} {s.get('total_tokens', 0):>7} "
              f"{money(s.get('cost_actual', 0.0)):>10} {money(s.get('cost_theoretical', 0.0)):>12} "
              f"{s.get('latency_s', 0.0):>5.1f}s")
    print(f" {'TOTAL':<14} {'':<36} {tot.get('total_tokens', 0):>7} {money(tot.get('cost_actual', 0.0)):>10} "
          f"{money(tot.get('cost_theoretical', 0.0)):>12} {tot.get('latency_s', 0.0):>5.1f}s")
    print(" (theoretical = what the same tokens would cost at the equivalent paid model's price; "
          "free models cost 0 in practice)")


def show_final(final: dict) -> None:
    print()
    status = final.get("status")
    print("=" * 66)
    print(f" RESULT: {status}")
    print("=" * 66)
    if final.get("summary") and status != "error":  # errors were already printed as [ERROR]
        print(f" {final['summary']}")
    r = final.get("result") or {}
    if r:
        print(f" requested {r.get('requested', 0)} | succeeded {r.get('succeeded', 0)} | failed {r.get('failed_count', 0)}"
              f" | freed {size_text(r.get('freed_bytes'))}")
        for f in (r.get("failed") or [])[:5]:
            warn(f"{f.get('id')}: {f.get('error')}")
    for w in final.get("warnings") or []:
        warn(clip(w, 200))
    show_usage(final.get("usage"))
    if status in ("done", "partial"):
        info("Type `undo` to restore these emails, or `report <file.csv>` to save a per-email report.")


# ───────────────────────── session ─────────────────────────

class Session:
    def __init__(self) -> None:
        self.last_run = None
        self.log: list[dict] = []

    # ---- one cleaning request, start to finish ----
    def do_clean(self, criteria: dict, text: str) -> None:
        from agent import runner

        label = text or json.dumps(criteria, ensure_ascii=False)
        run = runner.start_run({"criteria": criteria, "user_text": text})
        self.last_run = run
        try:
            phase = stream(run)
            if phase == "awaiting_approval" and run.preview:
                decision = approval_loop(run, run.preview)
                mark = len(run.events)
                runner.resume_run(run.id, decision)
                if not decision["approved"]:
                    info("Cancelled. Nothing was changed.")
                phase = stream(run, start=mark)
        except KeyboardInterrupt:
            warn("Stopped waiting. Nothing is changed without your approval.")
            self._log(label, {"status": "interrupted", "summary": "Interrupted by the user."})
            return
        final = run.final or {"status": "error", "summary": "The run ended without a result."}
        show_final(final)
        self._log(label, final)

    def _log(self, request: str, final: dict) -> None:
        totals = (final.get("usage") or {}).get("totals") or {}
        self.log.append({
            "time": time.strftime("%Y-%m-%d %H:%M:%S"), "request": request,
            "status": final.get("status"), "summary": final.get("summary", ""),
            "cost_actual": totals.get("cost_actual", 0.0), "cost_theoretical": totals.get("cost_theoretical", 0.0),
            "tokens": totals.get("total_tokens", 0),
        })

    # ---- commands ----
    def cmd_status(self) -> None:
        from agent import config as cfg, tools

        s = cfg.load_settings()
        print(f" Mode:               {'MOCK (fake demo mailbox)' if cfg.is_mock() else 'Gmail (real)'}")
        print(f" Model:              {s['model']}")
        print(f" Equivalent model:   {s['equivalent_model']}  (prices the theoretical cost of free models)")
        print(f" OpenRouter key:     {'set' if s['openrouter_api_key'] else 'NOT SET  ->  type: key openrouter'}")
        print(f" LangSmith tracing:  {'on, project ' + s['langsmith_project'] if s['langsmith_api_key'] else 'off (optional: key langsmith)'}")
        print(f" Minimum email age:  {s['min_age_days']} days (never touched)")
        print(f" Protected senders:  {len(cfg.load_protected())}")
        try:
            st = tools.gmail_status()
            print(f" Gmail:              {'connected as ' + str(st.get('email')) if st.get('connected') else 'not connected'}"
                  f"{'' if st.get('has_credentials') else '  (no credentials.json yet: type credentials)'}")
        except Exception as e:
            print(f" Gmail:              unavailable ({e})")
        print(f" Data folder:        {cfg.data_dir()}")

    def cmd_mcp(self) -> None:
        from agent import tools

        info("Starting / querying the MCP server...")
        data = tools.mcp_overview()
        for srv in data.get("servers", []):
            state = "RUNNING" if srv.get("running") else "NOT RUNNING"
            print(f"\n MCP server: {srv.get('name')}  [{srv.get('transport')}]  {state}"
                  f"{'  (mock mailbox)' if srv.get('mock') else ''}")
            print(f"   {srv.get('description', '')}")
            if srv.get("error"):
                err(srv["error"])
            if "connected" in srv:
                acct = f" as {srv.get('email')}" if srv.get("email") else ""
                print(f"   Gmail connection: {'connected' + acct if srv['connected'] else 'not connected'}")
            for t in srv.get("tools") or []:
                name = t.get("name") if isinstance(t, dict) else str(t)
                desc = t.get("description", "") if isinstance(t, dict) else ""
                print(f"   - {name}: {clip(desc, 70)}")

    def cmd_credentials(self, arg: str) -> None:
        from agent import config as cfg

        path = unquote(arg) or unquote(ask(" Path to Google's credentials.json: "))
        if not path:
            return
        src = Path(path).expanduser()
        if not src.is_file():
            raise ValueError(f"File not found: {src}")
        try:
            data = json.loads(src.read_text(encoding="utf-8-sig"))
        except json.JSONDecodeError:
            raise ValueError("That file is not valid JSON.")
        if not isinstance(data, dict) or not ({"installed", "web"} & data.keys()):
            raise ValueError("This does not look like a Google OAuth credentials.json "
                             "(download it from Google Cloud Console as an OAuth *Desktop app*).")
        shutil.copyfile(src, cfg.credentials_path())
        info(f"Saved to {cfg.credentials_path()}. Now type: connect")

    def cmd_connect(self) -> None:
        from agent import config as cfg, tools

        if not cfg.is_mock() and not cfg.credentials_path().exists():
            info("No credentials.json yet.")
            self.cmd_credentials("")
            if not cfg.credentials_path().exists():
                return
        info("Connecting to Gmail (a browser window may open to sign in)...")
        res = tools.gmail_connect()
        info(f"Connected as {res.get('email')}" if res.get("connected", True) else "Not connected.")

    def cmd_key(self, arg: str) -> None:
        from agent import config as cfg

        which = arg.lower().strip()
        names = {"openrouter": "openrouter_api_key", "langsmith": "langsmith_api_key"}
        if which not in names:
            raise ValueError("Usage: key openrouter   or   key langsmith")
        value = getpass.getpass(f" {which} API key (input is hidden): ").strip()
        if not value:
            info("Nothing entered - key unchanged.")
            return
        cfg.save_settings({names[which]: value})
        info(f"{which} key saved to {cfg.data_dir()}")

    def cmd_model(self, arg: str) -> None:
        from agent import config as cfg

        if not arg:
            print(f" Current model: {cfg.load_settings()['model']}   (list: models [filter])")
            return
        if "/" not in arg or " " in arg:
            raise ValueError("A model id looks like  provider/name  e.g. openai/gpt-4o-mini")
        cfg.save_settings({"model": arg})
        info(f"Model set to {arg}")

    def cmd_models(self, arg: str) -> None:
        from agent import llm

        found = [m for m in llm.get_models() if arg.lower() in m["id"].lower()]
        if not found:
            print(" No model matches.")
            return
        print(f" {'model':<56} {'$/1M in':>9} {'$/1M out':>9}")
        for m in found[:40]:
            tag = "free" if m.get("free") else ""
            print(f" {clip(m['id'], 56):<56} {m.get('prompt_price', 0) * 1e6:>9.3f} "
                  f"{m.get('completion_price', 0) * 1e6:>9.3f} {tag}")
        if len(found) > 40:
            print(f" ... {len(found) - 40} more - narrow it with a filter, e.g. models llama")

    def cmd_minage(self, arg: str) -> None:
        from agent import config as cfg

        if not arg:
            print(f" Minimum email age: {cfg.load_settings()['min_age_days']} days")
            return
        if not arg.isdigit() or int(arg) < 1:
            raise ValueError("Give a whole number of days (>= 1).")
        cfg.save_settings({"min_age_days": int(arg)})
        info(f"Emails younger than {int(arg)} days will never be touched.")

    def cmd_protected(self, arg: str) -> None:
        from agent import config as cfg

        sub, _, rest = arg.partition(" ")
        sub, rest = sub.lower(), rest.strip()
        if sub in ("", "list"):
            items = cfg.load_protected()
            print(" Protected senders (never cleaned):" if items else " The protected list is empty.")
            for s in items:
                print(f"   {s}")
        elif sub == "add" and rest:
            cfg.add_protected(_csv_list(rest.replace(" ", ",")))
            info("Added.")
        elif sub == "remove" and rest:
            drop = {s.lower() for s in _csv_list(rest.replace(" ", ","))}
            cfg.save_protected([s for s in cfg.load_protected() if s not in drop])
            info("Removed.")
        elif sub == "import" and rest:
            src = Path(unquote(rest)).expanduser()
            if not src.is_file():
                raise ValueError(f"File not found: {src}")
            senders = [row[0].strip() for row in csv.reader(src.read_text(encoding="utf-8-sig").splitlines())
                       if row and row[0].strip().lower() not in ("sender", "email", "שולח")]
            cfg.add_protected(senders)
            info(f"Imported {len(senders)} entries.")
        elif sub == "export" and rest:
            dst = Path(unquote(rest)).expanduser()
            dst.write_text("\n".join(cfg.load_protected()) + "\n", encoding="utf-8")
            info(f"Saved to {dst}")
        else:
            raise ValueError("Usage: protected [list | add X | remove X | import file | export file]")

    def cmd_undo(self) -> None:
        from agent import runner

        if not self.last_run:
            raise ValueError("There is no run to undo in this session.")
        res = runner.undo_run(self.last_run.id)
        info(f"Restored {res['restored']} emails" + (f", {res['failed']} failed." if res["failed"] else "."))

    def cmd_report(self, arg: str) -> None:
        from agent import runner

        if not self.last_run:
            raise ValueError("There is no run to report in this session.")
        dst = Path(unquote(arg) or f"cleanup-report-{time.strftime('%Y%m%d-%H%M%S')}.csv").expanduser()
        dst.write_text(runner.report_csv(self.last_run.id), encoding="utf-8")
        info(f"Report saved to {dst.resolve()}")

    def cmd_history(self) -> None:
        from agent import config as cfg

        rows = cfg.load_history()[-15:]
        if not rows:
            print(" No past runs yet.")
            return
        for h in rows:
            print(f" {h.get('ts')}  {h.get('action'):<8} ok={h.get('succeeded')} failed={h.get('failed')}  "
                  f"cost={money(h.get('cost_actual') or 0.0)}")

    def cmd_summary(self, arg: str) -> None:
        if not self.log:
            raise ValueError("Nothing to summarise yet - run a cleaning request first.")
        dst = Path(unquote(arg) or f"session-summary-{time.strftime('%Y%m%d-%H%M%S')}.txt").expanduser()
        lines = [f"Gmail Cleanup Agent - session summary ({time.strftime('%Y-%m-%d %H:%M')})", ""]
        for i, e in enumerate(self.log, 1):
            lines += [f"{i}. [{e['time']}] {e['request']}",
                      f"   status: {e['status']}",
                      f"   result: {e['summary']}",
                      f"   tokens: {e['tokens']}  cost: {money(e['cost_actual'])}  "
                      f"theoretical: {money(e['cost_theoretical'])}", ""]
        lines.append(f"Total cost: {money(sum(e['cost_actual'] for e in self.log))} "
                     f"(theoretical {money(sum(e['cost_theoretical'] for e in self.log))})")
        dst.write_text("\n".join(lines) + "\n", encoding="utf-8")
        info(f"Summary saved to {dst.resolve()}")

    # ---- dispatch ----
    def handle(self, line: str) -> bool:
        """Run one input line. Returns False to leave the program."""
        line = line.strip()
        if not line:
            return True
        first, _, rest = line.partition(" ")
        word, rest = first.lower(), rest.strip()
        try:
            if word in ("exit", "quit"):
                return False
            if word in ("help", "?"):
                print(HELP)
            elif word == "status":
                self.cmd_status()
            elif word == "mcp":
                self.cmd_mcp()
            elif word == "credentials":
                self.cmd_credentials(rest)
            elif word == "connect":
                self.cmd_connect()
            elif word == "disconnect":
                from agent import tools
                tools.gmail_disconnect()
                info("Disconnected from Gmail.")
            elif word == "key":
                self.cmd_key(rest)
            elif word == "model":
                self.cmd_model(rest)
            elif word == "models":
                self.cmd_models(rest)
            elif word == "minage":
                self.cmd_minage(rest)
            elif word == "protected":
                self.cmd_protected(rest)
            elif word == "undo":
                self.cmd_undo()
            elif word == "report":
                self.cmd_report(rest)
            elif word == "history":
                self.cmd_history()
            elif word == "summary":
                self.cmd_summary(rest)
            elif word == "clean":
                crit, text = parse_clean_args(split_args(rest)) if rest else wizard()
                self.do_clean(crit, text)
            else:  # anything else is a free-text request (the guardrails node decides if it is in scope)
                self.do_clean({}, line)
        except (ValueError, OSError) as e:
            err(str(e))
        except KeyboardInterrupt:
            print()
            warn("Interrupted.")
        except Exception as e:
            from agent import runner
            message, _kind = runner._friendly(e)
            err(message)
        return True


# ───────────────────────── entry ─────────────────────────

BANNER = """
==============================================================
   Gmail Cleanup Agent  v1.0.0   (terminal)
   LangGraph + OpenRouter + Gmail MCP
==============================================================
"""


def run_terminal() -> int:
    for stream_ in (sys.stdout, sys.stderr):
        try:
            stream_.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    os.environ["GCA_CLI_STREAM"] = "1"  # the terminal prints node progress itself (see nodes.node)

    try:
        from dotenv import load_dotenv
        load_dotenv()
    except Exception:
        pass

    from agent import config as cfg, tools

    cfg.apply_env()
    print(BANNER)
    if cfg.is_mock():
        info("MOCK MODE: using a fake demo mailbox (no Gmail account needed).")
    if not cfg.load_settings()["openrouter_api_key"]:
        warn("No OpenRouter key yet. Type `key openrouter` (free models need a key too).")
    info("Type `help` for commands, or just describe what to clean. Nothing changes without your approval.")

    session = Session()
    try:
        while True:
            try:
                line = input(PROMPT)
            except EOFError:
                print()
                break
            except KeyboardInterrupt:
                print()
                info("Type `exit` to leave.")
                continue
            if not session.handle(line):
                break
    finally:
        tools.shutdown_client()
    return 0
