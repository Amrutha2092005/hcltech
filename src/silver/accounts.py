"""Silver accounts: the three account sections -> dim_account (SCD2) and account_holder.

An account belongs to one or more customers. The source has no joint-account column, so a
joint account is an acc_id that appears with two or more cust_id values (trap 5). Rows are
deduplicated per (acc_id, cust_id); the account's own attributes must then agree across its
holders, otherwise the rows are a conflict and are quarantined.
"""
from datetime import timedelta

from src.db import OPEN_END
from src.silver import dedupe as dd
from src.silver import dq, scd2

SECTIONS = {
    # section: (bronze table, account_type, acc_id prefix, has maturity_date)
    "current_accounts": ("brz_current_accounts", "current", "CA", False),
    "savings_accounts": ("brz_savings_accounts", "savings", "SA", True),
    "loan_accounts": ("brz_loan_accounts", "loan", "LN", False),
}
TRACKED = ["account_type", "prod_id", "open_date", "close_date", "maturity_date"]


def process(batch):
    totals = [0, 0, 0]
    for section in SECTIONS:
        res = _process_section(batch, section)
        totals = [a + b for a, b in zip(totals, res)]
    return tuple(totals)


def _process_section(batch, section):
    con, bd = batch.con, batch.business_date
    table, acc_type, prefix, has_maturity = SECTIONS[section]
    columns = ["cust_id", "acc_id", "prod_id", "open_date", "close_date"] + (
        ["maturity_date"] if has_maturity else []) + ["last_updated"]
    rows = dq.bronze_rows(con, table, batch.batch_id, columns)
    q = dq.Quarantine(batch, section, columns)

    known_customers = {r[0] for r in con.execute("SELECT DISTINCT cust_id FROM dim_customer").fetchall()}
    products = dict(con.execute(
        "SELECT prod_id, account_type FROM dim_product WHERE is_current").fetchall())

    valid = []
    for r in rows:
        key = r["acc_id"]
        opened = dq.parse_date(r["open_date"])
        closed = None if dq.blank(r["close_date"]) else dq.parse_date(r["close_date"])
        maturity = None if not has_maturity or dq.blank(r.get("maturity_date")) else dq.parse_date(r["maturity_date"])
        if dq.blank(key) or not key.startswith(prefix):
            q.add(r, "INVALID_ACC_ID", f"acc_id missing or not a {acc_type} account id ({prefix}...)", key)
        elif dq.blank(r["cust_id"]) or r["cust_id"] not in known_customers:
            q.add(r, "UNKNOWN_CUSTOMER", f"cust_id '{r['cust_id']}' is not a known customer", key)
        elif dq.blank(r["prod_id"]) or r["prod_id"] not in products:
            q.add(r, "UNKNOWN_PRODUCT", f"prod_id '{r['prod_id']}' is not a known product", key)
        elif products[r["prod_id"]] != acc_type:
            q.add(r, "PRODUCT_TYPE_MISMATCH", f"{r['prod_id']} is a {products[r['prod_id']]} product", key)
        elif opened is None:
            q.add(r, "INVALID_OPEN_DATE", f"open_date '{r['open_date']}' is not a date", key)
        elif opened > bd:
            q.add(r, "FUTURE_OPEN_DATE", f"open_date {opened} is after the business date {bd}", key)
        elif not dq.blank(r["close_date"]) and closed is None:
            q.add(r, "INVALID_CLOSE_DATE", f"close_date '{r['close_date']}' is not a date", key)
        elif closed is not None and closed < opened:
            q.add(r, "CLOSE_BEFORE_OPEN", f"close_date {closed} is before open_date {opened}", key)
        elif has_maturity and not dq.blank(r.get("maturity_date")) and (maturity is None or maturity < opened):
            q.add(r, "INVALID_MATURITY_DATE", "maturity_date is not a date or is before open_date", key)
        elif dq.parse_ts(r["last_updated"]) is None:
            q.add(r, "INVALID_LAST_UPDATED", f"last_updated '{r['last_updated']}' is not a timestamp", key)
        else:
            r.update(_open=opened, _close=closed, _maturity=maturity, _lu=dq.parse_ts(r["last_updated"]))
            valid.append(r)

    # one row per (account, holder)
    winners = dd.dedupe(valid, lambda r: (r["acc_id"], r["cust_id"]), columns, q, order_fn=lambda r: r["_lu"])

    # an account's attributes must agree across its holders
    by_acc = {}
    for r in winners:
        by_acc.setdefault(r["acc_id"], []).append(r)
    current = scd2.current_versions(con, "dim_account", "acc_id")
    records, holders, loaded = [], {}, []
    for acc_id, group in by_acc.items():
        sigs = {(r["prod_id"], r["_open"], r["_close"], r["_maturity"]) for r in group}
        if len(sigs) > 1:
            for r in group:
                q.add(r, "DUPLICATE_CONFLICT", "holders of the same account disagree on its details", acc_id)
            continue
        lu = max(r["_lu"] for r in group)
        cur = current.get(acc_id)
        if cur is not None and cur["account_type"] != acc_type:
            for r in group:
                q.add(r, "ACCOUNT_TYPE_CHANGED", f"{acc_id} is already a {cur['account_type']} account", acc_id)
            continue
        if cur is not None and cur["source_last_updated"] and lu < cur["source_last_updated"]:
            for r in group:
                q.add(r, "STALE_UPDATE", f"older than the stored version ({cur['source_last_updated']})", acc_id)
            continue
        r = group[0]
        records.append({
            "acc_id": acc_id, "account_type": acc_type, "prod_id": r["prod_id"], "open_date": r["_open"],
            "close_date": r["_close"], "maturity_date": r["_maturity"], "source_last_updated": lu,
        })
        holders[acc_id] = {x["cust_id"] for x in group}
        loaded.extend(x["source_line"] for x in group)

    result = scd2.merge(con, "dim_account", "acc_id", records, TRACKED, bd, batch.batch_id, sk="account_sk")
    _merge_holders(con, holders, bd, batch.batch_id)
    q.write()
    dq.reconcile(batch, section, len(rows), loaded, q)
    return result


def _merge_holders(con, holders, bd, batch_id):
    """account_holder: the set of holders in today's file becomes the account's holder set."""
    for acc_id, new in holders.items():
        cur = {r[0]: r[1] for r in con.execute(
            "SELECT cust_id, effective_from FROM account_holder WHERE acc_id = ? AND is_current", [acc_id]).fetchall()}
        for cust_id in set(cur) - new:
            if cur[cust_id] == bd:
                con.execute("DELETE FROM account_holder WHERE acc_id=? AND cust_id=? AND is_current", [acc_id, cust_id])
            else:
                con.execute("UPDATE account_holder SET effective_to=?, is_current=FALSE "
                            "WHERE acc_id=? AND cust_id=? AND is_current", [bd - timedelta(days=1), acc_id, cust_id])
        for cust_id in new - set(cur):
            con.execute("INSERT INTO account_holder VALUES (?,?,?,?,TRUE,?)", [acc_id, cust_id, bd, OPEN_END, batch_id])
