"""The brief's Section 8 scenarios, end to end on the real files."""
import pytest

from src.orchestration import dag, run_batch
from tests.conftest import one
from tests.helpers import D0, D1, D2, base_day0, cust, sav, write_file


def test_day0_loads_all(real_run):
    con = real_run["con"]
    assert one(con, "SELECT count(*) FROM batch_audit WHERE status='SUCCESS'") == 3
    for d in (D0, D1, D2):
        for t in ("fact_customer_tariff_daily", "fact_savings_pricing_daily", "fact_loan_pricing_daily",
                  "rpt_customer_acquisition_30d", "rpt_tariff_product_distribution", "rpt_preferential_cost_30d"):
            assert one(con, f"SELECT count(*) FROM {t} WHERE as_of_date=?", [d]) > 0, (t, d)


def test_replay_day1_changes_nothing(real_run):
    """T7: running Day 1 a second time leaves every bronze, silver and gold table identical."""
    before, after = real_run["before_replay"], real_run["after_replay"]
    changed = [t for t in before if before[t] != after[t]]
    assert changed == []


def test_c101_point_in_time(real_run):
    """T8: C101 (C00101 in the files) keeps the Day 1 rate after Day 2 is loaded."""
    con = real_run["con"]
    rate = lambda d: float(one(con, "SELECT effective_rate FROM fact_savings_pricing_daily "
                                    "WHERE cust_id='C00101' AND as_of_date=?", [d]))
    assert rate(D1) == 2.0     # R01 married -> tariff 6 (tariff 7 had no rate yet)
    assert rate(D2) == 2.1     # R03 over 60 -> tariff 7, new on Day 2
    # and the Day 1 rate from the effective-dated history matches
    assert float(one(con, "SELECT interest_rate FROM interest_rate_history WHERE tariff='6' "
                          "AND ? BETWEEN effective_from AND effective_to", [D1])) == 2.0


def test_closure_recalculates(real_run):
    """C00010 closes every account on Day 1: tariff changes from that date only."""
    con = real_run["con"]
    d0 = con.execute("SELECT winning_rule, batch_id FROM fact_customer_tariff_daily "
                     "WHERE cust_id='C00010' AND as_of_date=?", [D0]).fetchone()
    assert d0 == ("R04", real_run["files"][0].stem)      # the Day 0 answer is untouched
    assert one(con, "SELECT winning_rule FROM fact_customer_tariff_daily "
                    "WHERE cust_id='C00010' AND as_of_date=?", [D1]) == "DEFAULT"
    assert one(con, "SELECT count(*) FROM fact_savings_pricing_daily WHERE cust_id='C00010' "
                    "AND as_of_date=?", [D1]) == 0


def test_out_of_order_refused(real_run, settings):
    with pytest.raises(run_batch.BatchFailed):
        run_batch.run_file(real_run["con"], real_run["files"][0], settings)


def test_failed_step_is_retried(tmp_path, mini, monkeypatch):
    """A step that fails once is rolled back, retried, and the batch still succeeds."""
    calls = {"n": 0}
    real_fn, deps = dag.STEPS["gold_reports"]

    def flaky(batch):
        calls["n"] += 1
        if calls["n"] == 1:
            raise RuntimeError("simulated failure")
        return real_fn(batch)

    monkeypatch.setitem(dag.STEPS, "gold_reports", (flaky, deps))
    f = write_file(tmp_path / "in", D0, base_day0([cust("C1")], savings=[sav("C1", "SA1")]))
    con = mini(f)
    log = con.execute("SELECT attempt, status FROM step_log WHERE step='gold_reports' ORDER BY attempt").fetchall()
    assert log == [(1, "FAILED"), (2, "SUCCESS")]
    assert one(con, "SELECT status FROM batch_audit") == "SUCCESS"


def test_step_that_keeps_failing_stops_the_batch(tmp_path, mini, monkeypatch):
    def broken(batch):
        raise RuntimeError("always fails")

    monkeypatch.setitem(dag.STEPS, "gold_pricing", (broken, dag.STEPS["gold_pricing"][1]))
    f = write_file(tmp_path / "in", D0, base_day0([cust("C1")], savings=[sav("C1", "SA1")]))
    with pytest.raises(run_batch.BatchFailed):
        mini(f)
