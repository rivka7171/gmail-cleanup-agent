"""
Deletion criteria -> Gmail search query.

The query is built deterministically from a structured form. The LLM may help
*fill* the form from free text, but it never decides which messages match.
Hard safety rules (starred/important/sent/drafts, protected senders, minimum
age) are always appended to the query and cannot be switched off.
"""
from __future__ import annotations

import re
from typing import Literal, Optional

from pydantic import BaseModel, Field, field_validator

CATEGORIES = ("promotions", "social", "updates", "forums")
CATEGORY_HE = {
    "promotions": "קידומי מכירות",
    "social": "חברתי",
    "updates": "עדכונים",
    "forums": "פורומים",
}


def _clean_list(values) -> list[str]:
    out: list[str] = []
    for v in values or []:
        v = str(v).replace('"', "").replace("\n", " ").strip()
        if v and v not in out:
            out.append(v)
    return out


class Criteria(BaseModel):
    # who
    senders_include: list[str] = Field(default_factory=list)
    senders_exclude: list[str] = Field(default_factory=list)
    # content
    subject_words: list[str] = Field(default_factory=list)
    body_words: list[str] = Field(default_factory=list)
    exclude_words: list[str] = Field(default_factory=list)
    # age
    older_than_days: Optional[int] = Field(default=None, ge=1)
    after: Optional[str] = None   # YYYY/MM/DD
    before: Optional[str] = None  # YYYY/MM/DD
    # size
    larger_mb: Optional[float] = Field(default=None, gt=0)
    smaller_mb: Optional[float] = Field(default=None, gt=0)
    # flags
    categories: list[str] = Field(default_factory=list)
    read_state: Literal["any", "read", "unread"] = "any"
    attachment: Literal["any", "yes", "no"] = "any"
    attachment_types: list[str] = Field(default_factory=list)
    labels_include: list[str] = Field(default_factory=list)
    labels_exclude: list[str] = Field(default_factory=list)
    newsletter_only: bool = False
    location: Literal["inbox", "anywhere"] = "inbox"
    # what to do
    action: Literal["trash", "archive", "label"] = "trash"
    label_name: str = "Cleanup"
    # safety floor (days); never removable, only adjustable (>= 1)
    min_age_days: int = Field(default=30, ge=1)

    @field_validator(
        "senders_include", "senders_exclude", "subject_words", "body_words",
        "exclude_words", "attachment_types", "labels_include", "labels_exclude",
        mode="before",
    )
    @classmethod
    def _lists(cls, v):
        if isinstance(v, str):
            v = re.split(r"[,\n;]", v)
        return _clean_list(v)

    @field_validator("categories", mode="before")
    @classmethod
    def _categories(cls, v):
        if isinstance(v, str):
            v = re.split(r"[,\n;]", v)
        cleaned = [str(c).strip().lower() for c in (v or [])]
        return [c for c in dict.fromkeys(cleaned) if c in CATEGORIES]

    @field_validator("after", "before", mode="before")
    @classmethod
    def _dates(cls, v):
        if not v:
            return None
        v = str(v).strip().replace("-", "/")
        if not re.fullmatch(r"\d{4}/\d{1,2}/\d{1,2}", v):
            raise ValueError("date must be YYYY-MM-DD")
        return v

    @field_validator("label_name", mode="before")
    @classmethod
    def _label(cls, v):
        v = re.sub(r"[\"\\\n]", "", str(v or "")).strip()
        return v or "Cleanup"

    # ------------------------------------------------------------------

    def effective_min_age(self) -> int:
        """Age floor applied to the query: the larger of user age and safety floor."""
        return max(self.older_than_days or 0, self.min_age_days)

    def has_user_criteria(self) -> bool:
        """True if the user set at least one real restriction (not just the safety floor)."""
        return any([
            self.senders_include, self.subject_words, self.body_words,
            self.older_than_days, self.after, self.before,
            self.larger_mb, self.smaller_mb, self.categories,
            self.read_state != "any", self.attachment != "any",
            self.attachment_types, self.labels_include, self.newsletter_only,
        ])


def _q(value: str) -> str:
    return f'"{value}"' if re.search(r"\s", value) else value


def _label_token(name: str) -> str:
    # Gmail search replaces spaces in label names with hyphens
    return re.sub(r"\s+", "-", name.strip())


def _any_of(prefix: str, values: list[str], transform=_q) -> str:
    if not values:
        return ""
    terms = [f"{prefix}{transform(v)}" for v in values]
    return terms[0] if len(terms) == 1 else "{" + " ".join(terms) + "}"


def build_query(c: Criteria, protected: list[str] | None = None) -> str:
    """Translate criteria into a Gmail search string (with all safety rules)."""
    parts: list[str] = []

    parts.append("in:anywhere" if c.location == "anywhere" else "in:inbox")

    parts.append(_any_of("from:", c.senders_include))
    for s in c.senders_exclude:
        parts.append(f"-from:{_q(s)}")
    for w in c.subject_words:
        parts.append(f"subject:{_q(w)}")
    for w in c.body_words:
        parts.append(_q(w))
    for w in c.exclude_words:
        parts.append(f"-{_q(w)}")

    parts.append(f"older_than:{c.effective_min_age()}d")
    if c.after:
        parts.append(f"after:{c.after}")
    if c.before:
        parts.append(f"before:{c.before}")

    if c.larger_mb:
        parts.append(f"larger:{int(c.larger_mb * 1024 * 1024)}")
    if c.smaller_mb:
        parts.append(f"smaller:{int(c.smaller_mb * 1024 * 1024)}")

    parts.append(_any_of("category:", c.categories))
    if c.read_state == "read":
        parts.append("is:read")
    elif c.read_state == "unread":
        parts.append("is:unread")

    if c.attachment == "yes" or c.attachment_types:
        parts.append("has:attachment")
    elif c.attachment == "no":
        parts.append("-has:attachment")
    parts.append(_any_of("filename:", [t.lstrip(".") for t in c.attachment_types]))

    parts.append(_any_of("label:", c.labels_include, _label_token))
    for lbl in c.labels_exclude:
        parts.append(f"-label:{_label_token(lbl)}")
    if c.newsletter_only:
        parts.append("unsubscribe")

    # ── hard safety rules: always present ──
    parts += ["-is:starred", "-is:important", "-in:sent", "-in:drafts",
              "-in:spam", "-in:trash", "-from:me"]
    for s in dict.fromkeys(protected or []):
        parts.append(f"-from:{_q(s)}")

    return " ".join(p for p in parts if p)


def validate(c: Criteria, protected: list[str] | None = None) -> tuple[list[str], list[str]]:
    """Return (errors, warnings). Errors block the run; warnings are shown to the user."""
    errors: list[str] = []
    warnings: list[str] = []

    if not c.has_user_criteria():
        errors.append("יש להגדיר לפחות קריטריון אחד (שולח, גיל, גודל, קטגוריה...) - אחרת הפעולה הייתה חלה על כל התיבה.")
    if c.older_than_days and c.older_than_days < c.min_age_days:
        warnings.append(f"הגיל שביקשת ({c.older_than_days} ימים) קטן מרצפת הבטיחות - יוחל גיל מינימלי של {c.min_age_days} ימים.")
    if c.larger_mb and c.smaller_mb and c.larger_mb >= c.smaller_mb:
        errors.append("הגודל המינימלי חייב להיות קטן מהגודל המקסימלי.")
    if c.after and c.before and c.after >= c.before:
        errors.append("תאריך ההתחלה חייב להיות לפני תאריך הסיום.")
    prot = {p.lower() for p in (protected or [])}
    clash = [s for s in c.senders_include if s.lower() in prot]
    if clash:
        warnings.append("שולחים ברשימת ההגנה לא ייכללו בתוצאות: " + ", ".join(clash))
    if c.action == "label" and not c.label_name:
        errors.append("יש לבחור שם תווית.")
    return errors, warnings


def tags(c: Criteria) -> list[str]:
    """Human-readable (Hebrew) chips describing why messages matched."""
    t: list[str] = []
    if c.senders_include:
        t.append("שולח: " + ", ".join(c.senders_include[:3]))
    if c.subject_words:
        t.append("נושא: " + ", ".join(c.subject_words[:3]))
    if c.body_words:
        t.append("טקסט: " + ", ".join(c.body_words[:3]))
    t.append(f"ישן מ-{c.effective_min_age()} ימים")
    if c.after or c.before:
        t.append(f"תאריך {c.after or '…'} עד {c.before or '…'}")
    if c.larger_mb:
        t.append(f"גדול מ-{c.larger_mb:g}MB")
    if c.smaller_mb:
        t.append(f"קטן מ-{c.smaller_mb:g}MB")
    for cat in c.categories:
        t.append(CATEGORY_HE.get(cat, cat))
    if c.read_state != "any":
        t.append("נקרא" if c.read_state == "read" else "לא נקרא")
    if c.attachment == "yes" or c.attachment_types:
        t.append("עם קובץ מצורף" + (f" ({', '.join(c.attachment_types)})" if c.attachment_types else ""))
    if c.attachment == "no":
        t.append("בלי קובץ מצורף")
    if c.labels_include:
        t.append("תווית: " + ", ".join(c.labels_include))
    if c.newsletter_only:
        t.append("ניוזלטר (משוער)")
    return t
