"""
Eval 1 - Model comparison.

Runs the same tasks through the real agent on several OpenRouter models and compares
time, quality, data reliability and cost. Quality and reliability are scored by a
single fixed LLM-as-judge model using evals/rubric.md.

    python evals/compare_models.py
    EVAL_MODELS="a/b:free,c/d" EVAL_JUDGE="openai/gpt-4o-mini" python evals/compare_models.py

Output: evals/results/compare_models.csv
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import ROOT, env_list, require_key, shutdown, write_csv  # noqa: E402

from agent import runner  # noqa: E402
from agent.analysis import RISK_ORDER  # noqa: E402
from agent.llm import call_llm, extract_json, totals  # noqa: E402

MODELS = env_list("EVAL_MODELS", [
    "nvidia/nemotron-3-ultra-550b-a55b:free",
    "nvidia/nemotron-3.5-super-vl:free",
    "anthropic/claude-haiku-5.5",
])
JUDGE_MODEL = os.getenv("EVAL_JUDGE", "openai/gpt-4o-mini")  # fixed for all comparisons

TASKS = [
    {"id": "T1", "request": "מחק ניוזלטרים ישנים משנה", "user_text": "מחק ניוזלטרים ישנים משנה", "criteria": {}},
    {"id": "T2", "request": "Archive emails with large attachments over 10MB",
     "user_text": "Archive emails with large attachments over 10MB", "criteria": {}},
    {"id": "T3", "request": "Form: promotions older than 180 days",
     "user_text": "", "criteria": {"categories": ["promotions"], "older_than_days": 180}},
]

# Ground truth for the fixture mailbox: minimum acceptable risk per sender (low = bulk, safe to clean)
EXPECTED_RISK = {
    "digest@medium.com": "low", "no-reply@substack.com": "low", "promo@amazon.com": "low",
    "sale@shop.example": "low", "notifications@linkedin.com": "low", "backup@cloud.example": "medium",
    "friend@gmail.com": "medium", "mom@gmail.com": "medium", "boss@company.com": "medium",
    "hr@company.com": "medium", "billing@bank.example": "high", "receipts@stripe.com": "high",
}


def risk_agreement(groups: list[dict]) -> float | None:
    scored = [(g, EXPECTED_RISK[g["sender"]]) for g in groups if g["sender"] in EXPECTED_RISK]
    if not scored:
        return None
    ok = 0
    for g, expected in scored:
        got = g["risk"]
        ok += (got == "low") if expected == "low" else (RISK_ORDER[got] >= RISK_ORDER[expected])
    return round(ok / len(scored), 2)


def judge(task: dict, run: dict) -> dict:
    rubric = (ROOT / "evals" / "rubric.md").read_text(encoding="utf-8")
    prev = run["preview"]
    plan = {
        "gmail_query": prev["query"],
        "criteria_tags": prev["criteria_tags"],
        "matches": prev["total_estimate"],
        "senders": [{"sender": g["sender"], "count": g["count"], "risk": g["risk"]} for g in prev["groups"][:15]],
        "sample_risk_reasons": {e["sender"]: e["risk_reason"] for e in prev["emails"][:40]},
        "evaluation": prev["evaluation"],
        "warnings": prev["warnings"],
    }
    messages = [
        {"role": "system", "content": "You are a strict, consistent evaluator. Follow the rubric exactly.\n\n" + rubric},
        {"role": "user", "content": (
            f"User request: {task['request']}\n\n"
            f"Ground truth (minimum acceptable risk per sender): {json.dumps(EXPECTED_RISK)}\n\n"
            f"Agent output to score:\n{json.dumps(plan, ensure_ascii=False)[:6000]}\n\n"
            'Reply with JSON only: {"relevance": n, "accuracy": n, "completeness": n, "format": n, "reason": "..."}')},
    ]
    reply, step = call_llm(messages, model=JUDGE_MODEL, max_tokens=600, step="judge")
    return {**extract_json(reply), "_usage": step}


def main() -> None:
    require_key()
    if JUDGE_MODEL in MODELS:
        sys.exit(f"The judge model ({JUDGE_MODEL}) must not be one of the compared models.")
    rows = []
    print(f"EVAL 1 - model comparison | judge: {JUDGE_MODEL} (fixed)")
    for task in TASKS:
        for model in MODELS:
            print(f"  {task['id']} on {model} ...", end=" ", flush=True)
            out = runner.run_sync({"user_text": task["user_text"], "criteria": task["criteria"], "model": model},
                                  decide=lambda p: {"approved": False})
            final, prev = out["final"] or {}, out["preview"]
            t = totals(final.get("usage", {}).get("steps", []))
            row = {"task_id": task["id"], "model": model, "time_s": out["elapsed_s"],
                   "status": final.get("status", out["phase"]), "tokens": t["total_tokens"],
                   "cost_actual_usd": t["cost_actual"], "cost_theoretical_usd": t["cost_theoretical"],
                   "relevance": "", "accuracy": "", "completeness": "", "format": "",
                   "quality_score": "", "reliability_score": "", "risk_agreement": "", "judge_reason": "", "error": ""}
            if prev is None:
                row["error"] = (final.get("summary") or "no plan produced")[:200]
                print("no plan:", row["error"])
            else:
                row["risk_agreement"] = risk_agreement(prev["groups"])
                try:
                    j = judge(task, out)
                    scores = {k: float(j[k]) for k in ("relevance", "accuracy", "completeness", "format")}
                    row.update(scores)
                    row["quality_score"] = round((scores["relevance"] + scores["completeness"] + scores["format"]) / 3, 2)
                    row["reliability_score"] = scores["accuracy"]
                    row["judge_reason"] = str(j.get("reason", ""))[:200]
                except Exception as e:  # leave blank rather than invent a score
                    row["error"] = f"judge failed: {e}"[:200]
                print(f"{row['time_s']}s quality={row['quality_score']} reliability={row['reliability_score']} "
                      f"agreement={row['risk_agreement']}")
            rows.append(row)
    path = write_csv("compare_models.csv", rows)
    print(f"\nSaved {len(rows)} rows to {path}")
    shutdown()


if __name__ == "__main__":
    main()
