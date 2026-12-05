import io
import json

import pytest
from fastapi.testclient import TestClient

from agent import config as cfg
from agent.api import app

client = TestClient(app)


def wait_event(run_id, wanted):
    """Read the SSE stream until an event type in `wanted` arrives."""
    with client.stream("GET", f"/api/runs/{run_id}/events") as r:
        assert r.headers["content-type"].startswith("text/event-stream")
        etype = None
        for line in r.iter_lines():
            if line.startswith("event:"):
                etype = line.split(":", 1)[1].strip()
            elif line.startswith("data:") and etype in wanted:
                return etype, json.loads(line.split(":", 1)[1])
    raise AssertionError("stream ended")


def test_foreign_host_and_origin_rejected():
    assert client.get("/api/health", headers={"host": "evil.com"}).status_code == 403
    assert client.get("/api/health", headers={"origin": "https://evil.com"}).status_code == 403
    assert client.get("/api/health").status_code == 200


def test_settings_never_return_secrets():
    client.put("/api/settings", json={"openrouter_api_key": "sk-secret", "min_age_days": 45})
    s = client.get("/api/settings").json()
    assert s["openrouter_api_key"] == "" and s["openrouter_api_key_set"] is True
    assert s["min_age_days"] == 45
    assert "sk-secret" not in json.dumps(s)
    client.put("/api/settings", json={"openrouter_api_key": "", "min_age_days": 30})  # blank keeps the key
    assert client.get("/api/settings").json()["openrouter_api_key_set"] is True


def test_query_preview():
    r = client.post("/api/query", json={"criteria": {"senders_include": ["a.com"], "larger_mb": 5}}).json()
    assert "from:a.com" in r["query"] and "-is:starred" in r["query"] and not r["errors"]
    assert client.post("/api/query", json={"criteria": {}}).json()["errors"]


def test_credentials_validation():
    bad = client.post("/api/credentials", files={"file": ("c.json", b'{"x": 1}')})
    assert bad.status_code == 400
    ok = client.post("/api/credentials", files={"file": ("c.json", b'{"installed": {"client_id": "x"}}')})
    assert ok.status_code == 200


def test_mcp_panel_info():
    info = client.get("/api/mcp").json()["servers"][0]
    assert info["running"] and info["connected"] and len(info["tools"]) >= 8


def test_full_run_over_http_with_sse():
    run_id = client.post("/api/runs", json={"criteria": {"senders_include": ["substack.com"]}}).json()["run_id"]
    etype, data = wait_event(run_id, {"awaiting_approval", "run_error"})
    assert etype == "awaiting_approval"
    prev = data["preview"]
    assert prev["query"].startswith("in:inbox") and prev["emails"] and prev["groups"]
    ids = [e["id"] for e in prev["emails"]][:2]

    bad = client.post(f"/api/runs/{run_id}/resume", json={"approved": True, "selected_ids": ["nope"]})
    assert bad.status_code == 400

    ok = client.post(f"/api/runs/{run_id}/resume", json={"approved": True, "selected_ids": ids, "confirm_count": 2})
    assert ok.status_code == 200
    etype, data = wait_event(run_id, {"done", "run_error"})
    assert etype == "done" and data["result"]["succeeded"] == 2
    assert data["usage"]["totals"]["total_tokens"] > 0

    assert "done" in client.get(f"/api/runs/{run_id}/report.csv").text
    assert client.post(f"/api/runs/{run_id}/undo").json()["restored"] == 2


def test_load_more_without_more_pages():
    run_id = client.post("/api/runs", json={"criteria": {"senders_include": ["linkedin.com"]}}).json()["run_id"]
    wait_event(run_id, {"awaiting_approval"})
    assert client.post(f"/api/runs/{run_id}/more").json()["has_more"] is False
    client.post(f"/api/runs/{run_id}/resume", json={"approved": False})


def test_protected_and_profiles_files():
    r = client.post("/api/protected/import", files={"file": ("p.csv", "sender\nAlice@x.com\nbob@y.com\n".encode())})
    assert r.json()["imported"] == 2 and "alice@x.com" in r.json()["senders"]
    r = client.post("/api/protected/import", files={"file": ("p.json", json.dumps({"senders": ["c@z.com"]}).encode())})
    assert "c@z.com" in r.json()["senders"]
    assert "c@z.com" in client.get("/api/protected/export").json()["senders"]

    assert client.put("/api/profiles", json={"name": "news", "criteria": {"newsletter_only": True}}).status_code == 200
    assert client.put("/api/profiles", json={"name": "bad", "criteria": {"larger_mb": -5}}).status_code == 400
    assert "news" in client.get("/api/profiles/export").json()
    assert "news" not in client.delete("/api/profiles/news").json()["profiles"]


def test_unknown_run_is_404():
    assert client.post("/api/runs/zzz/resume", json={"approved": False}).status_code == 404
