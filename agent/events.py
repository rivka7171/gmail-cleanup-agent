"""
Per-run event sinks: graph nodes report progress (node_start / node_end / usage)
to whoever started the run (the API's SSE stream, or an eval script).
Sinks are looked up by LangGraph thread_id, so nothing non-serialisable ever
enters the graph state or checkpoints.
"""
from __future__ import annotations

import threading
import time
from typing import Any, Callable

_sinks: dict[str, Callable[[dict], None]] = {}
_lock = threading.Lock()


def register(thread_id: str, sink: Callable[[dict], None]) -> None:
    with _lock:
        _sinks[thread_id] = sink


def unregister(thread_id: str) -> None:
    with _lock:
        _sinks.pop(thread_id, None)


def emit(thread_id: str | None, type_: str, **data: Any) -> None:
    if not thread_id:
        return
    with _lock:
        sink = _sinks.get(thread_id)
    if sink:
        sink({"type": type_, "ts": round(time.time(), 3), **data})
