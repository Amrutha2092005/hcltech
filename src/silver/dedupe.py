"""Deterministic deduplication (decision A13).

Within one batch, for rows that share a business key:
  * exact copies (same values in every source column) -> keep the first, quarantine the rest
    as DUPLICATE_EXACT;
  * otherwise the row with the latest last_updated wins;
  * if several rows tie on the latest last_updated and still differ -> all of them are
    quarantined as DUPLICATE_CONFLICT, because we cannot tell which one is right.
The result never depends on the order the rows arrive in, so every replay gives the same answer.
"""


def dedupe(rows, key_fn, compare_cols, q, order_fn=None):
    """Return the winning rows. Losers go to the Quarantine q."""
    groups = {}
    for r in rows:
        groups.setdefault(key_fn(r), []).append(r)

    winners = []
    for key, group in groups.items():
        # 1. drop exact copies
        seen, unique = {}, []
        for r in group:
            sig = tuple(r.get(c) for c in compare_cols)
            if sig in seen:
                q.add(r, "DUPLICATE_EXACT", f"exact copy of line {seen[sig]['source_line']}", key=str(key))
            else:
                seen[sig] = r
                unique.append(r)
        if len(unique) == 1:
            winners.append(unique[0])
            continue
        # 2. latest last_updated wins; a tie that still differs is a conflict
        if order_fn is None:
            for r in unique:
                q.add(r, "DUPLICATE_CONFLICT", f"{len(unique)} different rows for the same key", key=str(key))
            continue
        best = max(order_fn(r) for r in unique)
        top = [r for r in unique if order_fn(r) == best]
        if len(top) > 1:
            for r in top:
                q.add(r, "DUPLICATE_CONFLICT", "different rows with the same last_updated", key=str(key))
        else:
            winners.append(top[0])
        for r in unique:
            if r not in top:
                q.add(r, "DUPLICATE_SUPERSEDED", "a newer row for the same key is in this batch", key=str(key))
    return winners
