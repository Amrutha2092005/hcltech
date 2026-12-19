"""Gold reports O3, O4, O5. Each run rebuilds the rows for one as_of_date (delete + insert),
so running a batch twice gives the same rows.

O3 customer acquisition (30 days). The source has no onboarding date, so
   onboarding date = earliest open_date across all of the customer's accounts (A11).
   new_savings_customers       = customers whose first savings account opened that day
   new_multi_product_customers = customers who first held 2+ distinct active products that day
   Deceased customers are left out (A5).
O4 tariff and product distribution: distinct customers and distinct accounts per account
   type, product and tariff (applied tariff for savings, product default for current and loan
   accounts). Counting distinct acc_id means a joint account counts once (trap 12).
O5 preferential benefit cost (30 days), the brief's formula:
   cost = daily balance x (annual rate) / (100 x 365), per savings account per day.
   standard = default tariff rate, preferential = applied tariff rate,
   incremental = preferential - standard. Balances are assumed unless a balance file is set (A10).
"""
from datetime import timedelta

from src.config import resolve_path
from src.gold.pricing import active_holdings

ACCOUNTS_KNOWN_SQL = """
SELECT DISTINCT h.cust_id, a.acc_id, a.account_type, a.prod_id, a.open_date, a.close_date
FROM account_holder h
JOIN dim_account a ON a.acc_id = h.acc_id AND ? BETWEEN a.effective_from AND a.effective_to
WHERE h.effective_from <= ?
"""


def acquisition(con, as_of, window, batch_id):
    deceased = {r[0] for r in con.execute(
        "SELECT cust_id FROM dim_customer WHERE ? BETWEEN effective_from AND effective_to AND deceased = 'Y'",
        [as_of]).fetchall()}
    accounts = {}
    for cust, acc, typ, prod, opened, closed in con.execute(ACCOUNTS_KNOWN_SQL, [as_of, as_of]).fetchall():
        if cust not in deceased:
            accounts.setdefault(cust, []).append((acc, typ, prod, opened, closed))

    onboard, first_savings, first_multi = {}, {}, {}
    for cust, accs in accounts.items():
        onboard[cust] = min(a[3] for a in accs)
        sav = [a[3] for a in accs if a[1] == "savings"]
        if sav:
            first_savings[cust] = min(sav)
        for d in sorted({a[3] for a in accs}):
            prods = {a[2] for a in accs if a[3] <= d and (a[4] is None or a[4] > d)}
            if len(prods) >= 2:
                first_multi[cust] = d
                break

    rows = []
    for i in range(window - 1, -1, -1):
        d = as_of - timedelta(days=i)
        rows.append((as_of, d,
                     sum(1 for v in onboard.values() if v == d),
                     sum(1 for v in onboard.values() if v <= d),
                     sum(1 for v in first_savings.values() if v == d),
                     sum(1 for v in first_multi.values() if v == d),
                     batch_id))
    con.execute("DELETE FROM rpt_customer_acquisition_30d WHERE as_of_date = ?", [as_of])
    con.executemany("INSERT INTO rpt_customer_acquisition_30d VALUES (?,?,?,?,?,?,?)", rows)
    return len(rows)


def distribution(con, as_of, batch_id):
    con.execute("DELETE FROM rpt_tariff_product_distribution WHERE as_of_date = ?", [as_of])
    con.execute("CREATE OR REPLACE TEMP TABLE _current_holdings (cust_id VARCHAR, acc_id VARCHAR, prod_id VARCHAR)")
    cur = [(h["cust_id"], h["acc_id"], h["prod_id"]) for h in active_holdings(con, as_of, "current")]
    if cur:
        con.executemany("INSERT INTO _current_holdings VALUES (?,?,?)", cur)
    con.execute("""
        INSERT INTO rpt_tariff_product_distribution
        WITH lines AS (
            SELECT 'savings' AS account_type, prod_id, applied_tariff AS tariff, cust_id, acc_id,
                   applied_tariff <> default_tariff AS preferential
            FROM fact_savings_pricing_daily WHERE as_of_date = $d
            UNION ALL
            SELECT 'loan', prod_id, tariff, cust_id, acc_id, FALSE
            FROM fact_loan_pricing_daily WHERE as_of_date = $d
            UNION ALL
            SELECT 'current', c.prod_id, p.default_tariff, c.cust_id, c.acc_id, FALSE
            FROM _current_holdings c
            JOIN dim_product p ON p.prod_id = c.prod_id AND $d BETWEEN p.effective_from AND p.effective_to
        )
        SELECT $d, account_type, prod_id, tariff,
               count(DISTINCT cust_id), count(DISTINCT acc_id),
               count(DISTINCT CASE WHEN preferential THEN cust_id END), $b
        FROM lines GROUP BY account_type, prod_id, tariff
    """, {"d": as_of, "b": batch_id})
    return con.execute("SELECT count(*) FROM rpt_tariff_product_distribution WHERE as_of_date = ?",
                       [as_of]).fetchone()[0]


def cost(con, as_of, window, settings, batch_id):
    bal = settings["balance"]
    balance_file = bal.get("balance_file")
    if balance_file and resolve_path(balance_file).exists():
        con.execute("CREATE OR REPLACE TEMP TABLE _balances AS SELECT acc_id::VARCHAR acc_id, "
                    "balance_date::DATE balance_date, closing_balance::DECIMAL(18,2) closing_balance "
                    "FROM read_csv_auto(?)", [str(resolve_path(balance_file))])
        source = "balance_file"
    else:
        con.execute("CREATE OR REPLACE TEMP TABLE _balances (acc_id VARCHAR, balance_date DATE, "
                    "closing_balance DECIMAL(18,2))")
        source = "assumed"
    con.execute("DELETE FROM rpt_preferential_cost_30d WHERE as_of_date = ?", [as_of])
    con.execute("""
        INSERT INTO rpt_preferential_cost_30d
        WITH acct AS (   -- one line per savings account per day: a joint account is costed once
            SELECT DISTINCT as_of_date, acc_id, prod_id, default_tariff, applied_tariff
            FROM fact_savings_pricing_daily
            WHERE as_of_date BETWEEN $start AND $d
        ), priced AS (
            SELECT a.*, coalesce(b.closing_balance, $assumed) AS balance,
                   rd.interest_rate AS standard_rate, ra.interest_rate AS applied_rate
            FROM acct a
            LEFT JOIN _balances b ON b.acc_id = a.acc_id AND b.balance_date = a.as_of_date
            JOIN interest_rate_history rd ON rd.tariff = a.default_tariff
                 AND a.as_of_date BETWEEN rd.effective_from AND rd.effective_to
            JOIN interest_rate_history ra ON ra.tariff = a.applied_tariff
                 AND a.as_of_date BETWEEN ra.effective_from AND ra.effective_to
        ), agg AS (
            SELECT as_of_date, applied_tariff, prod_id, count(*) AS accounts,
                   round(sum(balance * standard_rate / 36500), 4) AS standard_cost,
                   round(sum(balance * applied_rate / 36500), 4) AS preferential_cost,
                   round(sum(balance * (applied_rate - standard_rate) / 36500), 4) AS incremental_cost
            FROM priced GROUP BY ALL
        ), cust AS (
            SELECT p.as_of_date, p.applied_tariff, p.prod_id, count(DISTINCT f.cust_id) AS customers
            FROM priced p JOIN fact_savings_pricing_daily f
                 ON f.as_of_date = p.as_of_date AND f.acc_id = p.acc_id
            GROUP BY ALL
        )
        SELECT $d, as_of_date, applied_tariff, prod_id, customers, accounts, $source,
               standard_cost, preferential_cost, incremental_cost, $b
        FROM agg JOIN cust USING (as_of_date, applied_tariff, prod_id)
    """, {"d": as_of, "start": as_of - timedelta(days=window - 1),
          "assumed": float(bal["assumed_daily_balance"]), "source": source, "b": batch_id})
    return con.execute("SELECT count(*) FROM rpt_preferential_cost_30d WHERE as_of_date = ?",
                       [as_of]).fetchone()[0]


def run(batch, as_of=None):
    as_of = as_of or batch.business_date
    window = batch.settings["reports"]["window_days"]
    return (acquisition(batch.con, as_of, window, batch.batch_id),
            distribution(batch.con, as_of, batch.batch_id),
            cost(batch.con, as_of, window, batch.settings, batch.batch_id))
