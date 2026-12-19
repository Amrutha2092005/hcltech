"""Reports: no double counting, the brief's cost formula, the 30-day acquisition window."""
from datetime import timedelta

from tests.conftest import one
from tests.helpers import D0, D2, base_day0, cust, sav, write_file


def test_no_double_counting(tmp_path, mini):
    """Trap 12: a joint account counts once in the distribution and once in the cost."""
    f = write_file(tmp_path / "in", D0, base_day0(
        [cust("C1"), cust("C2")], savings=[sav("C1", "SA1"), sav("C2", "SA1")]))
    con = mini(f)
    assert con.execute("SELECT customers, accounts FROM rpt_tariff_product_distribution "
                       "WHERE account_type='savings'").fetchall() == [(2, 1)]
    assert con.execute("SELECT eligible_customers, accounts FROM rpt_preferential_cost_30d "
                       "WHERE report_date=?", [D0]).fetchall() == [(2, 1)]


def test_cost_formula(real_run, settings):
    """balance x (preferential rate - standard rate) / (100 x 365), summed per account per day."""
    con = real_run["con"]
    bal = settings["balance"]["assumed_daily_balance"]
    rows = con.execute("""
        SELECT DISTINCT f.acc_id, rd.interest_rate, ra.interest_rate
        FROM fact_savings_pricing_daily f
        JOIN interest_rate_history rd ON rd.tariff=f.default_tariff AND f.as_of_date BETWEEN rd.effective_from AND rd.effective_to
        JOIN interest_rate_history ra ON ra.tariff=f.applied_tariff AND f.as_of_date BETWEEN ra.effective_from AND ra.effective_to
        WHERE f.as_of_date = ?""", [D2]).fetchall()
    by_hand = sum(bal * (float(a) - float(s)) / (100 * 365) for _, s, a in rows)
    report = float(one(con, "SELECT sum(incremental_cost) FROM rpt_preferential_cost_30d "
                            "WHERE as_of_date=? AND report_date=?", [D2, D2]))
    assert abs(report - by_hand) < 0.01
    assert report >= 0                       # A9: never negative with the floor on


def test_acquisition_window(real_run):
    """30 rows per as-of date; onboarding = earliest open_date (A11); rolling total never falls."""
    con = real_run["con"]
    rows = con.execute("SELECT report_date, new_customers, rolling_total FROM rpt_customer_acquisition_30d "
                       "WHERE as_of_date=? ORDER BY report_date", [D2]).fetchall()
    assert len(rows) == 30 and rows[0][0] == D2 - timedelta(days=29) and rows[-1][0] == D2
    totals = [r[2] for r in rows]
    assert totals == sorted(totals)
    for i in range(1, len(rows)):
        assert rows[i][2] - rows[i - 1][2] == rows[i][1]
    expected_on_d2 = one(con, """
        SELECT count(*) FROM (
            SELECT h.cust_id, min(a.open_date) AS onboard FROM account_holder h
            JOIN dim_account a ON a.acc_id = h.acc_id AND ? BETWEEN a.effective_from AND a.effective_to
            JOIN dim_customer c ON c.cust_id = h.cust_id AND ? BETWEEN c.effective_from AND c.effective_to
            WHERE c.deceased = 'N' GROUP BY h.cust_id) WHERE onboard = ?""", [D2, D2, D2])
    assert rows[-1][1] == expected_on_d2
