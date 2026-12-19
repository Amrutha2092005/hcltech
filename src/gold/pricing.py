"""Gold pricing: one row per account holder per as-of date.

Savings (output O1): the customer's resolved tariff is applied only if its rate beats the
product's default rate on that day (no-worse-off floor, A9). A joint account can pay only one
rate, so it gets the best tariff among its holders (A3); every holder's row shows that rate.
Loans (output O2): always the product default tariff (A7). "Preferential" would raise a
borrower's rate, so loans are not repriced; holding a loan still counts for the rules.
If even the default tariff has no rate, the account-day is sent to dq_exceptions (A4).
"""
from datetime import datetime

from src.rates.interest import rates_on

ACTIVE_HOLDINGS_SQL = """
SELECT h.cust_id, a.acc_id, a.account_type, a.prod_id, p.default_tariff
FROM account_holder h
JOIN dim_account a ON a.acc_id = h.acc_id
JOIN dim_product p ON p.prod_id = a.prod_id
WHERE $d BETWEEN h.effective_from AND h.effective_to
  AND $d BETWEEN a.effective_from AND a.effective_to
  AND $d BETWEEN p.effective_from AND p.effective_to
  AND a.open_date <= $d AND (a.close_date IS NULL OR a.close_date > $d)
ORDER BY a.acc_id, h.cust_id
"""


def active_holdings(con, as_of, account_type=None):
    rows = con.execute(ACTIVE_HOLDINGS_SQL, {"d": as_of}).fetchall()
    keys = ["cust_id", "acc_id", "account_type", "prod_id", "default_tariff"]
    out = [dict(zip(keys, r)) for r in rows]
    return [r for r in out if account_type is None or r["account_type"] == account_type]


def run(batch, as_of=None):
    con, s = batch.con, batch.settings
    as_of = as_of or batch.business_date
    floor = s["resolution"]["no_worse_off_floor"]
    rates = rates_on(con, as_of)
    decision = {c: (t, w) for c, t, w in con.execute(
        "SELECT cust_id, applied_tariff, winning_rule FROM fact_customer_tariff_daily WHERE as_of_date = ?",
        [as_of]).fetchall()}

    for t in ("fact_savings_pricing_daily", "fact_loan_pricing_daily"):
        con.execute(f"DELETE FROM {t} WHERE as_of_date = ?", [as_of])
    con.execute("DELETE FROM dq_exceptions WHERE section = 'pricing' AND business_date = ?", [as_of])
    con.execute("UPDATE fact_customer_tariff_daily SET floor_applied = FALSE WHERE as_of_date = ?", [as_of])

    problems = []

    # ---- savings
    savings = active_holdings(con, as_of, "savings")
    by_acc = {}
    for h in savings:
        by_acc.setdefault(h["acc_id"], []).append(h)
    savings_rows, floored = [], set()
    for acc_id, holders in by_acc.items():
        default = holders[0]["default_tariff"]
        if default not in rates:
            problems.append((acc_id, holders[0]["cust_id"], f"default tariff {default} has no rate on {as_of}"))
            continue
        # best preferential tariff among the holders (joint accounts)
        best = None
        for h in holders:
            t, rule = decision.get(h["cust_id"], (None, "DEFAULT"))
            if t is not None and t in rates and (best is None or rates[t] > rates[best[0]]):
                best = (t, rule, h["cust_id"])
        applied, rule = default, "DEFAULT"
        if all(decision.get(h["cust_id"], (None, ""))[1] == "DECEASED" for h in holders):
            rule = "DECEASED"
        if best is not None:
            if best[0] == default or not floor or rates[best[0]] > rates[default]:
                applied, rule = best[0], best[1]
            else:   # the rule would not beat the default: keep the default (no-worse-off floor)
                rule = "FLOOR"
                floored.update(h["cust_id"] for h in holders if decision.get(h["cust_id"], (None,))[0] is not None)
        for h in holders:
            savings_rows.append((as_of, h["cust_id"], acc_id, h["prod_id"], default, applied,
                                 rates[applied], rule, batch.batch_id))
    if savings_rows:
        con.executemany("INSERT INTO fact_savings_pricing_daily VALUES (?,?,?,?,?,?,?,?,?)", savings_rows)
    for cust_id in floored:
        con.execute("UPDATE fact_customer_tariff_daily SET floor_applied = TRUE WHERE as_of_date=? AND cust_id=?",
                    [as_of, cust_id])

    # ---- loans
    loan_rows = []
    for h in active_holdings(con, as_of, "loan"):
        t = h["default_tariff"]
        if t not in rates:
            problems.append((h["acc_id"], h["cust_id"], f"loan default tariff {t} has no rate on {as_of}"))
            continue
        loan_rows.append((as_of, h["cust_id"], h["acc_id"], h["prod_id"], t, rates[t], batch.batch_id))
    if loan_rows:
        con.executemany("INSERT INTO fact_loan_pricing_daily VALUES (?,?,?,?,?,?,?)", loan_rows)

    if problems:
        now = datetime.now()
        con.executemany(
            "INSERT INTO dq_exceptions VALUES (?,?,?,?,?,?,?,?,?,?)",
            [(batch.batch_id, as_of, batch.source_file, None, "pricing", acc, "MISSING_DEFAULT_RATE",
              f"{reason} (customer {cust}); account-day not priced", None, now) for acc, cust, reason in problems])
    return len(savings_rows), len(loan_rows)
