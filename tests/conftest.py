import json
import os
import sys
import tempfile
from pathlib import Path

# Must be set before anything imports agent.* (and inherited by the MCP subprocess)
os.environ["GCA_MOCK"] = "1"
os.environ["GCA_DATA_DIR"] = tempfile.mkdtemp(prefix="gca_tests_")
os.environ.pop("OPENROUTER_API_KEY", None)
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pytest

from agent import llm


def _fake_chat(messages, model, max_tokens, temperature):
    system = messages[0]["content"]
    user = messages[-1]["content"]
    if "input classifier" in system:
        out = {"in_scope": "pizza" not in user.lower(), "injection": False, "reason": "test"}
    elif "Convert the user's" in system:
        out = {"older_than_days": 365, "newsletter_only": True}
    elif "bulk-removing" in system:
        senders = []
        for line in user.splitlines():
            if line.startswith("sender="):
                s = line.split()[0][len("sender="):]
                senders.append({"sender": s, "risk": "low", "reason": "אוטומטי"})
        out = {"senders": senders}
    elif "Score the cleanup plan" in system:
        out = {"score": 4, "reason": "בטוח"}
    else:
        out = {}
    return {"choices": [{"message": {"content": json.dumps(out)}}],
            "usage": {"prompt_tokens": 100, "completion_tokens": 20, "cost": 0.0}}


@pytest.fixture(autouse=True)
def fake_llm(monkeypatch):
    monkeypatch.setattr(llm, "_chat_request", _fake_chat)
    monkeypatch.setattr(llm, "get_models", lambda force=False: [
        {"id": "free/model:free", "name": "free", "context_length": 8000, "prompt_price": 0.0,
         "completion_price": 0.0, "free": True},
        {"id": "openai/gpt-4o-mini", "name": "mini", "context_length": 128000, "prompt_price": 1.5e-7,
         "completion_price": 6e-7, "free": False},
    ])
    yield


@pytest.fixture(scope="session", autouse=True)
def _shutdown_mcp():
    yield
    from agent import tools
    tools.shutdown_client()
