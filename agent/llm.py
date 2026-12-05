"""
OpenRouter LLM wrapper.

* API key / model are read from settings at call time (not at import).
* Usage + cost per call: actual cost from OpenRouter's `usage.cost` when present,
  otherwise tokens x price. For free models we also compute the *theoretical*
  cost - what the same tokens would cost at an equivalent paid model's price.
* Pricing comes from OpenRouter's public /models endpoint (cached), with a small
  static fallback.
* Calls are wrapped with LangSmith's @traceable so each LLM call appears in the trace.
"""
from __future__ import annotations

import json
import re
import threading
import time
from typing import Any

import requests

from agent import config

try:  # LangSmith is optional at runtime
    from langsmith import traceable
except Exception:  # pragma: no cover
    def traceable(*_a, **_k):
        def deco(fn):
            return fn
        return deco

OPENROUTER_URL = "https://openrouter.ai/api/v1"

# per-token USD, used only if the live /models list is unavailable
FALLBACK_PRICING = {
    "openai/gpt-4o-mini": {"prompt": 0.15e-6, "completion": 0.60e-6},
    "anthropic/claude-3-haiku": {"prompt": 0.25e-6, "completion": 1.25e-6},
}

_models_cache: dict[str, Any] = {"at": 0.0, "models": []}
_models_lock = threading.Lock()


class LLMError(RuntimeError):
    """Raised with a user-presentable (Hebrew) message."""


# ───────────────────────── models & pricing ─────────────────────────

def _to_float(x) -> float:
    try:
        return float(x)
    except (TypeError, ValueError):
        return 0.0


def get_models(force: bool = False) -> list[dict]:
    """[{id, name, context_length, prompt_price, completion_price, free}] from OpenRouter (cached 1h)."""
    with _models_lock:
        if not force and _models_cache["models"] and time.time() - _models_cache["at"] < 3600:
            return _models_cache["models"]
    try:
        r = requests.get(f"{OPENROUTER_URL}/models", timeout=20)
        r.raise_for_status()
        out = []
        for m in r.json().get("data", []):
            p = m.get("pricing", {}) or {}
            pp, cp = _to_float(p.get("prompt")), _to_float(p.get("completion"))
            out.append({
                "id": m["id"], "name": m.get("name", m["id"]),
                "context_length": m.get("context_length"),
                "prompt_price": pp, "completion_price": cp,
                "free": m["id"].endswith(":free") or (pp == 0 and cp == 0),
            })
        out.sort(key=lambda m: (not m["free"], m["id"]))
        with _models_lock:
            _models_cache.update(at=time.time(), models=out)
        return out
    except Exception:
        with _models_lock:
            if _models_cache["models"]:
                return _models_cache["models"]
        return [{"id": k, "name": k, "context_length": None, "prompt_price": v["prompt"],
                 "completion_price": v["completion"], "free": False} for k, v in FALLBACK_PRICING.items()]


def price_of(model_id: str) -> dict[str, float]:
    for m in get_models():
        if m["id"] == model_id:
            return {"prompt": m["prompt_price"], "completion": m["completion_price"]}
    return FALLBACK_PRICING.get(model_id, {"prompt": 0.0, "completion": 0.0})


def compute_cost(model: str, prompt_tokens: int, completion_tokens: int,
                 reported_cost: float | None = None) -> tuple[float, float]:
    """Return (actual_cost, theoretical_cost) in USD."""
    price = price_of(model)
    computed = prompt_tokens * price["prompt"] + completion_tokens * price["completion"]
    actual = reported_cost if reported_cost is not None else computed
    is_free = price["prompt"] == 0 and price["completion"] == 0
    if is_free:
        eq = price_of(config.load_settings()["equivalent_model"])
        theoretical = prompt_tokens * eq["prompt"] + completion_tokens * eq["completion"]
    else:
        theoretical = actual
    return actual, theoretical


# ───────────────────────── chat ─────────────────────────

def _friendly_http_error(status: int, body: str) -> str:
    detail = ""
    try:
        detail = json.loads(body).get("error", {}).get("message", "")
    except Exception:
        pass
    if status == 401:
        return "מפתח OpenRouter לא תקין או חסר. עדכני אותו במסך ההגדרות."
    if status == 402:
        return "אין מספיק קרדיט ב-OpenRouter עבור המודל שנבחר. בחרי מודל חינמי או טעני קרדיט."
    if status == 404:
        return f"המודל שנבחר לא זמין ב-OpenRouter. בחרי מודל אחר. {detail}".strip()
    if status == 429:
        return "OpenRouter הגביל את קצב הבקשות (בדרך כלל במודלים חינמיים). נסי שוב בעוד רגע או בחרי מודל אחר."
    return f"שגיאה מ-OpenRouter ({status}). {detail}".strip()


@traceable(run_type="llm", name="openrouter_chat")
def _chat_request(messages: list[dict], model: str, max_tokens: int, temperature: float) -> dict:
    key = config.load_settings()["openrouter_api_key"]
    if not key:
        raise LLMError("חסר מפתח OpenRouter. הזיני אותו במסך ההגדרות (אפשר להשיג מפתח חינמי ב-openrouter.ai).")
    payload = {"model": model, "messages": messages, "max_tokens": max_tokens,
               "temperature": temperature, "usage": {"include": True}}
    headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json",
               "X-Title": "Gmail Cleanup Agent"}
    last_error = "שגיאה לא ידועה"
    for attempt in range(3):
        try:
            r = requests.post(f"{OPENROUTER_URL}/chat/completions", json=payload, headers=headers, timeout=90)
        except requests.exceptions.Timeout:
            last_error = "הבקשה ל-OpenRouter חרגה מהזמן. נסי שוב."
        except requests.exceptions.RequestException as e:
            last_error = f"אין חיבור ל-OpenRouter: {e.__class__.__name__}"
        else:
            if r.status_code == 200:
                data = r.json()
                if data.get("error"):
                    last_error = _friendly_http_error(int(data["error"].get("code", 500) or 500), json.dumps(data))
                    if str(data["error"].get("code")) not in ("429", "502", "503"):
                        raise LLMError(last_error)
                elif data.get("choices"):
                    return data
                else:
                    last_error = "OpenRouter החזיר תשובה ריקה."
            else:
                last_error = _friendly_http_error(r.status_code, r.text)
                if r.status_code not in (429, 500, 502, 503):
                    raise LLMError(last_error)
        time.sleep(1.5 * (attempt + 1))
    raise LLMError(last_error)


def call_llm(messages: list[dict], model: str | None = None, max_tokens: int = 800,
             temperature: float = 0.1, step: str = "llm") -> tuple[str, dict]:
    """Call OpenRouter. Returns (text, usage_step) where usage_step is JSON-serialisable."""
    model = model or config.load_settings()["model"]
    start = time.time()
    data = _chat_request(messages, model, max_tokens, temperature)
    latency = time.time() - start
    text = data["choices"][0]["message"].get("content") or ""
    u = data.get("usage", {}) or {}
    pt = int(u.get("prompt_tokens", 0))
    ct = int(u.get("completion_tokens", 0))
    actual, theoretical = compute_cost(model, pt, ct, u.get("cost"))
    return text, {
        "step": step, "model": model,
        "prompt_tokens": pt, "completion_tokens": ct, "total_tokens": pt + ct,
        "cost_actual": round(actual, 8), "cost_theoretical": round(theoretical, 8),
        "latency_s": round(latency, 2),
    }


def extract_json(text: str) -> dict:
    """Pull the first JSON object out of an LLM reply (tolerates code fences / prose)."""
    text = (text or "").strip()
    fenced = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.DOTALL)
    candidate = fenced.group(1) if fenced else None
    if candidate is None:
        start, end = text.find("{"), text.rfind("}")
        candidate = text[start:end + 1] if start != -1 and end > start else text
    return json.loads(candidate)


def totals(steps: list[dict]) -> dict:
    return {
        "prompt_tokens": sum(s.get("prompt_tokens", 0) for s in steps),
        "completion_tokens": sum(s.get("completion_tokens", 0) for s in steps),
        "total_tokens": sum(s.get("total_tokens", 0) for s in steps),
        "cost_actual": round(sum(s.get("cost_actual", 0.0) for s in steps), 8),
        "cost_theoretical": round(sum(s.get("cost_theoretical", 0.0) for s in steps), 8),
        "latency_s": round(sum(s.get("latency_s", 0.0) for s in steps), 2),
    }
