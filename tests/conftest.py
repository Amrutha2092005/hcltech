"""Shared fixtures.

real_run   : runs the real files once per test session: Day 0, Day 1, Day 1 again (replay),
             Day 2, into a temporary warehouse. Skipped if data/input has no my_bank files.
mini       : runs hand-made golden files (tests/helpers.py) in a fresh temporary warehouse.
"""
import hashlib

import pytest

from src import db
from src.config import input_files, load_settings
from src.orchestration import run_batch

SKIP_COLUMNS = {"ingested_at", "logged_at"}   # wall-clock times, expected to differ on a replay


def snapshot_tables(con):
    """Row count + content hash of every bronze, silver and gold table."""
    snap = {}
    for layer in ("bronze", "silver", "gold"):
        for t in db.all_tables()[layer]:
            cols = [d[0] for d in con.execute(f"SELECT * FROM {t} LIMIT 0").description if d[0] not in SKIP_COLUMNS]
            rows = con.execute(f"SELECT {','.join(cols)} FROM {t} ORDER BY ALL").fetchall()
            snap[t] = (len(rows), hashlib.sha256(repr(rows).encode()).hexdigest())
    return snap


@pytest.fixture(scope="session")
def settings():
    return load_settings()


@pytest.fixture(scope="session")
def real_run(tmp_path_factory, settings):
    files = input_files(settings["input_dir"])
    if len(files) < 3:
        pytest.skip("real input files not found in data/input")
    path = tmp_path_factory.mktemp("wh") / "real.duckdb"
    con = db.connect(str(path))
    db.create_all(con)
    run_batch.run_file(con, files[0], settings)
    run_batch.run_file(con, files[1], settings)
    before_replay = snapshot_tables(con)
    run_batch.run_file(con, files[1], settings)          # replay Day 1
    after_replay = snapshot_tables(con)
    run_batch.run_file(con, files[2], settings)
    yield {"con": con, "files": files, "before_replay": before_replay, "after_replay": after_replay}
    con.close()


@pytest.fixture
def mini(tmp_path, settings):
    """Returns run(files) -> connection, for hand-made files."""
    con = db.connect(str(tmp_path / "mini.duckdb"))
    db.create_all(con)

    def run(*files):
        for f in files:
            run_batch.run_file(con, f, settings)
        return con

    yield run
    con.close()


def one(con, sql, params=()):
    row = con.execute(sql, list(params)).fetchone()
    return None if row is None else (row[0] if len(row) == 1 else row)
