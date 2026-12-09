"""Node2: current school year from Tableau (overwritten each run).

Writes ``data/tableau_current/`` with the five fact tables filtered to the
current academic year, stamped ``source = tableau`` + ``pulled_at``.
"""

from __future__ import annotations

import argparse
from datetime import date
from pathlib import Path

from pipeline_common import (
    TABLEAU_CURRENT_DIR,
    current_academic_year,
    ensure_dirs,
    log_node,
    pulled_at_stamp,
    write_tables,
)
from tableau_tables import tableau_folder_to_tables


def run(tableau_folder: Path | None = None, *, as_of: date | None = None) -> Path:
    ensure_dirs()
    as_of = as_of or date.today()
    academic_year = current_academic_year(as_of)
    log_node("node2", f"Tableau current-year pull for {academic_year} as of {as_of}")

    raw_folder = tableau_folder
    if raw_folder is None:
        from tableau_main import download_dashboards

        raw_folder = download_dashboards("all")
    raw_folder = Path(raw_folder)

    stamp = pulled_at_stamp()
    tables = tableau_folder_to_tables(
        raw_folder, pulled_at=stamp, academic_year=academic_year
    )
    # Idempotent: overwrite the whole current-year folder.
    for name, frame in tables.items():
        log_node("node2", f"{name}: {len(frame)} rows")
    write_tables(TABLEAU_CURRENT_DIR, tables)
    log_node("node2", f"Wrote {TABLEAU_CURRENT_DIR} (raw: {raw_folder})")
    return TABLEAU_CURRENT_DIR


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--tableau-folder", type=Path)
    parser.add_argument("--as-of", type=date.fromisoformat)
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    run(args.tableau_folder, as_of=args.as_of)


if __name__ == "__main__":
    main()
