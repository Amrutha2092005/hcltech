"""Check the input folder before a run: file names, sections, columns and trailer counts.

    python -m scripts.validate_inputs            # uses input_dir from config/settings.yaml
    python -m scripts.validate_inputs some/folder
"""
import sys

from src.bronze.ingest import FileFormatError, parse_file
from src.config import business_date_of, input_files, load_settings


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    folder = argv[0] if argv else load_settings()["input_dir"]
    files = input_files(folder)
    if not files:
        print(f"No my_bank_DDMMYYYYHHMMSS.csv files in {folder}. Real-data tests will be skipped.")
        return 0
    ok = True
    for day, f in enumerate(files):
        try:
            sections = parse_file(f)
            summary = ", ".join(f"{k} {len(v['rows'])}" for k, v in sections.items())
            print(f"Day {day}  {business_date_of(f)}  {f.name}: OK  ({summary})")
        except FileFormatError as e:
            ok = False
            print(f"Day {day}  {f.name}: PROBLEM  {e}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
