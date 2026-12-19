"""Effective-dated interest rates (T5) and the Day 2 traps."""
from datetime import date

from tests.helpers import D0, D1, D2

OPEN = date(9999, 12, 31)


def _history(con, tariff):
    return [(float(r), f, t) for r, f, t in con.execute(
        "SELECT interest_rate, effective_from, effective_to FROM interest_rate_history "
        "WHERE tariff = ? ORDER BY effective_from", [tariff]).fetchall()]


def test_tariff1_history(real_run):
    """Tariff 1 keeps 1.0% for dates before Day 2 and has 1.1% from Day 2."""
    assert _history(real_run["con"], "1") == [(1.0, D0, D1), (1.1, D2, OPEN)]


def test_tariff6_unchanged(real_run):
    """Trap 2: Day 2 resends tariff 6 at 2.0%; no new version."""
    assert _history(real_run["con"], "6") == [(2.0, D0, OPEN)]


def test_tariff7_new(real_run):
    """Tariff 7 appears on Day 2 at 2.1% (sent twice: one copy quarantined)."""
    assert _history(real_run["con"], "7") == [(2.1, D2, OPEN)]


def test_day1_revisions_and_bad_rate_rejected(real_run):
    """Day 1 sends tariff 2 as 1.15 and as -0.5: the negative one is quarantined."""
    con = real_run["con"]
    assert _history(con, "2") == [(1.1, D0, D0), (1.15, D1, OPEN)]
    assert _history(con, "3") == [(1.2, D0, D0), (1.25, D1, OPEN)]
    assert _history(con, "4") == [(0.5, D0, OPEN)]           # not in the delta: kept
    assert _history(con, "8") == []                          # not_a_rate
