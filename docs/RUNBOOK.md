# Runbook

## Normal run
```bash
python -m scripts.validate_inputs
python -m src.orchestration.run_batch --day 0 --reset   # first time only (--reset drops all tables)
python -m src.orchestration.run_batch --day 1
python -m src.orchestration.run_batch --day 2
```
`--day N` is the N-th file in date order in `data/input/`. `--file path` runs one file. `--all` runs every file in order.

## Step order (src/orchestration/dag.py)
bronze_ingest → silver_products → silver_interest, silver_eligibility, silver_customers → silver_accounts
→ resolve_tariffs → gold_pricing → gold_reports

## Monitoring
- `batch_audit`: one row per batch: status RUNNING / SUCCESS / FAILED, rows in, loaded, quarantined, trailer counts.
- `step_log`: one row per step attempt, with status, result and error message.
- `logs/pipeline.log`: the same, as text.
- `dq_exceptions`: every quarantined row and warning with its reason.

## When a step fails
1. Each step runs in a transaction. A failure is rolled back, so nothing is half-written.
2. The step is retried `orchestration.max_retries` times (default 2), waiting `retry_wait_seconds`.
3. If it still fails, the batch is marked FAILED and the command exits with code 1. Later steps do not run.
4. Read the error: `SELECT * FROM step_log WHERE status='FAILED' ORDER BY finished_at DESC` or `logs/pipeline.log`.
5. Fix the cause, then either re-run the batch (safe, every step is idempotent) or resume from the
   failed step: `python -m src.orchestration.run_batch --day N --resume`.

A broken file (unknown section, wrong column count, trailer mismatch) fails in bronze before anything is loaded.

## Replay
Running the latest batch again is safe: bronze is reused, SCD2 finds identical hashes and writes nothing,
gold rows for that date are rebuilt identically. Proven by `test_replay_day1_changes_nothing`.

## Late or out-of-order files
Batches must run in business-date order. Running an older batch after a newer one is refused. To apply a
late correction, put the corrected file in `data/input/` and rebuild: `python -m src.orchestration.run_batch --all --reset`.

## Production mapping
| Here | Cloud |
|---|---|
| DuckDB bronze/silver/gold | Delta Lake on ADLS/S3 (Databricks) or Snowflake |
| run_batch.py + dag.py | Airflow DAG, Azure Data Factory or Databricks Workflows |
| scd2.merge | `MERGE INTO` on Delta Lake |
| batch_audit, step_log | pipeline run history + alerts |
| Streamlit | Power BI / Databricks SQL dashboard |
| GitHub Actions workflow | CI/CD running tests on every pull request |
