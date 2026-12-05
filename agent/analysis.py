"""
Deterministic helpers for enriching fetched messages: sender parsing, "why it
matched" chips, a rule-based risk heuristic and grouping by sender.
The LLM adds a second opinion on risk (see nodes.analyze_node) but these rules
always apply, so the result never depends on the model behaving.
"""
from __future__ import annotations

import re
import time
from email.utils import parseaddr, parsedate_to_datetime
from typing import Iterable

from agent.criteria import CATEGORY_HE

RISK_ORDER = {"low": 0, "medium": 1, "high": 2}
RISK_HE = {"low": "נמוך", "medium": "בינוני", "high": "גבוה"}

PERSONAL_DOMAINS = {
    "gmail.com", "googlemail.com", "outlook.com", "hotmail.com", "live.com", "yahoo.com",
    "icloud.com", "walla.co.il", "walla.com", "protonmail.com", "proton.me", "012.net.il",
}

HIGH_RISK_SUBJECT = re.compile(
    r"invoice|receipt|payment|\bbill\b|contract|agreement|\btax\b|bank|password|verification|"
    r"security|ticket|boarding|reservation|passport|visa|insurance|salary|payslip|"
    r"חשבונית|קבלה|תשלום|חוזה|הסכם|\bמס\b|בנק|סיסמה|אימות|כרטיס|טיסה|הזמנה|ביטוח|תלוש|משכנתא|אישור",
    re.IGNORECASE,
)

_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def sanitize(text: str, max_len: int = 100) -> str:
    """Make untrusted email text safe to embed in an LLM prompt (as data)."""
    text = _CONTROL.sub("", str(text or "")).replace("\n", " ").replace("\r", " ")
    text = text.replace("<", "‹").replace(">", "›")  # cannot close our <untrusted> wrappers
    return text[:max_len]


def parse_sender(from_header: str) -> tuple[str, str, str]:
    name, addr = parseaddr(from_header or "")
    addr = (addr or from_header or "").strip().lower()
    domain = addr.split("@", 1)[1] if "@" in addr else ""
    return (name or addr), addr, domain


def category_of(labels: Iterable[str]) -> str | None:
    for l in labels:
        if l.startswith("CATEGORY_"):
            return l[len("CATEGORY_"):].lower()
    return None


def age_text(date_header: str) -> str:
    try:
        ts = parsedate_to_datetime(date_header).timestamp()
    except Exception:
        return ""
    days = max(0, int((time.time() - ts) // 86400))
    if days >= 365:
        years = days // 365
        return f"לפני {years} שנים" if years > 1 else "לפני שנה"
    if days >= 30:
        return f"לפני {days // 30} חודשים"
    return f"לפני {days} ימים"


def size_text(n: int) -> str:
    if n >= 1024 * 1024:
        return f"{n / 1024 / 1024:.1f}MB"
    return f"{max(1, n // 1024)}KB"


def heuristic_risk(email: dict) -> tuple[str, str]:
    """Rule-based (risk, reason_he). Conservative: anything personal/financial is not 'low'."""
    subject = email.get("subject", "")
    _, _, domain = parse_sender(email.get("from", ""))
    if HIGH_RISK_SUBJECT.search(subject):
        return "high", "נראה כמו מסמך כספי/משפטי/אישור"
    if domain in PERSONAL_DOMAINS and not email.get("list_unsubscribe"):
        return "medium", "נראה כמייל אישי מאדם"
    if email.get("size_bytes", 0) > 5 * 1024 * 1024:
        return "medium", "מייל גדול - ייתכן שמכיל קובץ חשוב"
    return "low", "הודעה אוטומטית / תפוצה"


def max_risk(a: str, b: str) -> str:
    return a if RISK_ORDER.get(a, 0) >= RISK_ORDER.get(b, 0) else b


def enrich(emails: list[dict]) -> list[dict]:
    """Add sender/domain/category/why/heuristic risk to each message (returns new dicts)."""
    out = []
    for e in emails:
        name, addr, domain = parse_sender(e.get("from", ""))
        cat = category_of(e.get("labels", []))
        risk, reason = heuristic_risk(e)
        why = []
        if cat in CATEGORY_HE:
            why.append(CATEGORY_HE[cat])
        a = age_text(e.get("date", ""))
        if a:
            why.append(a)
        if e.get("size_bytes", 0) >= 1024 * 1024:
            why.append(size_text(e["size_bytes"]))
        if e.get("list_unsubscribe"):
            why.append("ניוזלטר")
        out.append({**e, "sender_name": name, "sender": addr, "domain": domain,
                    "category": cat, "why": why, "risk": risk, "risk_reason": reason})
    return out


def group_by_sender(emails: list[dict]) -> list[dict]:
    groups: dict[str, dict] = {}
    for e in emails:
        g = groups.setdefault(e["sender"], {"sender": e["sender"], "name": e.get("sender_name", e["sender"]),
                                            "count": 0, "size_bytes": 0, "risk": "low", "subjects": []})
        g["count"] += 1
        g["size_bytes"] += e.get("size_bytes", 0)
        g["risk"] = max_risk(g["risk"], e.get("risk", "low"))
        if len(g["subjects"]) < 3:
            g["subjects"].append(e.get("subject", ""))
    return sorted(groups.values(), key=lambda g: (-g["count"], g["sender"]))
