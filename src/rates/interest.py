"""Effective-dated interest rates (interest_rate_history).

The interest section has no date column, so a rate starts on the business date of the batch
that brought it and the previous version ends the day before (decision A8). Day 1 and Day 2
are deltas: a tariff that is not in the file keeps its current rate. A tariff resent with the
same rate creates no new version (trap 2: Day 2 resends tariff 6 at 2.0%).
"""
import re
from decimal import Decimal

from src.silver import dedupe as dd
from src.silver import dq, scd2

COLUMNS = ["tariff", "interest_rate"]
MAX_RATE = Decimal("100")


def process(batch):
    con = batch.con
    rows = dq.bronze_rows(con, "brz_interest", batch.batch_id, COLUMNS)
    q = dq.Quarantine(batch, "interest", COLUMNS)
    valid = []
    for r in rows:
        key = r["tariff"]
        rate = dq.parse_decimal(r["interest_rate"])
        if dq.blank(key) or not re.fullmatch(r"\d+", key.strip()):
            q.add(r, "INVALID_TARIFF", f"tariff '{key}' is not a tariff number", key)
        elif rate is None:
            q.add(r, "INVALID_RATE", f"interest_rate '{r['interest_rate']}' is not a number", key)
        elif rate < 0 or rate > MAX_RATE:
            q.add(r, "INVALID_RATE", f"interest_rate {rate} is outside 0 to {MAX_RATE}", key)
        else:
            r["_rate"] = rate
            valid.append(r)
    winners = dd.dedupe(valid, lambda r: r["tariff"].strip(), COLUMNS, q)   # no last_updated: conflicts quarantined
    records = [{"tariff": r["tariff"].strip(), "interest_rate": r["_rate"]} for r in winners]
    result = scd2.merge(con, "interest_rate_history", "tariff", records, ["interest_rate"],
                        batch.business_date, batch.batch_id)
    q.write()
    dq.reconcile(batch, "interest", len(rows), [r["source_line"] for r in winners], q)
    return result


def rates_on(con, as_of):
    """{tariff: rate} valid on a date."""
    return {t: float(r) for t, r in con.execute(
        "SELECT tariff, interest_rate FROM interest_rate_history WHERE ? BETWEEN effective_from AND effective_to",
        [as_of]).fetchall()}
