"""Data quality: nothing lost, bad rows quarantined with a reason, duplicates resolved."""
from tests.conftest import one
from tests.helpers import D0, base_day0, cust, sav, write_file


def _checks(con):
    return {(k, c) for k, c in con.execute("SELECT record_key, check_name FROM dq_exceptions").fetchall()}


def test_no_record_lost(real_run):
    """T1: for every batch, rows in = rows loaded + rows quarantined, and rows in = the trailers."""
    con = real_run["con"]
    for batch_id, rows_in, loaded, quarantined, trailers in con.execute(
            "SELECT batch_id, rows_in, rows_loaded, rows_quarantined, trailer_counts FROM batch_audit").fetchall():
        assert rows_in == loaded + quarantined, batch_id
        import json
        assert rows_in == sum(json.loads(trailers).values()), batch_id


def test_bad_keys_quarantined(real_run):
    checks = _checks(real_run["con"])
    expected = {
        ("C00998", "INVALID_DOB"),          # blank date of birth
        ("C00005", "INVALID_DOB"),          # 1980-02-30 does not exist
        ("C00999", "INVALID_DECEASED"),     # deceased = UNKNOWN
        ("SA999991", "UNKNOWN_CUSTOMER"),   # C88888 does not exist
        ("SA999992", "UNKNOWN_PRODUCT"),    # PUNKNOWN
        ("BAD", "INVALID_TARIFF"),
        ("2", "INVALID_RATE"),              # -0.5
        ("8", "INVALID_RATE"),              # not_a_rate
    }
    assert expected <= checks


def test_duplicates_resolved(real_run):
    """T3 / A13: the valid C00005 row survives, exact copies and true conflicts are quarantined."""
    con = real_run["con"]
    assert one(con, "SELECT cust_nm FROM dim_customer WHERE cust_id='C00005' AND is_current") == "Siddharth Ali"
    checks = _checks(con)
    assert ("C00009", "DUPLICATE_EXACT") in checks
    assert ("7", "DUPLICATE_EXACT") in checks
    assert one(con, "SELECT count(*) FROM dim_account WHERE acc_id='SA999994'") == 0
    for table, key in (("dim_customer", "cust_id"), ("dim_account", "acc_id"), ("interest_rate_history", "tariff")):
        assert one(con, f"SELECT count(*) FROM (SELECT {key} FROM {table} WHERE is_current "
                        f"GROUP BY {key} HAVING count(*) > 1)") == 0


def test_close_before_open_rejected(tmp_path, mini):
    f = write_file(tmp_path / "in", D0, base_day0(
        [cust("C1")], savings=[sav("C1", "SA1", opened="2026-12-10", closed="2026-12-05")]))
    con = mini(f)
    assert ("SA1", "CLOSE_BEFORE_OPEN") in _checks(con)


def test_future_dates_rejected(real_run):
    checks = _checks(real_run["con"])
    assert ("SA999993", "FUTURE_OPEN_DATE") in checks
    assert ("LN999999", "FUTURE_OPEN_DATE") in checks


def test_stale_update_rejected(real_run):
    """Day 2 resends C00001 with a last_updated older than what we hold: it must not win."""
    con = real_run["con"]
    assert ("C00001", "STALE_UPDATE") in _checks(con)
    assert one(con, "SELECT cust_nm FROM dim_customer WHERE cust_id='C00001' AND is_current") == "Vikram Sinha"
