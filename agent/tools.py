"""
Agent extensions: MCP client for Gmail.

The graph never calls Google directly. It starts the Gmail MCP server
(agent/mcp_gmail_server.py) as a stdio subprocess and calls its tools through
the Model Context Protocol. A single long-lived session is kept in a background
thread so graph nodes (synchronous) can call tools cheaply.
"""
from __future__ import annotations

import asyncio
import json
import os
import sys
import threading
from concurrent.futures import TimeoutError as FutureTimeout
from pathlib import Path
from typing import Any

from agent import config

SERVER_NAME = "gmail-cleanup"
SERVER_DESCRIPTION = "Gmail (search, trash, archive, label) - local MCP server over stdio"


class McpError(RuntimeError):
    """A tool call failed or the MCP server could not be reached."""


def _server_command() -> tuple[str, list[str], str | None]:
    if getattr(sys, "frozen", False):  # PyInstaller: the exe re-launches itself
        return sys.executable, ["--mcp-server"], None
    root = str(Path(__file__).resolve().parent.parent)
    return sys.executable, ["-m", "agent.mcp_gmail_server"], root


class McpGmailClient:
    def __init__(self) -> None:
        self._thread: threading.Thread | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._session = None
        self._ready = threading.Event()
        self._stop: asyncio.Event | None = None
        self._start_error: str | None = None
        self._lock = threading.Lock()
        self.tools: list[dict[str, str]] = []

    # ───────────────────────── lifecycle ─────────────────────────

    def start(self, timeout: float = 45.0) -> None:
        """Idempotent and safe to call from many threads: only one server process is ever started;
        concurrent callers just wait for it to become ready."""
        with self._lock:
            if self._thread is None or not self._thread.is_alive():
                self._start_error = None
                self._session = None
                self._ready.clear()
                self._thread = threading.Thread(target=self._thread_main, name="mcp-client", daemon=True)
                self._thread.start()
        if not self._ready.wait(timeout):
            raise McpError("שרת ה-MCP של Gmail לא עלה בזמן.")
        if self._start_error:
            raise McpError(f"שרת ה-MCP של Gmail נכשל באתחול: {self._start_error}")
        if self._session is None:
            raise McpError("שרת ה-MCP של Gmail הפסיק לפעול.")

    def _thread_main(self) -> None:
        try:
            asyncio.run(self._main())
        except Exception as e:  # pragma: no cover - surfaced through start()
            self._start_error = self._start_error or str(e)
            self._ready.set()

    async def _main(self) -> None:
        from mcp import ClientSession, StdioServerParameters
        from mcp.client.stdio import stdio_client

        command, args, cwd = _server_command()
        env = dict(os.environ)
        env["PYTHONIOENCODING"] = "utf-8"
        params = StdioServerParameters(command=command, args=args, env=env, cwd=cwd)
        self._loop = asyncio.get_running_loop()
        self._stop = asyncio.Event()
        try:
            async with stdio_client(params) as (read, write):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    listed = await session.list_tools()
                    self.tools = [{"name": t.name, "description": (t.description or "").strip().split("\n")[0]}
                                  for t in listed.tools]
                    self._session = session
                    self._ready.set()
                    await self._stop.wait()
        except Exception as e:
            self._start_error = str(e) or e.__class__.__name__
            self._ready.set()
        finally:
            self._session = None

    def close(self) -> None:
        if self._loop and self._stop:
            self._loop.call_soon_threadsafe(self._stop.set)
        if self._thread:
            self._thread.join(timeout=5)
        self._session = None
        self._ready.clear()

    # ───────────────────────── calls ─────────────────────────

    async def _call(self, name: str, arguments: dict) -> Any:
        res = await self._session.call_tool(name, arguments)
        text = "".join(getattr(c, "text", "") for c in res.content)
        if res.isError:
            raise McpError(text or f"MCP tool {name} failed")
        structured = getattr(res, "structuredContent", None)
        if structured is not None:
            return structured.get("result", structured) if set(structured) == {"result"} else structured
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            return {"text": text}

    def call(self, name: str, arguments: dict | None = None, timeout: float = 180.0) -> Any:
        if self._session is None:
            self.start()
        fut = asyncio.run_coroutine_threadsafe(self._call(name, arguments or {}), self._loop)
        try:
            return fut.result(timeout)
        except FutureTimeout:
            fut.cancel()
            raise McpError(f"הקריאה ל-{name} חרגה מהזמן המותר ({int(timeout)} שניות).")
        except McpError:
            raise
        except Exception as e:
            raise McpError(f"הקריאה ל-{name} נכשלה: {e}") from e


_client: McpGmailClient | None = None
_client_lock = threading.Lock()


def get_client() -> McpGmailClient:
    global _client
    with _client_lock:
        if _client is None:
            _client = McpGmailClient()
        return _client


def shutdown_client() -> None:
    global _client
    with _client_lock:
        if _client is not None:
            _client.close()
            _client = None


# ───────────────────────── typed wrappers used by the graph / API ─────────────────────────

def gmail_status() -> dict:
    return get_client().call("gmail_status", timeout=60)


def gmail_connect() -> dict:
    return get_client().call("gmail_connect", timeout=300)


def gmail_disconnect() -> dict:
    return get_client().call("gmail_disconnect", timeout=60)


def gmail_list_messages(query: str, max_results: int = 500, page_token: str | None = None) -> dict:
    args: dict[str, Any] = {"query": query, "max_results": max_results}
    if page_token:
        args["page_token"] = page_token
    return get_client().call("gmail_list_messages", args)


def gmail_apply(action: str, ids: list[str], label: str | None = None, undo: bool = False) -> dict:
    """Run a cleanup action (or its undo) on message ids. Returns {"ok": [...], "failed": [...]}."""
    tool = {
        ("trash", False): "gmail_trash_messages", ("trash", True): "gmail_untrash_messages",
        ("archive", False): "gmail_archive_messages", ("archive", True): "gmail_unarchive_messages",
        ("label", False): "gmail_label_messages", ("label", True): "gmail_unlabel_messages",
    }[(action, undo)]
    ok: list[str] = []
    failed: list[dict] = []
    for i in range(0, len(ids), 200):
        args: dict[str, Any] = {"ids": ids[i:i + 200]}
        if action == "label":
            args["label"] = label or "Cleanup"
        res = get_client().call(tool, args)
        ok += res.get("ok", [])
        failed += res.get("failed", [])
    return {"ok": ok, "failed": failed}


def mcp_overview() -> dict:
    """What the UI's MCP panel shows: server, state, tools, account."""
    info: dict[str, Any] = {
        "servers": [{"name": SERVER_NAME, "description": SERVER_DESCRIPTION,
                     "transport": "stdio", "mock": config.is_mock()}],
    }
    try:
        client = get_client()
        client.start()
        status = gmail_status()
        info["servers"][0].update({"running": True, "tools": client.tools, **status})
    except Exception as e:
        info["servers"][0].update({"running": False, "tools": [], "connected": False,
                                   "has_credentials": config.credentials_path().exists(),
                                   "error": str(e)})
    return info
