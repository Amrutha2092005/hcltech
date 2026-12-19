"""Bronze: load one daily file exactly as received.

The file has seven sections. Each section starts with a HEADER line, has DATA lines and ends
with a TRAILER line that states how many DATA lines it holds:

    HEADER|customers|cust_id|cust_nm|...
    DATA|C00001|Vikram Sinha|...
    TRAILER|customers|253

Every value is kept as text. Each row gets lineage: batch_id, business_date, source_file,
source_line, ingested_at and row_hash. Bronze is never changed after loading, so a replay
of the same batch reuses the stored rows instead of loading them again.
"""
import hashlib
from datetime import datetime
from pathlib import Path

from src.db import BRONZE

SECTION_TABLE = {
    "customers": "brz_customers",
    "current_accounts": "brz_current_accounts",
    "savings_accounts": "brz_savings_accounts",
    "loan_accounts": "brz_loan_accounts",
    "products": "brz_products",
    "interest": "brz_interest",
    "eligibility": "brz_eligibility",
}


class FileFormatError(Exception):
    """The file cannot be trusted (unknown section, wrong column count, trailer mismatch)."""


def _source_columns(table):
    cols = [c.strip() for c in BRONZE[table].replace("\n", " ").split(",") if c.strip()]
    return [c.split()[0] for c in cols]


def parse_file(path):
    """Return {section: {"columns": [...], "rows": [(line_no, [values])], "trailer": n}}."""
    sections, current = {}, None
    with open(path, encoding="utf-8-sig") as f:
        for line_no, raw in enumerate(f, start=1):
            line = raw.rstrip("\r\n")
            if not line.strip():
                continue
            parts = line.split("|")
            kind = parts[0]
            if kind == "HEADER":
                name = parts[1]
                if name not in SECTION_TABLE:
                    raise FileFormatError(f"line {line_no}: unknown section '{name}'")
                expected = _source_columns(SECTION_TABLE[name])
                if parts[2:] != expected:
                    raise FileFormatError(f"line {line_no}: {name} columns {parts[2:]} != {expected}")
                current = sections.setdefault(name, {"columns": expected, "rows": [], "trailer": None})
            elif kind == "DATA":
                if current is None:
                    raise FileFormatError(f"line {line_no}: DATA before any HEADER")
                values = parts[1:]
                if len(values) != len(current["columns"]):
                    raise FileFormatError(f"line {line_no}: expected {len(current['columns'])} values, got {len(values)}")
                current["rows"].append((line_no, values))
            elif kind == "TRAILER":
                name, count = parts[1], int(parts[2])
                sections[name]["trailer"] = count
                current = None
            else:
                raise FileFormatError(f"line {line_no}: unknown record type '{kind}'")
    for name, s in sections.items():
        if s["trailer"] is None:
            raise FileFormatError(f"section {name}: TRAILER missing (file may be cut off)")
        if s["trailer"] != len(s["rows"]):
            raise FileFormatError(f"section {name}: TRAILER says {s['trailer']} rows, file has {len(s['rows'])}")
    return sections


def row_hash(values):
    return hashlib.sha256("|".join(values).encode("utf-8")).hexdigest()


def already_ingested(con, batch_id):
    return any(
        con.execute(f"SELECT 1 FROM {t} WHERE batch_id = ? LIMIT 1", [batch_id]).fetchone()
        for t in SECTION_TABLE.values()
    )


def ingest(con, path, batch_id, business_date):
    """Load the file into the brz_ tables. Returns {section: row_count} and trailer counts."""
    sections = parse_file(path)
    counts = {name: len(s["rows"]) for name, s in sections.items()}
    if already_ingested(con, batch_id):
        # Replay: bronze is immutable, the stored copy is reused.
        return counts, {n: s["trailer"] for n, s in sections.items()}, True

    now = datetime.now()
    source_file = Path(path).name
    for name, s in sections.items():
        table = SECTION_TABLE[name]
        cols = s["columns"] + ["batch_id", "business_date", "source_file", "source_line", "ingested_at", "row_hash"]
        rows = [
            list(values) + [batch_id, business_date, source_file, line_no, now, row_hash(values)]
            for line_no, values in s["rows"]
        ]
        if rows:
            placeholders = ",".join(["?"] * len(cols))
            con.executemany(f"INSERT INTO {table} ({','.join(cols)}) VALUES ({placeholders})", rows)
    return counts, {n: s["trailer"] for n, s in sections.items()}, False
