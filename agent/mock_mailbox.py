"""
In-memory fake Gmail mailbox, used by the evals and tests (GCA_MOCK=1).

It implements the same backend interface as the real Gmail wrapper and a small
interpreter for the subset of Gmail search syntax that agent.criteria emits, so
the real graph and the real MCP server can be exercised without a Google account.
"""
from __future__ import annotations

import re
import threading
import time
from email.utils import formatdate
from typing import Any

DAY = 86400


def _mail(i, sender, subject, age_days, size_kb, labels, *, attachment=False,
          unsub=False, files=None, now=None):
    ts = (now or time.time()) - age_days * DAY
    return {
        "id": f"m{i:04d}",
        "thread_id": f"t{i:04d}",
        "from": sender,
        "subject": subject,
        "date": formatdate(ts, localtime=False),
        "internal_ts": ts,
        "size_bytes": int(size_kb * 1024),
        "labels": list(labels),
        "has_attachment": attachment,
        "list_unsubscribe": unsub,
        "attachment_names": files or [],
        "snippet": subject,
    }


def build_fixture(now: float | None = None) -> list[dict]:
    now = now or time.time()
    mails: list[dict] = []
    n = 0

    def add(*a, **k):
        nonlocal n
        n += 1
        mails.append(_mail(n, *a, now=now, **k))

    # Old newsletters (good deletion targets)
    for k in range(12):
        add("Medium Daily Digest <digest@medium.com>", f"Your daily digest #{k}", 400 + k * 20, 45,
            ["INBOX", "CATEGORY_UPDATES"], unsub=True)
    for k in range(8):
        add("Substack <no-reply@substack.com>", f"New post from a writer you follow {k}", 200 + k * 30, 60,
            ["INBOX", "CATEGORY_UPDATES", "UNREAD"], unsub=True)
    # Promotions
    for k in range(15):
        add("Amazon Deals <promo@amazon.com>", f"Deal of the day: save {10 + k}%", 60 + k * 40, 80,
            ["INBOX", "CATEGORY_PROMOTIONS"], unsub=True)
    for k in range(10):
        add("Fashion Shop <sale@shop.example>", f"50% OFF TODAY ONLY! #{k}", 90 + k * 50, 120,
            ["INBOX", "CATEGORY_PROMOTIONS", "UNREAD"], unsub=True)
    # Social
    for k in range(10):
        add("LinkedIn <notifications@linkedin.com>", f"You appeared in {k + 3} searches", 120 + k * 25, 30,
            ["INBOX", "CATEGORY_SOCIAL"], unsub=True)
    # Personal - must be flagged as risky
    for k in range(5):
        add("Dana Levi <friend@gmail.com>", f"Dinner on Thursday? {k}", 100 + k * 90, 12, ["INBOX"])
    for k in range(3):
        add("Mom <mom@gmail.com>", f"Family photos {k}", 150 + k * 60, 12_000, ["INBOX"],
            attachment=True, files=[f"photos{k}.zip"])
    # Work - two starred (must never match)
    for k in range(6):
        labels = ["INBOX", "STARRED"] if k < 2 else ["INBOX"]
        add("Boss <boss@company.com>", f"Q{k + 1} review notes", 80 + k * 70, 25, labels)
    add("HR <hr@company.com>", "Benefits enrollment confirmation", 300, 15, ["INBOX", "IMPORTANT"])
    # Financial / receipts - risky
    for k in range(4):
        add("Bank <billing@bank.example>", f"חשבונית מס מספר {1000 + k}", 200 + k * 60, 40, ["INBOX"],
            attachment=True, files=[f"invoice{k}.pdf"])
    add("Stripe <receipts@stripe.com>", "Your receipt from ACME", 95, 18, ["INBOX"])
    # Large attachments
    for k in range(5):
        add("Cloud Backup <backup@cloud.example>", f"Backup archive part {k}", 250 + k * 40, 20_000 + k * 3000,
            ["INBOX"], attachment=True, files=[f"backup{k}.zip"], unsub=False)
    # Recent newsletters (younger than the 30-day safety floor)
    for k in range(5):
        add("Medium Daily Digest <digest@medium.com>", f"This week's digest {k}", 2 + k * 4, 45,
            ["INBOX", "CATEGORY_UPDATES", "UNREAD"], unsub=True)
    # Sent mail
    for k in range(3):
        add("Me <me@example.com>", f"Re: project update {k}", 400 + k * 10, 10, ["SENT"])
    return mails


# ───────────────────────── query interpreter ─────────────────────────

def _tokenize(query: str) -> list[str]:
    tokens, buf, depth, in_q = [], "", 0, False
    for ch in query:
        if ch == '"':
            in_q = not in_q
            buf += ch
        elif ch == "{" and not in_q:
            depth += 1
            buf += ch
        elif ch == "}" and not in_q:
            depth -= 1
            buf += ch
        elif ch.isspace() and not in_q and depth == 0:
            if buf:
                tokens.append(buf)
                buf = ""
        else:
            buf += ch
    if buf:
        tokens.append(buf)
    return tokens


def _unquote(v: str) -> str:
    return v[1:-1] if len(v) >= 2 and v[0] == v[-1] == '"' else v


_AGE = re.compile(r"^(\d+)([dmy])$")


def _match_atom(mail: dict, atom: str, now: float) -> bool:
    if ":" not in atom:
        word = _unquote(atom).lower()
        hay = f"{mail['subject']} {mail['snippet']} {mail['from']}".lower()
        return word in hay
    key, _, val = atom.partition(":")
    val = _unquote(val)
    low = val.lower()
    labels = set(mail["labels"])
    if key == "in":
        if low == "anywhere":
            return not ({"SPAM", "TRASH"} & labels)
        mapping = {"inbox": "INBOX", "sent": "SENT", "drafts": "DRAFT", "spam": "SPAM", "trash": "TRASH"}
        return mapping.get(low, low.upper()) in labels
    if key == "from":
        if low == "me":
            return "me@example.com" in mail["from"].lower()
        return low in mail["from"].lower()
    if key == "subject":
        return low in mail["subject"].lower()
    if key == "older_than":
        m = _AGE.match(low)
        if not m:
            return False
        days = int(m.group(1)) * {"d": 1, "m": 30, "y": 365}[m.group(2)]
        return mail["internal_ts"] <= now - days * DAY
    if key in ("after", "before"):
        try:
            y, mo, d = (int(x) for x in low.split("/"))
            ts = time.mktime((y, mo, d, 0, 0, 0, 0, 0, -1))
        except Exception:
            return False
        return mail["internal_ts"] >= ts if key == "after" else mail["internal_ts"] < ts
    if key == "larger":
        return mail["size_bytes"] > int(low)
    if key == "smaller":
        return mail["size_bytes"] < int(low)
    if key == "category":
        return f"CATEGORY_{low.upper()}" in labels
    if key == "is":
        if low == "read":
            return "UNREAD" not in labels
        if low == "unread":
            return "UNREAD" in labels
        if low == "starred":
            return "STARRED" in labels
        if low == "important":
            return "IMPORTANT" in labels
        return False
    if key == "has":
        return mail["has_attachment"] if low == "attachment" else False
    if key == "filename":
        return any(f.lower().endswith(low) or low in f.lower() for f in mail["attachment_names"])
    if key == "label":
        return low.replace("-", " ") in {l.lower() for l in labels} or low.upper() in labels
    return False


def _match_term(mail: dict, term: str, now: float) -> bool:
    neg = term.startswith("-")
    if neg:
        term = term[1:]
    if term.startswith("{") and term.endswith("}"):
        result = any(_match_atom(mail, t, now) for t in _tokenize(term[1:-1]))
    elif term.lower() == "unsubscribe":
        result = mail["list_unsubscribe"] or "unsubscribe" in mail["snippet"].lower()
    else:
        result = _match_atom(mail, term, now)
    return (not result) if neg else result


def matches(mail: dict, query: str, now: float | None = None) -> bool:
    now = now or time.time()
    return all(_match_term(mail, t, now) for t in _tokenize(query))


# ───────────────────────── backend ─────────────────────────

class MockBackend:
    """Same interface as agent.gmail_core.RealBackend, backed by memory."""

    def __init__(self, mails: list[dict] | None = None):
        self._mails = {m["id"]: m for m in (mails or build_fixture())}
        self._lock = threading.RLock()
        self._connected = True

    # --- account ---
    def status(self) -> dict[str, Any]:
        return {"connected": self._connected, "has_credentials": True,
                "email": "demo@example.com", "mock": True}

    def connect(self) -> dict[str, Any]:
        self._connected = True
        return self.status()

    def disconnect(self) -> dict[str, Any]:
        self._connected = False
        return self.status()

    def get_profile(self) -> dict[str, Any]:
        return {"email": "demo@example.com", "messages_total": len(self._mails),
                "threads_total": len(self._mails)}

    # --- messages ---
    def list_messages(self, query: str, max_results: int = 500, page_token: str | None = None) -> dict:
        with self._lock:
            hits = [m for m in sorted(self._mails.values(), key=lambda m: m["internal_ts"])
                    if matches(m, query)]
        start = int(page_token) if page_token else 0
        page = hits[start:start + max_results]
        nxt = str(start + max_results) if start + max_results < len(hits) else None
        return {"emails": [self._public(m) for m in page],
                "next_page_token": nxt, "total_estimate": len(hits)}

    @staticmethod
    def _public(m: dict) -> dict:
        return {k: m[k] for k in ("id", "thread_id", "from", "subject", "date", "size_bytes",
                                  "labels", "snippet", "list_unsubscribe")}

    def _apply(self, ids, fn) -> dict:
        ok, failed = [], []
        with self._lock:
            for i in ids:
                m = self._mails.get(i)
                if not m:
                    failed.append({"id": i, "error": "not found"})
                    continue
                fn(m)
                ok.append(i)
        return {"ok": ok, "failed": failed}

    def trash(self, ids):
        def f(m):
            m["labels"] = [l for l in m["labels"] if l != "INBOX"] + ["TRASH"]
        return self._apply(ids, f)

    def untrash(self, ids):
        def f(m):
            m["labels"] = [l for l in m["labels"] if l != "TRASH"] + ["INBOX"]
        return self._apply(ids, f)

    def archive(self, ids):
        return self._apply(ids, lambda m: m.__setitem__("labels", [l for l in m["labels"] if l != "INBOX"]))

    def unarchive(self, ids):
        return self._apply(ids, lambda m: m["labels"].append("INBOX") if "INBOX" not in m["labels"] else None)

    def label(self, ids, name):
        return self._apply(ids, lambda m: m["labels"].append(name) if name not in m["labels"] else None)

    def unlabel(self, ids, name):
        return self._apply(ids, lambda m: m.__setitem__("labels", [l for l in m["labels"] if l != name]))
