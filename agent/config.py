"""
Gmail Cleanup Agent - local configuration and storage.

Everything the app persists (settings, API keys, protected senders, profiles,
history, Google credentials/token) lives in a per-user data directory:

    Windows : %APPDATA%\\GmailCleanupAgent
    Other   : ~/.gmail-cleanup-agent

so it keeps working when the app is packaged as an .exe (where __file__
points to a temp folder) and secrets never end up next to the source code.
Override with the GCA_DATA_DIR environment variable (used by tests).
"""
from __future__ import annotations

import json
import os
import threading
from pathlib import Path
from typing import Any

APP_NAME = "GmailCleanupAgent"
_lock = threading.RLock()

DEFAULT_SETTINGS: dict[str, Any] = {
    "openrouter_api_key": "",
    "langsmith_api_key": "",
    "langsmith_project": "gmail-cleanup-agent",
    "model": "nvidia/nemotron-3-ultra-550b-a55b:free",
    # Model whose price is used to compute the *theoretical* cost of free models.
    "equivalent_model": "openai/gpt-4o-mini",
    "min_age_days": 30,
}


def data_dir() -> Path:
    override = os.getenv("GCA_DATA_DIR")
    if override:
        path = Path(override)
    elif os.name == "nt":
        path = Path(os.getenv("APPDATA", str(Path.home()))) / APP_NAME
    else:
        path = Path.home() / ".gmail-cleanup-agent"
    path.mkdir(parents=True, exist_ok=True)
    return path


def credentials_path() -> Path:
    return data_dir() / "credentials.json"


def token_path() -> Path:
    return data_dir() / "token.json"


def is_mock() -> bool:
    """Mock mode swaps the real Gmail backend for an in-memory fake mailbox."""
    return os.getenv("GCA_MOCK", "").lower() in ("1", "true", "yes")


# ───────────────────────── generic JSON store ─────────────────────────

def _read_json(name: str, default: Any) -> Any:
    path = data_dir() / name
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return default


def _write_json(name: str, value: Any) -> None:
    path = data_dir() / name
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)


# ───────────────────────── settings ─────────────────────────

def load_settings() -> dict[str, Any]:
    with _lock:
        stored = _read_json("settings.json", {})
    merged = {**DEFAULT_SETTINGS, **{k: v for k, v in stored.items() if k in DEFAULT_SETTINGS}}
    # Environment (.env) is a development fallback for the keys.
    if not merged["openrouter_api_key"]:
        merged["openrouter_api_key"] = os.getenv("OPENROUTER_API_KEY", "")
    if not merged["langsmith_api_key"]:
        merged["langsmith_api_key"] = os.getenv("LANGSMITH_API_KEY", os.getenv("LANGCHAIN_API_KEY", ""))
    return merged


def save_settings(updates: dict[str, Any]) -> dict[str, Any]:
    with _lock:
        stored = _read_json("settings.json", {})
        for key, value in updates.items():
            if key in DEFAULT_SETTINGS and value is not None:
                stored[key] = value
        if "min_age_days" in stored:
            stored["min_age_days"] = max(1, int(stored["min_age_days"]))
        _write_json("settings.json", stored)
    apply_env()
    return load_settings()


def apply_env() -> None:
    """Export LangSmith settings so tracing (via @traceable / LangGraph) is on."""
    s = load_settings()
    if s["langsmith_api_key"]:
        os.environ["LANGSMITH_API_KEY"] = s["langsmith_api_key"]
        os.environ["LANGSMITH_TRACING"] = "true"
        os.environ["LANGSMITH_PROJECT"] = s["langsmith_project"] or "gmail-cleanup-agent"
        # legacy names, for older langsmith/langchain versions
        os.environ["LANGCHAIN_TRACING_V2"] = "true"
        os.environ["LANGCHAIN_API_KEY"] = s["langsmith_api_key"]
        os.environ["LANGCHAIN_PROJECT"] = os.environ["LANGSMITH_PROJECT"]
    else:
        os.environ["LANGSMITH_TRACING"] = "false"
        os.environ["LANGCHAIN_TRACING_V2"] = "false"


def masked_settings() -> dict[str, Any]:
    """Settings safe to send to the browser: secrets are replaced by a flag."""
    s = load_settings()
    out = dict(s)
    for key in ("openrouter_api_key", "langsmith_api_key"):
        out[f"{key}_set"] = bool(s[key])
        out[key] = ""
    return out


# ───────────────────────── protected senders ─────────────────────────

def load_protected() -> list[str]:
    with _lock:
        return list(_read_json("protected.json", []))


def save_protected(senders: list[str]) -> list[str]:
    cleaned = sorted({s.strip().lower() for s in senders if s and s.strip()})
    with _lock:
        _write_json("protected.json", cleaned)
    return cleaned


def add_protected(senders: list[str]) -> list[str]:
    return save_protected(load_protected() + list(senders))


# ───────────────────────── profiles ─────────────────────────

def load_profiles() -> dict[str, dict]:
    with _lock:
        return dict(_read_json("profiles.json", {}))


def save_profile(name: str, criteria: dict) -> dict[str, dict]:
    name = name.strip()
    if not name:
        raise ValueError("Profile name is required")
    with _lock:
        profiles = _read_json("profiles.json", {})
        profiles[name] = criteria
        _write_json("profiles.json", profiles)
    return profiles


def delete_profile(name: str) -> dict[str, dict]:
    with _lock:
        profiles = _read_json("profiles.json", {})
        profiles.pop(name, None)
        _write_json("profiles.json", profiles)
    return profiles


# ───────────────────────── history ─────────────────────────

def append_history(entry: dict) -> None:
    with _lock:
        history = _read_json("history.json", [])
        history.append(entry)
        _write_json("history.json", history[-200:])


def load_history() -> list[dict]:
    with _lock:
        return list(_read_json("history.json", []))
