"""Warehouse connection and every table definition (the team's shared table formats).

Owner: Mukesh. Nobody changes a table here without telling the whole team.

Run once to create the warehouse:
    python -m src.db            # create any missing tables
    python -m src.db --reset    # drop everything and start again (development only)
"""
import argparse
import os

import duckdb

DEFAULT_DB_PATH = os.environ.get("WAREHOUSE_PATH", "warehouse.duckdb")
OPEN_END = "9999-12-31"  # effective_to for the current version of a record

# Lineage columns added to every bronze row.
_LINEAGE = """
    batch_id       VARCHAR NOT NULL,
    business_date  DATE    NOT NULL,
    source_file    VARCHAR NOT NULL,
    source_line    INTEGER NOT NULL,
    ingested_at    TIMESTAMP NOT NULL,
    row_hash       VARCHAR NOT NULL
"""

# ---------------------------------------------------------------- bronze
# Raw copy of each file section. Every source value is kept as text, exactly as received.
BRONZE = {
    "brz_customers": """
        cust_id VARCHAR, cust_nm VARCHAR, dob VARCHAR, deceased VARCHAR, married VARCHAR,
        profession VARCHAR, contact VARCHAR, last_updated VARCHAR,""",
    "brz_current_accounts": """
        cust_id VARCHAR, acc_id VARCHAR, prod_id VARCHAR, open_date VARCHAR,
        close_date VARCHAR, last_updated VARCHAR,""",
    "brz_savings_accounts": """
        cust_id VARCHAR, acc_id VARCHAR, prod_id VARCHAR, open_date VARCHAR,
        close_date VARCHAR, maturity_date VARCHAR, last_updated VARCHAR,""",
    "brz_loan_accounts": """
        cust_id VARCHAR, acc_id VARCHAR, prod_id VARCHAR, open_date VARCHAR,
        close_date VARCHAR, last_updated VARCHAR,""",
    "brz_products": """
        prod_id VARCHAR, produ_nm VARCHAR, tariff VARCHAR,""",
    "brz_interest": """
        tariff VARCHAR, interest_rate VARCHAR,""",
    "brz_eligibility": """
        rule_id VARCHAR, condition VARCHAR, tariff VARCHAR, priority VARCHAR,
        effective_from VARCHAR, effective_to VARCHAR,""",
}

# ---------------------------------------------------------------- audit
AUDIT = {
    "batch_audit": """
        batch_id          VARCHAR PRIMARY KEY,
        business_date     DATE NOT NULL,
        source_file       VARCHAR NOT NULL,
        status            VARCHAR NOT NULL,      -- RUNNING / SUCCESS / FAILED
        rows_in           INTEGER,
        trailer_counts    VARCHAR,               -- JSON: section -> count from TRAILER
        rows_loaded       INTEGER,
        rows_quarantined  INTEGER,
        started_at        TIMESTAMP,
        finished_at       TIMESTAMP""",
    "step_log": """
        batch_id     VARCHAR NOT NULL,
        step         VARCHAR NOT NULL,
        attempt      INTEGER NOT NULL,
        status       VARCHAR NOT NULL,           -- SUCCESS / FAILED
        rows_in      INTEGER,
        rows_out     INTEGER,
        message      VARCHAR,
        started_at   TIMESTAMP,
        finished_at  TIMESTAMP""",
}

# ---------------------------------------------------------------- silver
SILVER = {
    "dim_customer": f"""
        customer_sk          BIGINT PRIMARY KEY,
        cust_id              VARCHAR NOT NULL,
        cust_nm              VARCHAR,
        dob                  DATE,
        married              VARCHAR,            -- Y / N / NULL
        deceased             VARCHAR,            -- Y / N
        profession           VARCHAR,
        contact              VARCHAR,
        attr_hash            VARCHAR NOT NULL,   -- excludes last_updated (decision A14)
        source_last_updated  TIMESTAMP,
        effective_from       DATE NOT NULL,
        effective_to         DATE NOT NULL DEFAULT DATE '{OPEN_END}',
        is_current           BOOLEAN NOT NULL,
        batch_id             VARCHAR NOT NULL""",
    "dim_account": f"""
        account_sk           BIGINT PRIMARY KEY,
        acc_id               VARCHAR NOT NULL,
        account_type         VARCHAR NOT NULL,   -- current / savings / loan
        prod_id              VARCHAR NOT NULL,
        open_date            DATE NOT NULL,
        close_date           DATE,
        maturity_date        DATE,
        attr_hash            VARCHAR NOT NULL,
        source_last_updated  TIMESTAMP,
        effective_from       DATE NOT NULL,
        effective_to         DATE NOT NULL DEFAULT DATE '{OPEN_END}',
        is_current           BOOLEAN NOT NULL,
        batch_id             VARCHAR NOT NULL""",
    "account_holder": f"""
        acc_id          VARCHAR NOT NULL,
        cust_id         VARCHAR NOT NULL,
        effective_from  DATE NOT NULL,
        effective_to    DATE NOT NULL DEFAULT DATE '{OPEN_END}',
        is_current      BOOLEAN NOT NULL,
        batch_id        VARCHAR NOT NULL""",
    "dim_product": f"""
        prod_id         VARCHAR NOT NULL,
        product_name    VARCHAR,
        account_type    VARCHAR,                 -- current / savings / loan (from prefix)
        default_tariff  VARCHAR NOT NULL,
        effective_from  DATE NOT NULL,
        effective_to    DATE NOT NULL DEFAULT DATE '{OPEN_END}',
        is_current      BOOLEAN NOT NULL,
        batch_id        VARCHAR NOT NULL""",
    "interest_rate_history": f"""
        tariff          VARCHAR NOT NULL,
        interest_rate   DECIMAL(6,3) NOT NULL,   -- annual percentage, e.g. 1.150
        effective_from  DATE NOT NULL,
        effective_to    DATE NOT NULL DEFAULT DATE '{OPEN_END}',
        is_current      BOOLEAN NOT NULL,
        batch_id        VARCHAR NOT NULL""",
    "eligibility_rule": f"""
        rule_id         VARCHAR NOT NULL,
        condition       VARCHAR NOT NULL,
        tariff          VARCHAR NOT NULL,
        priority        INTEGER NOT NULL,        -- highest number wins (decision A1)
        effective_from  DATE NOT NULL,
        effective_to    DATE NOT NULL DEFAULT DATE '{OPEN_END}',
        batch_id        VARCHAR NOT NULL""",
    "dq_exceptions": """
        batch_id       VARCHAR NOT NULL,
        business_date  DATE NOT NULL,
        source_file    VARCHAR NOT NULL,
        source_line    INTEGER,
        section        VARCHAR NOT NULL,
        record_key     VARCHAR,
        check_name     VARCHAR NOT NULL,         -- e.g. INVALID_DOB, STALE_UPDATE
        reason         VARCHAR NOT NULL,
        raw_record     VARCHAR,
        logged_at      TIMESTAMP NOT NULL""",
}

# ---------------------------------------------------------------- gold
GOLD = {
    "fact_customer_tariff_daily": """
        as_of_date      DATE NOT NULL,
        cust_id         VARCHAR NOT NULL,
        applied_tariff  VARCHAR,
        winning_rule    VARCHAR,                 -- R01..R04, DEFAULT or DECEASED
        rejected_rules  VARCHAR,                 -- JSON list of {rule, reason}
        floor_applied   BOOLEAN NOT NULL DEFAULT FALSE,
        batch_id        VARCHAR NOT NULL""",
    "fact_savings_pricing_daily": """
        as_of_date      DATE NOT NULL,
        cust_id         VARCHAR NOT NULL,
        acc_id          VARCHAR NOT NULL,
        prod_id         VARCHAR NOT NULL,
        default_tariff  VARCHAR NOT NULL,
        applied_tariff  VARCHAR NOT NULL,
        effective_rate  DECIMAL(6,3) NOT NULL,
        winning_rule    VARCHAR,
        batch_id        VARCHAR NOT NULL""",
    "fact_loan_pricing_daily": """
        as_of_date      DATE NOT NULL,
        cust_id         VARCHAR NOT NULL,
        acc_id          VARCHAR NOT NULL,
        prod_id         VARCHAR NOT NULL,
        tariff          VARCHAR NOT NULL,
        effective_rate  DECIMAL(6,3) NOT NULL,
        batch_id        VARCHAR NOT NULL""",
    # ---- the three report tables (added for outputs O3, O4, O5; one set of rows per as_of_date)
    "rpt_customer_acquisition_30d": """
        as_of_date                   DATE NOT NULL,
        report_date                  DATE NOT NULL,
        new_customers                INTEGER NOT NULL,
        rolling_total                INTEGER NOT NULL,
        new_savings_customers        INTEGER NOT NULL,
        new_multi_product_customers  INTEGER NOT NULL,
        batch_id                     VARCHAR NOT NULL""",
    "rpt_tariff_product_distribution": """
        as_of_date              DATE NOT NULL,
        account_type            VARCHAR NOT NULL,
        prod_id                 VARCHAR NOT NULL,
        tariff                  VARCHAR NOT NULL,
        customers               INTEGER NOT NULL,   -- distinct cust_id
        accounts                INTEGER NOT NULL,   -- distinct acc_id (a joint account counts once)
        preferential_customers  INTEGER NOT NULL,
        batch_id                VARCHAR NOT NULL""",
    "rpt_preferential_cost_30d": """
        as_of_date          DATE NOT NULL,
        report_date         DATE NOT NULL,
        tariff              VARCHAR NOT NULL,      -- applied tariff
        prod_id             VARCHAR NOT NULL,      -- savings product
        eligible_customers  INTEGER NOT NULL,
        accounts            INTEGER NOT NULL,
        balance_source      VARCHAR NOT NULL,      -- 'assumed' or 'balance_file'
        standard_cost       DECIMAL(18,4) NOT NULL,
        preferential_cost   DECIMAL(18,4) NOT NULL,
        incremental_cost    DECIMAL(18,4) NOT NULL,
        batch_id            VARCHAR NOT NULL""",
}

SEQUENCES = ["seq_customer_sk", "seq_account_sk"]


def all_tables():
    """Every table name, grouped by layer."""
    return {"bronze": list(BRONZE), "audit": list(AUDIT), "silver": list(SILVER), "gold": list(GOLD)}


def connect(path=DEFAULT_DB_PATH):
    """Open the warehouse. Every module should get its connection from here."""
    return duckdb.connect(path)


def create_all(con):
    """Create every sequence and table that does not exist yet. Safe to run repeatedly."""
    for seq in SEQUENCES:
        con.execute(f"CREATE SEQUENCE IF NOT EXISTS {seq} START 1")
    for name, cols in BRONZE.items():
        con.execute(f"CREATE TABLE IF NOT EXISTS {name} ({cols}{_LINEAGE})")
    for group in (AUDIT, SILVER, GOLD):
        for name, cols in group.items():
            con.execute(f"CREATE TABLE IF NOT EXISTS {name} ({cols})")


def drop_all(con):
    """Remove every table and sequence. Development use only."""
    for layer in all_tables().values():
        for name in layer:
            con.execute(f"DROP TABLE IF EXISTS {name}")
    for seq in SEQUENCES:
        con.execute(f"DROP SEQUENCE IF EXISTS {seq}")


def main():
    parser = argparse.ArgumentParser(description="Create the warehouse tables.")
    parser.add_argument("--reset", action="store_true", help="drop everything first (development only)")
    parser.add_argument("--path", default=DEFAULT_DB_PATH, help="warehouse file path")
    args = parser.parse_args()

    con = connect(args.path)
    if args.reset:
        drop_all(con)
    create_all(con)

    existing = {r[0] for r in con.execute("SELECT table_name FROM information_schema.tables").fetchall()}
    print(f"Warehouse: {args.path}")
    for layer, names in all_tables().items():
        ok = [n for n in names if n in existing]
        print(f"  {layer:<7} {len(ok)}/{len(names)} tables: {', '.join(ok)}")
    con.close()


if __name__ == "__main__":
    main()