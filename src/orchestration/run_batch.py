"""Run one batch (or all of them) through every layer.

    python -m src.orchestration.run_batch --day 0          # Day 0 full load (16 Dec)
    python -m src.orchestration.run_batch --day 1          # Day 1 delta     (17 Dec)
    python -m src.orchestration.run_batch --day 1          # replay: nothing changes
    python -m src.orchestration.run_batch --day 2          # Day 2 delta     (18 Dec)
    python -m src.orchestration.run_batch --all --reset    # rebuild everything from scratch
    python -m src.orchestration.run_batch --day 2 --resume # after a failure: skip steps already done

What it does for a batch:
  * writes a RUNNING row to batch_audit, then SUCCESS or FAILED with row counts at the end;
  * runs each step of the graph (dag.py) inside a transaction;
  * a failed step is rolled back and retried (settings: orchestration.max_retries);
  * every attempt is written to step_log (the checkpoint) and to logs/pipeline.log;
  * if a step keeps failing, the batch stops, is marked FAILED and the exit code is 1.
Batches must run in business-date order. Re-running the latest batch is a replay and is
safe. Running an older batch after a newer one is refused: rebuild with --all --reset.
"""
import argparse
import json
import logging
import sys
import time
from datetime import datetime
from pathlib import Path

from src import db
from src.bronze import ingest
from src.config import batch_id_of, business_date_of, input_files, load_settings, resolve_path
from src.orchestration import dag
from src.silver.dq import Batch

log = logging.getLogger("pipeline")


def setup_logging(settings):
    if log.handlers:
        return
    log_dir = resolve_path(settings["log_dir"])
    log_dir.mkdir(parents=True, exist_ok=True)
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(message)s")
    for h in (logging.StreamHandler(sys.stdout), logging.FileHandler(log_dir / "pipeline.log", encoding="utf-8")):
        h.setFormatter(fmt)
        log.addHandler(h)
    log.setLevel(logging.INFO)


class BatchFailed(Exception):
    pass


def _step_log(con, batch_id, step, attempt, status, started, message="", rows_out=None):
    con.execute("INSERT INTO step_log VALUES (?,?,?,?,?,?,?,?,?)",
                [batch_id, step, attempt, status, None, rows_out, message[:1000], started, datetime.now()])


def _run_step(con, batch, name, fn, settings):
    retries = settings["orchestration"]["max_retries"]
    wait = settings["orchestration"]["retry_wait_seconds"]
    for attempt in range(1, retries + 2):
        started = datetime.now()
        try:
            con.execute("BEGIN TRANSACTION")
            result = fn(batch)
            con.execute("COMMIT")
            _step_log(con, batch.batch_id, name, attempt, "SUCCESS", started, json.dumps(result, default=str))
            log.info("  %-20s ok   %s", name, result)
            return
        except Exception as e:  # noqa: BLE001 - every failure is logged and retried
            try:
                con.execute("ROLLBACK")
            except Exception:  # noqa: BLE001
                pass
            _step_log(con, batch.batch_id, name, attempt, "FAILED", started, f"{type(e).__name__}: {e}")
            log.warning("  %-20s FAILED attempt %d: %s", name, attempt, e)
            if attempt > retries:
                raise BatchFailed(f"step {name} failed after {attempt} attempts: {e}") from e
            time.sleep(wait)


def _done_steps(con, batch_id):
    """Steps that succeeded in the last (failed) run of this batch: the checkpoint for --resume."""
    row = con.execute("SELECT started_at FROM batch_audit WHERE batch_id = ?", [batch_id]).fetchone()
    if not row:
        return set()
    return {r[0] for r in con.execute(
        "SELECT step FROM step_log WHERE batch_id = ? AND status = 'SUCCESS' AND started_at >= ?",
        [batch_id, row[0]]).fetchall()}


def run_file(con, path, settings, resume=False):
    path = Path(path)
    bd, batch_id = business_date_of(path), batch_id_of(path)
    latest = con.execute("SELECT max(business_date) FROM batch_audit WHERE status = 'SUCCESS'").fetchone()[0]
    if latest is not None and bd < latest:
        raise BatchFailed(f"{path.name} is for {bd}, but {latest} is already loaded. Batches run in date order; "
                          f"rebuild with: python -m src.orchestration.run_batch --all --reset")

    done = _done_steps(con, batch_id) if resume else set()
    previous = con.execute("SELECT status FROM batch_audit WHERE batch_id = ?", [batch_id]).fetchone()
    mode = "RESUME" if resume else ("REPLAY" if previous and previous[0] == "SUCCESS" else "RUN")
    log.info("Batch %s  business date %s  (%s)", batch_id, bd, mode)

    started = datetime.now()
    if not resume:
        con.execute("DELETE FROM batch_audit WHERE batch_id = ?", [batch_id])
        con.execute("INSERT INTO batch_audit (batch_id, business_date, source_file, status, started_at) "
                    "VALUES (?,?,?,'RUNNING',?)", [batch_id, bd, path.name, started])
    else:
        con.execute("UPDATE batch_audit SET status='RUNNING' WHERE batch_id = ?", [batch_id])

    batch = Batch(con=con, batch_id=batch_id, business_date=bd, source_file=path.name, settings=settings)
    try:
        # bronze
        t0 = datetime.now()
        con.execute("BEGIN TRANSACTION")
        try:
            counts, trailers, reused = ingest.ingest(con, path, batch_id, bd)
            con.execute("COMMIT")
        except Exception:
            con.execute("ROLLBACK")
            raise
        _step_log(con, batch_id, "bronze_ingest", 1, "SUCCESS", t0,
                  "reused stored bronze rows (replay)" if reused else "loaded", sum(counts.values()))
        log.info("  %-20s ok   %s%s", "bronze_ingest", counts, "  (bronze reused)" if reused else "")
        # silver, eligibility, gold
        for name in dag.order():
            if name in done:
                log.info("  %-20s skipped (checkpoint)", name)
                continue
            _run_step(con, batch, name, dag.STEPS[name][0], settings)
    except Exception as e:  # noqa: BLE001 - any failure marks the batch FAILED
        con.execute("UPDATE batch_audit SET status='FAILED', finished_at=? WHERE batch_id=?", [datetime.now(), batch_id])
        log.error("Batch %s FAILED: %s", batch_id, e)
        raise BatchFailed(str(e)) from e

    # every silver step already checked rows in = loaded + quarantined for its own section
    rows_in = sum(counts.values())
    q = con.execute("""SELECT count(DISTINCT (section, source_line)) FROM dq_exceptions
                       WHERE batch_id = ? AND section <> 'pricing' AND check_name NOT LIKE 'WARN%'""",
                    [batch_id]).fetchone()[0]
    loaded = rows_in - q
    con.execute("""UPDATE batch_audit SET status='SUCCESS', rows_in=?, trailer_counts=?, rows_loaded=?,
                   rows_quarantined=?, finished_at=? WHERE batch_id=?""",
                [rows_in, json.dumps(trailers), loaded, q, datetime.now(), batch_id])
    log.info("Batch %s SUCCESS: rows in %d = loaded %d + quarantined %d", batch_id, rows_in, loaded, q)
    return batch


def main(argv=None):
    p = argparse.ArgumentParser(description="Run the relationship pricing pipeline.")
    g = p.add_mutually_exclusive_group(required=True)
    g.add_argument("--day", type=int, help="0 = first file (full load), 1, 2, ... = later deltas")
    g.add_argument("--file", help="path of one my_bank_*.csv file")
    g.add_argument("--all", action="store_true", help="run every input file in date order")
    p.add_argument("--reset", action="store_true", help="drop all tables first (development only)")
    p.add_argument("--resume", action="store_true", help="skip steps that already succeeded in the last run")
    p.add_argument("--db", help="warehouse file (default from settings)")
    p.add_argument("--input-dir", help="input folder (default from settings)")
    args = p.parse_args(argv)

    settings = load_settings()
    setup_logging(settings)
    db_path = args.db or str(resolve_path(settings["warehouse_path"]))
    files = input_files(args.input_dir or settings["input_dir"])
    if args.file:
        targets = [Path(args.file)]
    elif args.all:
        targets = files
    else:
        if not 0 <= args.day < len(files):
            p.error(f"--day {args.day}: found {len(files)} input files in {args.input_dir or settings['input_dir']}")
        targets = [files[args.day]]

    con = db.connect(db_path)
    try:
        if args.reset:
            db.drop_all(con)
        db.create_all(con)
        for f in targets:
            run_file(con, f, settings, resume=args.resume)
    except BatchFailed:
        return 1
    finally:
        con.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
