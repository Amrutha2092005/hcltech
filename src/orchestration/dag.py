"""The pipeline graph: every step, in order, with what it depends on.

    bronze_ingest
        └─ silver_products ─┬─ silver_interest ───────────────┐
                            ├─ silver_eligibility ────────────┤
                            └─ silver_customers ─ silver_accounts
                                                              └─ resolve_tariffs
                                                                    └─ gold_pricing
                                                                          └─ gold_reports
Each step runs inside one database transaction, so a failed step leaves nothing half-written
and can simply be retried.
"""
from src.eligibility import resolve
from src.gold import pricing, reports
from src.rates import interest
from src.silver import accounts, customers, reference

# name -> (function(batch), depends_on)
STEPS = {
    "silver_products":    (reference.process_products, ["bronze_ingest"]),
    "silver_interest":    (interest.process,           ["silver_products"]),
    "silver_eligibility": (reference.process_eligibility, ["silver_products"]),
    "silver_customers":   (customers.process,          ["silver_products"]),
    "silver_accounts":    (accounts.process,           ["silver_customers"]),
    "resolve_tariffs":    (resolve.run,                ["silver_accounts", "silver_interest", "silver_eligibility"]),
    "gold_pricing":       (pricing.run,                ["resolve_tariffs"]),
    "gold_reports":       (reports.run,                ["gold_pricing"]),
}


def order():
    """Topological order of the steps (bronze_ingest is run first by the runner)."""
    done, out = {"bronze_ingest"}, []
    while len(out) < len(STEPS):
        ready = [s for s, (_, deps) in STEPS.items() if s not in done and all(d in done for d in deps)]
        if not ready:
            raise RuntimeError("cycle in the pipeline graph")
        for s in ready:
            out.append(s)
            done.add(s)
    return out
