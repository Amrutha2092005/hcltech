"""SCD Type 2: versions only on real change, last_updated alone changes nothing, no overlaps."""
from datetime import date, timedelta

from tests.conftest import one
from tests.helpers import D0, D1, base_day0, cust, sav, write_file


def test_scd2_versions_only_on_change(tmp_path, mini):
    day0 = write_file(tmp_path / "in", D0, base_day0(
        [cust("C1", married="N"), cust("C2")], savings=[sav("C1", "SA1"), sav("C2", "SA2")]))
    day1 = write_file(tmp_path / "in", D1, {"customers": [
        cust("C1", married="Y", lu="2026-12-17 10:00:00"),     # real change
        cust("C2", lu="2026-12-17 10:00:00"),                  # only last_updated changed
    ]})
    con = mini(day0, day1)
    v = con.execute("SELECT married, effective_from, effective_to, is_current FROM dim_customer "
                    "WHERE cust_id='C1' ORDER BY effective_from").fetchall()
    assert v == [("N", D0, D0, False), ("Y", D1, date(9999, 12, 31), True)]
    assert one(con, "SELECT count(*) FROM dim_customer WHERE cust_id='C2'") == 1


def test_last_updated_only_no_version(real_run):
    """Trap 10, on real data: the Day 1 replay finds identical hashes and writes no version."""
    assert real_run["before_replay"]["dim_customer"] == real_run["after_replay"]["dim_customer"]
    assert real_run["before_replay"]["dim_account"] == real_run["after_replay"]["dim_account"]


def test_no_overlapping_intervals(real_run):
    con = real_run["con"]
    for table, key in (("dim_customer", "cust_id"), ("dim_account", "acc_id"),
                       ("interest_rate_history", "tariff"), ("dim_product", "prod_id"),
                       ("account_holder", "acc_id, cust_id")):
        rows = con.execute(f"SELECT {key}, effective_from, effective_to, is_current FROM {table} "
                           f"ORDER BY {key}, effective_from").fetchall()
        by_key = {}
        for r in rows:
            by_key.setdefault(r[:-3], []).append(r[-3:])
        for k, versions in by_key.items():
            assert sum(v[2] for v in versions) == 1, (table, k, "exactly one current version")
            for (f1, t1, _), (f2, _, _) in zip(versions, versions[1:]):
                assert t1 == f2 - timedelta(days=1), (table, k, "versions must touch without overlap")
            assert all(f <= t for f, t, _ in versions), (table, k)


def test_account_closure_versioned(real_run):
    """C00010 closed every account on Day 1: the account gets a new version with the close date."""
    con = real_run["con"]
    rows = con.execute("SELECT close_date, is_current FROM dim_account WHERE acc_id='CA000008' "
                       "ORDER BY effective_from").fetchall()
    assert rows == [(None, False), (D1, True)]
