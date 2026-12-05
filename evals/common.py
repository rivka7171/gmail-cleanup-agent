"""
Shared helpers for the evals.

The evals run the REAL LangGraph agent and the REAL Gmail MCP server, but against
an in-memory fake mailbox (GCA_MOCK=1), so they need no Google account and never
touch a real inbox. They do call OpenRouter, so OPENROUTER_API_KEY must be set
(in .env or the environment).
"""
from __future__ import annotations

import csv
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RESULTS = Path(__file__).resolve().parent / "results"
sys.path.insert(0, str(ROOT))

os.environ["GCA_MOCK"] = "1"                       # fake mailbox, inherited by the MCP subprocess
os.environ.setdefault("GCA_DATA_DIR", tempfile.mkdtemp(prefix="gca_eval_"))

try:
    from dotenv import load_dotenv
    load_dotenv(ROOT / ".env")
except Exception:
    pass

from agent import config  # noqa: E402

config.apply_env()


def require_key() -> None:
    if not config.load_settings()["openrouter_api_key"]:
        sys.exit("OPENROUTER_API_KEY is not set. Copy .env.example to .env and add your key, then re-run.")


def env_list(name: str, default: list[str]) -> list[str]:
    raw = os.getenv(name, "")
    return [m.strip() for m in raw.split(",") if m.strip()] or default


def write_csv(filename: str, rows: list[dict]) -> Path:
    RESULTS.mkdir(parents=True, exist_ok=True)
    path = RESULTS / filename
    fields: list[str] = []
    for r in rows:
        for k in r:
            if k not in fields:
                fields.append(k)
    with open(path, "w", newline="", encoding="utf-8-sig") as f:  # BOM: Excel-friendly
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        w.writerows(rows)
    return path


def shutdown() -> None:
    from agent import tools
    tools.shutdown_client()
