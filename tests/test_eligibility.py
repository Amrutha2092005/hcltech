"""Tariff resolution: missing-rate fallback, age 61, ties, joint holders, deceased, one winner."""
import json

from src.eligibility.resolve import order_rules, resolve_customer
from tests.conftest import one
from tests.helpers import D0, D1, D2, base_day0, cust, sav, write_file


def _decision(con, cust_id, d):
    t, w, rej = con.execute("SELECT applied_tariff, winning_rule, rejected_rules FROM fact_customer_tariff_daily "
                            "WHERE cust_id=? AND as_of_date=?", [cust_id, d]).fetchone()
    return t, w, json.loads(rej)


def test_missing_rate_fallback(real_run):
    """Trap 1: C00101 (75, married) matches R03 -> tariff 7, which has no rate before Day 2."""
    con = real_run["con"]
    for d in (D0, D1):
        t, w, rej = _decision(con, "C00101", d)
        assert (t, w) == ("6", "R01")
        assert {"rule": "R03", "tariff": "7", "reason": "MISSING_RATE"} in rej
    assert _decision(con, "C00101", D2)[:2] == ("7", "R03")


def test_turns_61(tmp_path, mini):
    """Trap 6: the customer turns 61 on Day 1 with no change to their record."""
    day0 = write_file(tmp_path / "in", D0, base_day0([cust("C1", dob="1965-12-17", married="N")],
                                                     savings=[sav("C1", "SA1")]))
    day1 = write_file(tmp_path / "in", D1, {"interest": [["4", "0.5"]]})
    con = mini(day0, day1)
    assert _decision(con, "C1", D0)[1] == "R02"        # aged 60
    assert _decision(con, "C1", D1)[:2] == ("7", "R03")  # 61 today


def test_tie_break():
    """Trap 11: equal priority -> the lower rule_id wins, every time."""
    rules = [("R09", "married = Y", "6", 20), ("R05", "married = Y", "3", 20)]
    f = {"married": "Y", "deceased": "N", "active_accounts": 1}
    assert resolve_customer(f, rules, {"6": 2.0, "3": 1.2}, "highest_priority")[1] == "R05"


def test_policy_switch():
    rules = [("R01", "x", "6", 20), ("R02", "x", "1", 10), ("R03", "x", "7", 30)]
    assert [r[0] for r in order_rules(rules, "highest_priority")] == ["R03", "R01", "R02"]
    assert [r[0] for r in order_rules(rules, "lowest_priority")] == ["R02", "R01", "R03"]


def test_joint_holder(tmp_path, mini):
    """Trap 5: one acc_id with two customers -> both are joint holders; the account pays the
    best tariff among its holders."""
    f = write_file(tmp_path / "in", D0, base_day0(
        [cust("C1", married="Y"), cust("C2", married="N")],
        savings=[sav("C1", "SA1"), sav("C2", "SA1")]))
    con = mini(f)
    from src.eligibility.features import build
    feats = build(con, D0)
    assert feats["C1"]["is_joint_holder"] and feats["C2"]["is_joint_holder"]
    rates = con.execute("SELECT DISTINCT applied_tariff, effective_rate FROM fact_savings_pricing_daily "
                        "WHERE acc_id='SA1'").fetchall()
    assert [(t, float(r)) for t, r in rates] == [("6", 2.0)]


def test_deceased_default(real_run):
    """A5: C00011 is deceased from Day 1: no preferential tariff, savings priced at default."""
    con = real_run["con"]
    assert _decision(con, "C00011", D1)[1] == "DECEASED"
    for applied, default in con.execute("SELECT applied_tariff, default_tariff FROM fact_savings_pricing_daily "
                                        "WHERE cust_id='C00011' AND as_of_date >= ?", [D1]).fetchall():
        assert applied == default


def test_no_accounts_default(real_run):
    """C00010 closed everything on Day 1: rules still match but nothing is applied."""
    t, w, rej = _decision(real_run["con"], "C00010", D1)
    assert (t, w) == (None, "DEFAULT")
    assert all(r["reason"] == "NO_ACTIVE_ACCOUNTS" for r in rej)


def test_one_winner_per_day(real_run):
    """T6: exactly one decision per customer per day, for every customer known that day."""
    con = real_run["con"]
    assert one(con, "SELECT count(*) FROM (SELECT as_of_date, cust_id FROM fact_customer_tariff_daily "
                    "GROUP BY ALL HAVING count(*) > 1)") == 0
    for d in (D0, D1, D2):
        known = one(con, "SELECT count(*) FROM dim_customer WHERE ? BETWEEN effective_from AND effective_to", [d])
        assert one(con, "SELECT count(*) FROM fact_customer_tariff_daily WHERE as_of_date=?", [d]) == known


def test_no_worse_off_floor(real_run):
    """A9: no savings account is ever priced below its product default rate."""
    con = real_run["con"]
    worse = one(con, """
        SELECT count(*) FROM fact_savings_pricing_daily f
        JOIN interest_rate_history r ON r.tariff = f.default_tariff
             AND f.as_of_date BETWEEN r.effective_from AND r.effective_to
        WHERE f.effective_rate < r.interest_rate""")
    assert worse == 0
    # unmarried customers on Plus/Premium savings match R02 (1.0%) but keep their default
    assert one(con, "SELECT count(*) FROM fact_savings_pricing_daily WHERE winning_rule='FLOOR'") > 0
