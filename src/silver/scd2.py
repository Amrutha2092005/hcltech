"""SCD Type 2 merge, shared by customers, accounts, products and interest rates.

For each incoming record:
  * no current version            -> insert version 1 (effective_from = business date)
  * current version, same values  -> write nothing (this is what makes a replay safe)
  * current version, new values   -> close it (effective_to = day before) and insert a new one
  * current version was created on this same business date -> it is corrected in place, so a
    same-day correction never leaves a one-day-negative interval.
Change detection compares the tracked columns only. last_updated is NOT tracked (decision A14),
so a row whose only change is last_updated creates no new version.
"""
import hashlib
from datetime import timedelta

from src.db import OPEN_END


def attr_hash(values):
    return hashlib.sha256("|".join("" if v is None else str(v) for v in values).encode()).hexdigest()


def current_versions(con, table, key):
    cols = [d[0] for d in con.execute(f"SELECT * FROM {table} LIMIT 0").description]
    rows = con.execute(f"SELECT * FROM {table} WHERE is_current").fetchall()
    return {r[cols.index(key)]: dict(zip(cols, r)) for r in rows}


def merge(con, table, key, records, tracked, business_date, batch_id, sk=None):
    """records: list of dicts with the key, the tracked columns and any other columns to store.

    Returns (inserted, closed, unchanged).
    """
    current = current_versions(con, table, key)
    cols = [d[0] for d in con.execute(f"SELECT * FROM {table} LIMIT 0").description]
    has_hash = "attr_hash" in cols
    inserted = closed = unchanged = 0
    for rec in records:
        rec = dict(rec)
        if has_hash:
            rec["attr_hash"] = attr_hash([rec.get(c) for c in tracked])
        cur = current.get(rec[key])
        if cur is not None:
            same = (cur["attr_hash"] == rec["attr_hash"]) if has_hash else all(
                _eq(cur.get(c), rec.get(c)) for c in tracked)
            if same:
                unchanged += 1
                continue
            if cur["effective_from"] == business_date:
                # same-day correction: replace the version created today
                con.execute(f"DELETE FROM {table} WHERE {key} = ? AND is_current", [rec[key]])
                if sk:
                    rec[sk] = cur[sk]
            else:
                con.execute(
                    f"UPDATE {table} SET effective_to = ?, is_current = FALSE WHERE {key} = ? AND is_current",
                    [business_date - timedelta(days=1), rec[key]],
                )
                closed += 1
        if sk and sk not in rec:
            rec[sk] = con.execute(f"SELECT nextval('seq_{sk}')").fetchone()[0]
        rec.update(effective_from=business_date, effective_to=OPEN_END, is_current=True, batch_id=batch_id)
        names = [c for c in cols if c in rec]
        con.execute(
            f"INSERT INTO {table} ({','.join(names)}) VALUES ({','.join(['?'] * len(names))})",
            [rec[c] for c in names],
        )
        inserted += 1
    return inserted, closed, unchanged


def _eq(a, b):
    if a is None or b is None:
        return a is None and b is None
    try:
        return float(a) == float(b)
    except (TypeError, ValueError):
        return str(a) == str(b)
