import pytest

from agent.criteria import Criteria, build_query, validate, tags
from agent.mock_mailbox import build_fixture, matches


def test_safety_rules_always_in_query():
    q = build_query(Criteria(senders_include=["a.com"]))
    for rule in ("-is:starred", "-is:important", "-in:sent", "-in:drafts", "-in:trash", "-from:me", "older_than:30d"):
        assert rule in q


def test_protected_senders_are_excluded():
    q = build_query(Criteria(senders_include=["a.com"]), ["boss@company.com", "mom@gmail.com"])
    assert "-from:boss@company.com" in q and "-from:mom@gmail.com" in q


def test_age_floor_cannot_be_lowered():
    c = Criteria(senders_include=["a.com"], older_than_days=3)
    assert "older_than:30d" in build_query(c)
    _, warnings = validate(c)
    assert any("30" in w for w in warnings)


def test_age_above_floor_is_used():
    assert "older_than:365d" in build_query(Criteria(older_than_days=365))


def test_empty_criteria_is_rejected():
    errors, _ = validate(Criteria())
    assert errors  # would otherwise target the whole inbox


def test_floor_alone_is_not_a_criterion():
    assert not Criteria(min_age_days=60).has_user_criteria()


def test_size_and_multi_values():
    q = build_query(Criteria(senders_include=["a.com", "b.com"], larger_mb=10, categories=["promotions", "social"]))
    assert "{from:a.com from:b.com}" in q
    assert f"larger:{10 * 1024 * 1024}" in q
    assert "{category:promotions category:social}" in q


def test_quotes_and_spaces_are_sanitised():
    q = build_query(Criteria(subject_words=['big "sale" now'], labels_include=["My Label"]))
    assert 'subject:"big sale now"' in q
    assert "label:My-Label" in q


def test_list_from_comma_string_and_bad_category_dropped():
    c = Criteria(senders_include="a.com, b.com", categories=["promotions", "nonsense"])
    assert c.senders_include == ["a.com", "b.com"] and c.categories == ["promotions"]


def test_conflicting_sizes_rejected():
    errors, _ = validate(Criteria(larger_mb=10, smaller_mb=5))
    assert errors


def test_tags_mention_age_floor():
    assert any("30" in t for t in tags(Criteria(senders_include=["a.com"])))


# --- the mock mailbox's query interpreter honours what build_query emits ---

def _hits(c: Criteria, protected=None):
    q = build_query(c, protected)
    return [m for m in build_fixture() if matches(m, q)]


def test_young_mail_never_matches():
    assert all(m["internal_ts"] for m in _hits(Criteria(senders_include=["medium.com"])))
    assert len(_hits(Criteria(senders_include=["medium.com"]))) == 12  # 5 recent ones excluded


def test_starred_and_sent_never_match():
    hits = _hits(Criteria(senders_include=["company.com", "example.com"]))
    assert not any("STARRED" in m["labels"] or "SENT" in m["labels"] for m in hits)


def test_protected_sender_never_matches():
    hits = _hits(Criteria(categories=["promotions"]), ["promo@amazon.com"])
    assert hits and not any("promo@amazon.com" in m["from"] for m in hits)


def test_size_filter():
    hits = _hits(Criteria(larger_mb=10))
    assert hits and all(m["size_bytes"] > 10 * 1024 * 1024 for m in hits)
