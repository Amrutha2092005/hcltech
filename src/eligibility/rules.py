"""Reading and checking rule conditions such as "married = Y" or "age > 60".

Conditions come from the data file, so they are parsed with a small fixed grammar
(feature, operator, value), never with eval(). An unknown feature or operator makes the
rule invalid and it is quarantined when loaded.
"""
import re

FEATURES = {
    "married", "deceased", "age",
    "distinct_active_products", "active_accounts",
    "active_current_accounts", "active_savings_accounts", "active_loan_accounts",
    "holds_current", "holds_savings", "holds_loan", "is_joint_holder",
}
_COND = re.compile(r"^\s*([a-z_]+)\s*(==|=|!=|>=|<=|>|<)\s*([A-Za-z0-9_.]+)\s*$")
_OPS = {
    "=": lambda a, b: a == b, "==": lambda a, b: a == b, "!=": lambda a, b: a != b,
    ">": lambda a, b: a > b, ">=": lambda a, b: a >= b, "<": lambda a, b: a < b, "<=": lambda a, b: a <= b,
}


def parse_condition(text):
    """Return (feature, op, value) or None if the condition cannot be read."""
    m = _COND.match(text or "")
    if not m or m.group(1) not in FEATURES:
        return None
    feature, op, value = m.groups()
    try:
        value = float(value) if re.fullmatch(r"-?\d+(\.\d+)?", value) else value
    except ValueError:
        return None
    return feature, op, value


def matches(condition, features):
    """True if the customer's features meet the condition. A missing value never matches
    (e.g. a blank married flag matches neither married = Y nor married = N, decision A12)."""
    parsed = parse_condition(condition)
    if parsed is None:
        return False
    feature, op, value = parsed
    actual = features.get(feature)
    if actual is None:
        return False
    if isinstance(value, float):
        try:
            actual = float(actual)
        except (TypeError, ValueError):
            return False
    elif isinstance(actual, bool):
        actual = "Y" if actual else "N"
    else:
        actual = str(actual)
    return _OPS[op](actual, value)


def rules_on(con, as_of):
    """Rules in force on a date: [(rule_id, condition, tariff, priority)]."""
    return con.execute(
        "SELECT rule_id, condition, tariff, priority FROM eligibility_rule "
        "WHERE ? BETWEEN effective_from AND effective_to ORDER BY rule_id", [as_of]).fetchall()
