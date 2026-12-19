-- The five reports as plain SQL (use these if the dashboard is not available).
-- Open the warehouse:   duckdb warehouse.duckdb      (or python: duckdb.connect('warehouse.duckdb'))
-- Change the date in each query as needed. Dates in the data: 2026-12-16, 2026-12-17, 2026-12-18.

-- O1 Daily savings pricing
SELECT as_of_date, cust_id, acc_id, prod_id, default_tariff, applied_tariff, effective_rate, winning_rule
FROM fact_savings_pricing_daily
WHERE as_of_date = DATE '2026-12-18'
ORDER BY cust_id, acc_id;

-- O2 Daily loan interest (loan policy: always the product default tariff, decision A7)
SELECT as_of_date, cust_id, acc_id, prod_id, tariff, effective_rate
FROM fact_loan_pricing_daily
WHERE as_of_date = DATE '2026-12-18'
ORDER BY cust_id, acc_id;

-- O3 Customer acquisition, last 30 days (onboarding date = earliest open_date, decision A11)
SELECT report_date, new_customers, rolling_total, new_savings_customers, new_multi_product_customers
FROM rpt_customer_acquisition_30d
WHERE as_of_date = DATE '2026-12-18'
ORDER BY report_date;

-- O4 Tariff and product distribution (distinct counts: a joint account counts once)
SELECT account_type, prod_id, tariff, customers, accounts, preferential_customers
FROM rpt_tariff_product_distribution
WHERE as_of_date = DATE '2026-12-18'
ORDER BY account_type, prod_id, tariff;

-- O4 totals: number of preferential customers on the day
SELECT count(DISTINCT cust_id) AS preferential_customers
FROM fact_savings_pricing_daily
WHERE as_of_date = DATE '2026-12-18' AND applied_tariff <> default_tariff;

-- O5 Preferential benefit cost, last 30 days (balance = ASSUMED unless a balance file is set)
SELECT report_date, tariff, prod_id, eligible_customers, accounts, balance_source,
       standard_cost, preferential_cost, incremental_cost
FROM rpt_preferential_cost_30d
WHERE as_of_date = DATE '2026-12-18'
ORDER BY report_date, tariff, prod_id;

-- Point-in-time: C101 (C00101 in the files) savings rate on Day 1, still correct after Day 2
SELECT as_of_date, acc_id, applied_tariff, effective_rate, winning_rule
FROM fact_savings_pricing_daily
WHERE cust_id = 'C00101'
ORDER BY as_of_date;

-- Why did a customer get their tariff? (winner and every rejected rule with its reason)
SELECT as_of_date, applied_tariff, winning_rule, rejected_rules, floor_applied
FROM fact_customer_tariff_daily
WHERE cust_id = 'C00101'
ORDER BY as_of_date;

-- Rate on any date (effective-dated history)
SELECT tariff, interest_rate, effective_from, effective_to
FROM interest_rate_history
WHERE DATE '2026-12-17' BETWEEN effective_from AND effective_to
ORDER BY tariff;

-- Quarantined rows with their reasons
SELECT business_date, section, source_line, record_key, check_name, reason
FROM dq_exceptions ORDER BY business_date, section, source_line;
