"""Streamlit dashboard: the five reports, an as-of date picker and a customer lookup.

    streamlit run dashboard/app.py

It only reads the warehouse. Run the pipeline first.
"""
import json
import sys
from pathlib import Path

import duckdb
import pandas as pd
import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from src.config import load_settings, resolve_path  # noqa: E402

st.set_page_config(page_title="Relationship pricing", layout="wide")
settings = load_settings()
db_path = resolve_path(settings["warehouse_path"])

if not db_path.exists():
    st.error(f"No warehouse at {db_path}. Run: python -m src.orchestration.run_batch --all --reset")
    st.stop()


def q(sql, params=()):
    con = duckdb.connect(str(db_path), read_only=True)
    try:
        return con.execute(sql, list(params)).df()
    finally:
        con.close()


dates = q("SELECT DISTINCT as_of_date FROM fact_customer_tariff_daily ORDER BY 1")["as_of_date"].tolist()
if not dates:
    st.warning("The warehouse has no results yet. Run a batch first.")
    st.stop()

st.title("Relationship-based interest rate pricing")
as_of = st.sidebar.selectbox("As-of date", dates, index=len(dates) - 1,
                             format_func=lambda d: pd.Timestamp(d).strftime("%d %b %Y"))
st.sidebar.caption(f"Policy: {settings['resolution']['policy']}, "
                   f"no-worse-off floor: {settings['resolution']['no_worse_off_floor']}")

audit = q("SELECT batch_id, business_date, status, rows_in, rows_loaded, rows_quarantined FROM batch_audit "
          "ORDER BY business_date")
c1, c2, c3, c4 = st.columns(4)
day = q("SELECT count(*) n, count(*) FILTER (WHERE applied_tariff IS NOT NULL) pref "
        "FROM fact_customer_tariff_daily WHERE as_of_date = ?", [as_of]).iloc[0]
c1.metric("Customers", int(day["n"]))
c2.metric("With a preferential tariff", int(day["pref"]))
c3.metric("Savings accounts priced", int(q("SELECT count(DISTINCT acc_id) n FROM fact_savings_pricing_daily "
                                           "WHERE as_of_date=?", [as_of]).iloc[0]["n"]))
inc = q("SELECT coalesce(sum(incremental_cost),0) c FROM rpt_preferential_cost_30d "
        "WHERE as_of_date=? AND report_date=?", [as_of, as_of]).iloc[0]["c"]
c4.metric("Extra interest today (assumed balances)", f"{float(inc):,.2f}")

tabs = st.tabs(["Customer lookup", "O1 Savings pricing", "O2 Loan interest", "O3 Acquisition",
                "O4 Distribution", "O5 Preferential cost", "Data quality", "Batches"])

with tabs[0]:
    cust = st.text_input("Customer id", "C00101").strip()
    if cust:
        hist = q("SELECT as_of_date, applied_tariff, winning_rule, rejected_rules, floor_applied "
                 "FROM fact_customer_tariff_daily WHERE cust_id = ? ORDER BY as_of_date", [cust])
        if hist.empty:
            st.info("No such customer.")
        else:
            prof = q("SELECT cust_nm, dob, married, deceased, profession FROM dim_customer "
                     "WHERE cust_id=? AND ? BETWEEN effective_from AND effective_to", [cust, as_of])
            st.write(f"**Customer on {as_of}**")
            st.dataframe(prof, hide_index=True)
            st.write("**Tariff decision per day** (winner and every rejected rule with its reason)")
            hist["rejected_rules"] = hist["rejected_rules"].map(
                lambda s: ", ".join(f"{r['rule']}: {r['reason']}" for r in json.loads(s)) or "-")
            st.dataframe(hist, hide_index=True, width="stretch")
            st.write("**Savings rate per day** (point in time)")
            st.dataframe(q("SELECT as_of_date, acc_id, prod_id, default_tariff, applied_tariff, effective_rate, "
                           "winning_rule FROM fact_savings_pricing_daily WHERE cust_id=? ORDER BY 1,2", [cust]),
                         hide_index=True, width="stretch")
            st.write("**Loans per day**")
            st.dataframe(q("SELECT as_of_date, acc_id, prod_id, tariff, effective_rate FROM fact_loan_pricing_daily "
                           "WHERE cust_id=? ORDER BY 1,2", [cust]), hide_index=True, width="stretch")

with tabs[1]:
    st.dataframe(q("SELECT * EXCLUDE (batch_id) FROM fact_savings_pricing_daily WHERE as_of_date=? ORDER BY cust_id",
                   [as_of]), hide_index=True, width="stretch")
with tabs[2]:
    st.caption("Loan policy: loans are always priced at their product default tariff (decision A7).")
    st.dataframe(q("SELECT * EXCLUDE (batch_id) FROM fact_loan_pricing_daily WHERE as_of_date=? ORDER BY cust_id",
                   [as_of]), hide_index=True, width="stretch")
with tabs[3]:
    st.caption("Onboarding date = earliest open_date across the customer's accounts (A11).")
    acq = q("SELECT report_date, new_customers, rolling_total, new_savings_customers, new_multi_product_customers "
            "FROM rpt_customer_acquisition_30d WHERE as_of_date=? ORDER BY report_date", [as_of])
    st.line_chart(acq.set_index("report_date")[["new_customers", "new_savings_customers",
                                                "new_multi_product_customers"]])
    st.dataframe(acq, hide_index=True, width="stretch")
with tabs[4]:
    st.caption("Distinct customers and distinct accounts: a joint account counts once.")
    st.dataframe(q("SELECT account_type, prod_id, tariff, customers, accounts, preferential_customers "
                   "FROM rpt_tariff_product_distribution WHERE as_of_date=? ORDER BY 1,2,3", [as_of]),
                 hide_index=True, width="stretch")
with tabs[5]:
    st.caption(f"cost = balance x rate / (100 x 365). Balance: "
               f"{settings['balance']['assumed_daily_balance']:,} per savings account (ASSUMED, A10).")
    cost = q("SELECT report_date, tariff, prod_id, eligible_customers, accounts, balance_source, standard_cost, "
             "preferential_cost, incremental_cost FROM rpt_preferential_cost_30d WHERE as_of_date=? ORDER BY 1,2,3",
             [as_of])
    st.bar_chart(cost.groupby("report_date")["incremental_cost"].sum().astype(float))
    st.dataframe(cost, hide_index=True, width="stretch")
with tabs[6]:
    st.dataframe(q("SELECT business_date, section, source_line, record_key, check_name, reason FROM dq_exceptions "
                   "ORDER BY 1,2,3"), hide_index=True, width="stretch")
with tabs[7]:
    st.dataframe(audit, hide_index=True, width="stretch")
