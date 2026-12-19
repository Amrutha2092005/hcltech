"""Small hand-made input files for tests (the golden dataset). Same format as the real files."""
from datetime import date
from pathlib import Path

HEADERS = {
    "customers": ["cust_id", "cust_nm", "dob", "deceased", "married", "profession", "contact", "last_updated"],
    "current_accounts": ["cust_id", "acc_id", "prod_id", "open_date", "close_date", "last_updated"],
    "savings_accounts": ["cust_id", "acc_id", "prod_id", "open_date", "close_date", "maturity_date", "last_updated"],
    "loan_accounts": ["cust_id", "acc_id", "prod_id", "open_date", "close_date", "last_updated"],
    "products": ["prod_id", "produ_nm", "tariff"],
    "interest": ["tariff", "interest_rate"],
    "eligibility": ["rule_id", "condition", "tariff", "priority", "effective_from", "effective_to"],
}

PRODUCTS = [["PCA01", "Everyday Current", "4"], ["PSA01", "Classic Savings", "1"],
            ["PSA02", "Plus Savings", "2"], ["PSA03", "Premium Savings", "3"], ["PLN01", "Personal Loan", "4"]]
RATES = [["1", "1.0"], ["2", "1.1"], ["3", "1.2"], ["4", "0.5"], ["5", "0.6"], ["6", "2.0"], ["7", "2.1"]]
RULES = [["R01", "married = Y", "6", "20", "2026-12-01", ""],
         ["R02", "married = N", "1", "10", "2026-12-01", ""],
         ["R03", "age > 60", "7", "30", "2026-12-01", ""],
         ["R04", "distinct_active_products >= 3", "6", "25", "2026-12-01", ""]]


def write_file(folder, day, sections):
    """Write my_bank_DDMMYYYY121212.csv into folder. sections: {name: [[values], ...]}."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"my_bank_{day:%d%m%Y}121212.csv"
    lines = []
    for name, rows in sections.items():
        lines.append("|".join(["HEADER", name] + HEADERS[name]))
        lines += ["|".join(["DATA"] + list(r)) for r in rows]
        lines.append(f"TRAILER|{name}|{len(rows)}")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def base_day0(customers, current=(), savings=(), loans=()):
    return {"customers": list(customers), "current_accounts": list(current), "savings_accounts": list(savings),
            "loan_accounts": list(loans), "products": PRODUCTS, "interest": RATES, "eligibility": RULES}


def cust(cid, dob="1980-01-01", married="Y", deceased="N", lu="2026-12-16 08:00:00", name=None):
    return [cid, name or f"Name {cid}", dob, deceased, married, "Teacher", "9000000000", lu]


def sav(cid, acc, prod="PSA01", opened="2026-12-01", closed="", lu="2026-12-16 09:00:00"):
    return [cid, acc, prod, opened, closed, "", lu]


D0, D1, D2 = date(2026, 12, 16), date(2026, 12, 17), date(2026, 12, 18)
