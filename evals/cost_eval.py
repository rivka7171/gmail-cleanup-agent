"""
Eval 2 - Cost analysis.

Runs several common tasks through the real agent on one free and one paid model and
reports, per graph step, tokens x price. For free models the *theoretical* cost (what
the same tokens would cost at an equivalent paid model's price) is shown next to the
actual cost (0).

    python evals/cost_eval.py
    EVAL_FREE_MODEL=... EVAL_PAID_MODEL=... python evals/cost_eval.py

Output: evals/results/cost_eval.csv  (one row per task x model x step, plus a TOTAL row)
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import require_key, shutdown, write_csv  # noqa: E402

from agent import config, runner  # noqa: E402
from agent.llm import totals  # noqa: E402

FREE_MODEL = os.getenv("EVAL_FREE_MODEL", "meta-llama/llama-3.3-70b-instruct:free")
PAID_MODEL = os.getenv("EVAL_PAID_MODEL", "openai/gpt-4o-mini")

TASKS = [
    {"id": "C1", "text": "מחק ניוזלטרים ישנים משנה"},
    {"id": "C2", "text": "העבר לארכיון מיילים קידומיים מלפני חצי שנה"},
    {"id": "C3", "text": "Find emails with attachments larger than 10MB and move them to trash"},
]


def main() -> None:
    require_key()
    equiv = config.load_settings()["equivalent_model"]
    rows = []
    print(f"EVAL 2 - cost | free: {FREE_MODEL} | paid: {PAID_MODEL} | theoretical price basis: {equiv}")
    for task in TASKS:
        for kind, model in (("free", FREE_MODEL), ("paid", PAID_MODEL)):
            out = runner.run_sync({"user_text": task["text"], "criteria": {}, "model": model},
                                  decide=lambda p: {"approved": False})
            final = out["final"] or {}
            steps = final.get("usage", {}).get("steps", [])
            for s in steps:
                rows.append({"task_id": task["id"], "model_type": kind, "model": model, "step": s["step"],
                             "prompt_tokens": s["prompt_tokens"], "completion_tokens": s["completion_tokens"],
                             "total_tokens": s["total_tokens"], "cost_actual_usd": s["cost_actual"],
                             "cost_theoretical_usd": s["cost_theoretical"], "latency_s": s["latency_s"],
                             "status": final.get("status", out["phase"])})
            t = totals(steps)
            rows.append({"task_id": task["id"], "model_type": kind, "model": model, "step": "TOTAL",
                         "prompt_tokens": t["prompt_tokens"], "completion_tokens": t["completion_tokens"],
                         "total_tokens": t["total_tokens"], "cost_actual_usd": t["cost_actual"],
                         "cost_theoretical_usd": t["cost_theoretical"], "latency_s": t["latency_s"],
                         "status": final.get("status", out["phase"])})
            print(f"  {task['id']} [{kind}] tokens={t['total_tokens']} actual=${t['cost_actual']:.6f} "
                  f"theoretical=${t['cost_theoretical']:.6f}")
    path = write_csv("cost_eval.csv", rows)
    print(f"\nSaved {len(rows)} rows to {path}")
    shutdown()


if __name__ == "__main__":
    main()
