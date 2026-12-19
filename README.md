# Relationship-Based Interest Rate Optimization

A replay-safe banking pricing pipeline (bronze → silver → gold on DuckDB). For any customer on any
date it tells the bank which tariff they got, which rule won, which rules lost and why, and what that
preferential rate cost the bank.

Repository: https://github.com/Amrutha2092005/hcltech

## Quick start

```bash
pip install -r requirements.txt
python -m scripts.validate_inputs                       # check the input files
python -m src.orchestration.run_batch --day 0 --reset   # Day 0 full load   (16 Dec 2026)
python -m src.orchestration.run_batch --day 1           # Day 1 delta       (17 Dec 2026)
python -m src.orchestration.run_batch --day 1           # replay Day 1: nothing changes
python -m src.orchestration.run_batch --day 2           # Day 2 delta       (18 Dec 2026)
pytest -v                                               # 33 tests
streamlit run dashboard/app.py                          # dashboard
```

Or everything in one go: `python -m src.orchestration.run_batch --all --reset`.
With Docker: `docker compose up --build`, then open http://localhost:8501.

The input files `my_bank_DDMMYYYYHHMMSS.csv` go in `data/input/`. Each file holds seven sections
(customers, current_accounts, savings_accounts, loan_accounts, products, interest, eligibility),
each with a HEADER line, DATA lines and a TRAILER row count. The business date comes from the file name.

## How it works

```
data/input/my_bank_*.csv
   │
   ▼ bronze      raw copy of every section, all text, + batch_id, source_file, source_line, ingested_at, row_hash
   ▼ silver      validate → quarantine (dq_exceptions) → deduplicate → SCD Type 2
                 dim_customer, dim_account, account_holder, dim_product, interest_rate_history, eligibility_rule
   ▼ resolve     per customer per day: features → matched rules → winner (highest priority with a rate)
                 → fact_customer_tariff_daily (winner + every rejected rule with its reason)
   ▼ gold        fact_savings_pricing_daily, fact_loan_pricing_daily (no-worse-off floor applied)
                 rpt_customer_acquisition_30d, rpt_tariff_product_distribution, rpt_preferential_cost_30d
   ▼ dashboard   Streamlit, or the plain SQL in src/gold/queries.sql
```

The step order is in `src/orchestration/dag.py`. Each step runs in a transaction, is retried on
failure, and is logged to `step_log` and `logs/pipeline.log`. See `docs/RUNBOOK.md`.

## Key results on the real data

| Check | Result |
|---|---|
| C101 (C00101) savings rate | 2.0% on 16 and 17 Dec (R01; R03's tariff 7 has no rate yet), 2.1% on 18 Dec (R03) |
| Tariff 1 | 1.0% until 17 Dec, 1.1% from 18 Dec |
| Tariff 6 resent at 2.0% on Day 2 | no new version |
| Replay of Day 1 | every bronze, silver and gold table identical |
| Rows in = loaded + quarantined | 872 = 866 + 6, 109 = 104 + 5, 109 = 105 + 4 |
| Extra interest on 18 Dec (balance assumed 10,000) | 50.38 per day |

## Decisions

Every open business rule and how we resolved it is in `docs/ASSUMPTIONS.md`. The two main switches
are in `config/settings.yaml`:

```yaml
resolution:
  policy: highest_priority      # or lowest_priority
  no_worse_off_floor: true
```

## Folder structure

```
config/settings.yaml        all settings and policy switches
data/input/                 the my_bank_*.csv files
src/db.py                   every table definition (the shared table formats)
src/bronze/ingest.py        file parsing, trailer check, bronze load
src/silver/                 dq.py, dedupe.py, scd2.py, customers.py, accounts.py, reference.py
src/rates/interest.py       effective-dated interest rates
src/eligibility/            features.py, rules.py, resolve.py
src/gold/                   pricing.py, reports.py, queries.sql
src/orchestration/          dag.py, run_batch.py
dashboard/app.py            Streamlit dashboard
scripts/                    validate_inputs.py, summary.py
tests/                      pytest suite (real data + hand-made golden files)
docs/                       ASSUMPTIONS, DATA_CARD, RUNBOOK, AI_USAGE
.github/workflows/          GitHub Actions: tests + full pipeline on every push
```
