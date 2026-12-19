"""Settings and input-file discovery. Every module reads settings from here."""
import os
import re
from datetime import date
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
SETTINGS_PATH = ROOT / "config" / "settings.yaml"

# my_bank_DDMMYYYYHHMMSS.csv  ->  business date DD-MM-YYYY
FILE_RE = re.compile(r"^my_bank_(\d{2})(\d{2})(\d{4})(\d{6})\.csv$")


def load_settings(path=SETTINGS_PATH):
    with open(path, encoding="utf-8") as f:
        s = yaml.safe_load(f)
    if os.environ.get("WAREHOUSE_PATH"):
        s["warehouse_path"] = os.environ["WAREHOUSE_PATH"]
    if os.environ.get("INPUT_DIR"):
        s["input_dir"] = os.environ["INPUT_DIR"]
    return s


def resolve_path(p):
    p = Path(p)
    return p if p.is_absolute() else ROOT / p


def business_date_of(path):
    """Business date taken from the file name. Raises if the name does not match."""
    m = FILE_RE.match(Path(path).name)
    if not m:
        raise ValueError(f"File name does not match my_bank_DDMMYYYYHHMMSS.csv: {path}")
    dd, mm, yyyy, _ = m.groups()
    return date(int(yyyy), int(mm), int(dd))


def batch_id_of(path):
    """Deterministic batch id (the file name stem), so a replay keeps the same identity."""
    return Path(path).stem


def input_files(input_dir):
    """All input files in business-date order. Day 0 is the first one."""
    d = resolve_path(input_dir)
    files = [p for p in d.glob("my_bank_*.csv") if FILE_RE.match(p.name)]
    return sorted(files, key=lambda p: (business_date_of(p), p.name))
