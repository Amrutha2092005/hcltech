"""Silver reference data: products -> dim_product, eligibility -> eligibility_rule.

Interest rates have their own module (src/rates/interest.py).
"""
import re

from src.db import OPEN_END
from src.eligibility.rules import parse_condition
from src.silver import dedupe as dd
from src.silver import dq, scd2

PRODUCT_TYPE = {"PCA": "current", "PSA": "savings", "PLN": "loan"}


def process_products(batch):
    con = batch.con
    columns = ["prod_id", "produ_nm", "tariff"]
    rows = dq.bronze_rows(con, "brz_products", batch.batch_id, columns)
    q = dq.Quarantine(batch, "products", columns)
    valid = []
    for r in rows:
        key = r["prod_id"]
        if dq.blank(key):
            q.add(r, "INVALID_PROD_ID", "prod_id missing", key)
        elif key[:3] not in PRODUCT_TYPE:
            q.add(r, "UNKNOWN_PRODUCT_TYPE", "prod_id must start with PCA, PSA or PLN", key)
        elif dq.blank(r["tariff"]) or not re.fullmatch(r"\d+", r["tariff"].strip()):
            q.add(r, "INVALID_TARIFF", f"tariff '{r['tariff']}' is not a tariff number", key)
        else:
            valid.append(r)
    winners = dd.dedupe(valid, lambda r: r["prod_id"], columns, q)
    records = [{"prod_id": r["prod_id"], "product_name": r["produ_nm"],
                "account_type": PRODUCT_TYPE[r["prod_id"][:3]], "default_tariff": r["tariff"].strip()}
               for r in winners]
    result = scd2.merge(con, "dim_product", "prod_id", records,
                        ["product_name", "account_type", "default_tariff"], batch.business_date, batch.batch_id)
    q.write()
    dq.reconcile(batch, "products", len(rows), [r["source_line"] for r in winners], q)
    return result


def process_eligibility(batch):
    """Rules carry their own effective dates. A rule that arrives again with different values
    replaces the stored rule (the source dates say from when it applies)."""
    con = batch.con
    columns = ["rule_id", "condition", "tariff", "priority", "effective_from", "effective_to"]
    rows = dq.bronze_rows(con, "brz_eligibility", batch.batch_id, columns)
    q = dq.Quarantine(batch, "eligibility", columns)
    valid = []
    for r in rows:
        key = r["rule_id"]
        eff_to = OPEN_END if dq.blank(r["effective_to"]) else r["effective_to"]
        if dq.blank(key):
            q.add(r, "INVALID_RULE_ID", "rule_id missing", key)
        elif parse_condition(r["condition"]) is None:
            q.add(r, "INVALID_CONDITION", f"cannot read condition '{r['condition']}'", key)
        elif dq.blank(r["tariff"]) or not re.fullmatch(r"\d+", r["tariff"].strip()):
            q.add(r, "INVALID_TARIFF", f"tariff '{r['tariff']}' is not a tariff number", key)
        elif dq.blank(r["priority"]) or not re.fullmatch(r"-?\d+", r["priority"].strip()):
            q.add(r, "INVALID_PRIORITY", f"priority '{r['priority']}' is not a whole number", key)
        elif dq.parse_date(r["effective_from"]) is None or dq.parse_date(eff_to) is None:
            q.add(r, "INVALID_EFFECTIVE_DATE", "effective_from / effective_to is not a date", key)
        elif dq.parse_date(eff_to) < dq.parse_date(r["effective_from"]):
            q.add(r, "INVALID_EFFECTIVE_DATE", "effective_to is before effective_from", key)
        else:
            r["_to"] = dq.parse_date(eff_to)
            valid.append(r)
    winners = dd.dedupe(valid, lambda r: r["rule_id"], columns, q)
    changed = 0
    for r in winners:
        new = (r["condition"].strip(), r["tariff"].strip(), int(r["priority"]),
               dq.parse_date(r["effective_from"]), r["_to"])
        old = con.execute("SELECT condition, tariff, priority, effective_from, effective_to "
                          "FROM eligibility_rule WHERE rule_id = ?", [r["rule_id"]]).fetchone()
        if old is not None and tuple(old) == new:
            continue
        con.execute("DELETE FROM eligibility_rule WHERE rule_id = ?", [r["rule_id"]])
        con.execute("INSERT INTO eligibility_rule VALUES (?,?,?,?,?,?,?)", [r["rule_id"], *new, batch.batch_id])
        changed += 1
    q.write()
    dq.reconcile(batch, "eligibility", len(rows), [r["source_line"] for r in winners], q)
    return changed
