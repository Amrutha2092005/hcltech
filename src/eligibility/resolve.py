"""Tariff resolution: which tariff each customer gets on an as-of date, and why.

Policy (decision A1, set in config/settings.yaml -> resolution.policy):
  highest_priority (our choice): among the rules the customer matches, the rule with the
  highest priority number wins. In this data the priority order follows the rates
  (R03 30 -> tariff 7 2.1%, R04 25 and R01 20 -> tariff 6 2.0%, R02 10 -> tariff 1),
  so the customer gets the best reward they qualify for. Equal priorities -> lower rule_id wins.

Steps for one customer on one date:
  1. Deceased (A5)          -> no preferential tariff. winning_rule = DECEASED.
  2. No active accounts     -> nothing to price. winning_rule = DEFAULT.
  3. Evaluate every rule in force on the date; keep the ones that match.
  4. Walk them in policy order. A rule whose tariff has no rate that day is rejected with
     MISSING_RATE (trap 1: tariff 7 before Day 2) and the next one is tried (A4).
  5. The first rule with a rate wins; every other matched rule is rejected with its reason.
  6. Nothing left -> DEFAULT (each account keeps its product default tariff).
The winner and all rejected rules are stored in fact_customer_tariff_daily (audit trail).
The no-worse-off floor is applied per savings account in src/gold/pricing.py.
"""
import json

from src.eligibility import features as feat
from src.eligibility import rules as rl
from src.rates.interest import rates_on


def order_rules(matched, policy):
    if policy == "highest_priority":
        return sorted(matched, key=lambda r: (-r[3], r[0]))
    if policy == "lowest_priority":
        return sorted(matched, key=lambda r: (r[3], r[0]))
    raise ValueError(f"unknown resolution policy '{policy}'")


def resolve_customer(f, rules, rates, policy):
    """Return (applied_tariff, winning_rule, rejected list) for one customer's features."""
    matched = [r for r in rules if rl.matches(r[1], f)]
    if f["deceased"] == "Y":
        return None, "DECEASED", [{"rule": r[0], "tariff": r[2], "reason": "DECEASED"} for r in matched]
    if f["active_accounts"] == 0:
        return None, "DEFAULT", [{"rule": r[0], "tariff": r[2], "reason": "NO_ACTIVE_ACCOUNTS"} for r in matched]
    winner, rejected = None, []
    for r in order_rules(matched, policy):
        if r[2] not in rates:
            rejected.append({"rule": r[0], "tariff": r[2], "reason": "MISSING_RATE"})
        elif winner is None:
            winner = r
        else:
            rejected.append({"rule": r[0], "tariff": r[2], "reason": "LOST_ON_PRIORITY"})
    if winner is None:
        return None, "DEFAULT", rejected
    return winner[2], winner[0], rejected


def run(batch, as_of=None):
    con, s = batch.con, batch.settings
    as_of = as_of or batch.business_date
    policy = s["resolution"]["policy"]
    rules = rl.rules_on(con, as_of)
    rates = rates_on(con, as_of)
    features = feat.build(con, as_of)

    con.execute("DELETE FROM fact_customer_tariff_daily WHERE as_of_date = ?", [as_of])
    rows = []
    for cust_id, f in features.items():
        tariff, winner, rejected = resolve_customer(f, rules, rates, policy)
        rows.append((as_of, cust_id, tariff, winner, json.dumps(rejected), False, batch.batch_id))
    if rows:
        con.executemany("INSERT INTO fact_customer_tariff_daily VALUES (?,?,?,?,?,?,?)", rows)
    return len(rows)
