"""Per customer, per as-of date: everything the rules can look at.

Uses only the versions valid on that date (point-in-time), so a past date is always
re-created exactly. Age is worked out from the date of birth for every as-of date, so a
customer who turns 61 is picked up even though their record did not change (trap 6).

An account is active on date d when open_date <= d and (no close_date or close_date > d).
"""

POINT_IN_TIME_SQL = """
WITH cust AS (
    SELECT * FROM dim_customer WHERE $d BETWEEN effective_from AND effective_to
), acct AS (
    SELECT * FROM dim_account
    WHERE $d BETWEEN effective_from AND effective_to
      AND open_date <= $d AND (close_date IS NULL OR close_date > $d)
), holder AS (
    SELECT * FROM account_holder WHERE $d BETWEEN effective_from AND effective_to
), held AS (
    SELECT h.cust_id, a.acc_id, a.account_type, a.prod_id,
           count(*) OVER (PARTITION BY a.acc_id) AS holder_count
    FROM holder h JOIN acct a USING (acc_id)
)
SELECT c.cust_id, c.dob, c.married, c.deceased,
       count(DISTINCT held.acc_id)                                                AS active_accounts,
       count(DISTINCT held.prod_id)                                               AS distinct_active_products,
       count(DISTINCT CASE WHEN held.account_type = 'current' THEN held.acc_id END) AS active_current_accounts,
       count(DISTINCT CASE WHEN held.account_type = 'savings' THEN held.acc_id END) AS active_savings_accounts,
       count(DISTINCT CASE WHEN held.account_type = 'loan'    THEN held.acc_id END) AS active_loan_accounts,
       coalesce(max(held.holder_count), 0) > 1                                    AS is_joint_holder
FROM cust c LEFT JOIN held USING (cust_id)
GROUP BY ALL
ORDER BY c.cust_id
"""


def age_on(dob, d):
    return d.year - dob.year - ((d.month, d.day) < (dob.month, dob.day))


def build(con, as_of):
    """{cust_id: features dict} for every customer known on the as-of date."""
    cur = con.execute(POINT_IN_TIME_SQL, {"d": as_of})
    cols = [d[0] for d in cur.description]
    out = {}
    for row in cur.fetchall():
        f = dict(zip(cols, row))
        f["age"] = age_on(f["dob"], as_of)
        f["holds_current"] = f["active_current_accounts"] > 0
        f["holds_savings"] = f["active_savings_accounts"] > 0
        f["holds_loan"] = f["active_loan_accounts"] > 0
        out[f["cust_id"]] = f
    return out
