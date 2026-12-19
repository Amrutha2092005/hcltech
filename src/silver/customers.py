"""Silver customers: validate, deduplicate, reject stale updates, SCD2 merge into dim_customer."""
import re

from src.silver import dedupe as dd
from src.silver import dq, scd2

COLUMNS = ["cust_id", "cust_nm", "dob", "deceased", "married", "profession", "contact", "last_updated"]
TRACKED = ["cust_nm", "dob", "married", "deceased", "profession", "contact"]   # not last_updated (A14)


def process(batch):
    con = batch.con
    rows = dq.bronze_rows(con, "brz_customers", batch.batch_id, COLUMNS)
    q = dq.Quarantine(batch, "customers", COLUMNS)

    valid = []
    for r in rows:
        key = r["cust_id"]
        dob = dq.parse_date(r["dob"])
        if dq.blank(key) or not re.fullmatch(r"C\d+", key.strip()):
            q.add(r, "INVALID_CUST_ID", "cust_id missing or not like C00001", key)
        elif dob is None:
            q.add(r, "INVALID_DOB", f"dob '{r['dob']}' is missing or not a real date", key)
        elif dob > batch.business_date:
            q.add(r, "INVALID_DOB", "dob is in the future", key)
        elif r["deceased"] not in ("Y", "N"):
            q.add(r, "INVALID_DECEASED", f"deceased must be Y or N, got '{r['deceased']}'", key)
        elif not dq.blank(r["married"]) and r["married"] not in ("Y", "N"):
            q.add(r, "INVALID_MARRIED", f"married must be Y, N or blank, got '{r['married']}'", key)
        elif dq.parse_ts(r["last_updated"]) is None:
            q.add(r, "INVALID_LAST_UPDATED", f"last_updated '{r['last_updated']}' is not a timestamp", key)
        else:
            r["_dob"], r["_lu"] = dob, dq.parse_ts(r["last_updated"])
            valid.append(r)

    winners = dd.dedupe(valid, lambda r: r["cust_id"], COLUMNS, q, order_fn=lambda r: r["_lu"])

    current = scd2.current_versions(con, "dim_customer", "cust_id")
    records, loaded = [], []
    for r in winners:
        cur = current.get(r["cust_id"])
        if cur is not None and cur["source_last_updated"] and r["_lu"] < cur["source_last_updated"]:
            q.add(r, "STALE_UPDATE",
                  f"last_updated {r['_lu']} is older than the stored version ({cur['source_last_updated']})",
                  r["cust_id"])
            continue
        if dq.blank(r["married"]):
            q.add(r, "WARN_MARRIED_BLANK", "married is blank: neither R01 nor R02 can apply (A12)", r["cust_id"])
        if dq.blank(r["contact"]):
            q.add(r, "WARN_MISSING_CONTACT", "contact is blank", r["cust_id"])
        records.append({
            "cust_id": r["cust_id"], "cust_nm": r["cust_nm"], "dob": r["_dob"],
            "married": None if dq.blank(r["married"]) else r["married"], "deceased": r["deceased"],
            "profession": r["profession"], "contact": None if dq.blank(r["contact"]) else r["contact"],
            "source_last_updated": r["_lu"],
        })
        loaded.append(r["source_line"])

    result = scd2.merge(con, "dim_customer", "cust_id", records, TRACKED,
                        batch.business_date, batch.batch_id, sk="customer_sk")
    q.write()
    dq.reconcile(batch, "customers", len(rows), loaded, q)
    return result
