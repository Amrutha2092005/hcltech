"""Data quality helpers: parsing, checks and the quarantine table (dq_exceptions).

Nothing disappears silently. A row that fails a check is written to dq_exceptions with a
check_name and a reason. Checks whose name starts with WARN_ are warnings: the row is still
loaded, the problem is only recorded.

Every section is reconciled: rows in = rows loaded + rows quarantined.
"""
import re
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

WARN = "WARN_"


@dataclass
class Batch:
    con: object
    batch_id: str
    business_date: date
    source_file: str
    settings: dict
    stats: dict = field(default_factory=dict)   # section -> {"in", "loaded", "quarantined"}


def parse_date(s):
    if s is None or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", s.strip()):
        return None
    try:
        return date.fromisoformat(s.strip())
    except ValueError:            # e.g. 1980-02-30
        return None


def parse_ts(s):
    try:
        return datetime.strptime(s.strip(), "%Y-%m-%d %H:%M:%S")
    except (ValueError, AttributeError):
        return None


def parse_decimal(s):
    try:
        v = Decimal(s.strip())
        return v if v.is_finite() else None
    except (InvalidOperation, AttributeError):
        return None


def blank(s):
    return s is None or s.strip() == ""


def bronze_rows(con, table, batch_id, columns):
    """The rows of one section of one batch, as dicts, in file order."""
    cols = columns + ["source_line", "row_hash"]
    data = con.execute(
        f"SELECT {','.join(cols)} FROM {table} WHERE batch_id = ? ORDER BY source_line", [batch_id]
    ).fetchall()
    return [dict(zip(cols, r)) for r in data]


class Quarantine:
    """Collects the exceptions of one section, then writes them in one go."""

    def __init__(self, batch, section, columns):
        self.batch, self.section, self.columns = batch, section, columns
        self.items = []

    def add(self, row, check, reason, key=None):
        raw = "|".join("" if row.get(c) is None else str(row.get(c)) for c in self.columns)
        self.items.append((row.get("source_line"), key, check, reason, raw))

    def bad_lines(self):
        """Lines that were quarantined (warnings do not count)."""
        return {i[0] for i in self.items if not i[2].startswith(WARN)}

    def write(self):
        b = self.batch
        b.con.execute(
            "DELETE FROM dq_exceptions WHERE batch_id = ? AND section = ?", [b.batch_id, self.section]
        )
        now = datetime.now()
        if self.items:
            b.con.executemany(
                "INSERT INTO dq_exceptions VALUES (?,?,?,?,?,?,?,?,?,?)",
                [(b.batch_id, b.business_date, b.source_file, line, self.section, key, check, reason, raw, now)
                 for line, key, check, reason, raw in self.items],
            )


def reconcile(batch, section, rows_in, loaded_lines, q):
    """Record and check: rows in = rows loaded + rows quarantined, with no row counted twice."""
    bad = q.bad_lines()
    overlap = bad & set(loaded_lines)
    if overlap:
        raise AssertionError(f"{section}: lines both loaded and quarantined: {sorted(overlap)[:5]}")
    stats = {"in": rows_in, "loaded": len(loaded_lines), "quarantined": len(bad)}
    if stats["in"] != stats["loaded"] + stats["quarantined"]:
        raise AssertionError(f"{section}: reconciliation failed {stats}")
    batch.stats[section] = stats
    return stats
