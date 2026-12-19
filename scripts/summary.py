"""Print a short markdown summary of the warehouse (used by GitHub Actions and the demo).

    python -m scripts.summary
"""
import duckdb

from src.config import load_settings, resolve_path


def main():
    con = duckdb.connect(str(resolve_path(load_settings()["warehouse_path"])), read_only=True)
    print("## Batches\n\n| batch | date | status | rows in | loaded | quarantined |\n|---|---|---|---|---|---|")
    for r in con.execute("SELECT batch_id, business_date, status, rows_in, rows_loaded, rows_quarantined "
                         "FROM batch_audit ORDER BY business_date").fetchall():
        print("| " + " | ".join(str(x) for x in r) + " |")
    print("\n## C101 (C00101) savings rate, point in time\n\n| date | tariff | rate | winning rule |\n|---|---|---|---|")
    for r in con.execute("SELECT as_of_date, applied_tariff, effective_rate, winning_rule FROM "
                         "fact_savings_pricing_daily WHERE cust_id='C00101' ORDER BY 1").fetchall():
        print("| " + " | ".join(str(x) for x in r) + " |")
    print("\n## Preferential cost per day (assumed balances)\n\n| date | accounts | incremental cost |\n|---|---|---|")
    for r in con.execute("SELECT report_date, sum(accounts), sum(incremental_cost) FROM rpt_preferential_cost_30d "
                         "WHERE as_of_date = (SELECT max(as_of_date) FROM rpt_preferential_cost_30d) "
                         "GROUP BY 1 ORDER BY 1").fetchall():
        print("| " + " | ".join(str(x) for x in r) + " |")
    con.close()


if __name__ == "__main__":
    main()
