"""Node4: normalize Aeries to Tableau's format (the glue).

Reads the latest raw pull under ``data/aeries_raw/``, maps race codes to
Tableau labels via ``config/race_codes.csv``, generates ``school_date_ID``,
and writes ``data/aeries_normalized/`` with ``source = aeries``.
"""

from __future__ import annotations

import argparse
from pathlib import Path

from aeries_tables import aeries_folder_to_tables, latest_aeries_raw
from pipeline_common import (
    AERIES_NORMALIZED_DIR,
    AERIES_RAW_DIR,
    ensure_dirs,
    load_race_map,
    log_node,
    pulled_at_stamp,
    write_tables,
)


def run(aeries_raw: Path | None = None) -> Path:
    ensure_dirs()
    raw = Path(aeries_raw) if aeries_raw is not None else latest_aeries_raw(AERIES_RAW_DIR)
    if raw is None:
        raise SystemExit(f"No raw Aeries pull in {AERIES_RAW_DIR}; run node3 first")
    log_node("node4", f"Normalizing raw Aeries pull {raw}")

    race_map = load_race_map()
    tables, notes = aeries_folder_to_tables(
        raw, pulled_at=pulled_at_stamp(), race_map=race_map
    )
    for note in notes:
        log_node("node4", note)
    for name, frame in tables.items():
        log_node("node4", f"{name}: {len(frame)} rows")
    write_tables(AERIES_NORMALIZED_DIR, tables)
    log_node("node4", f"Wrote {AERIES_NORMALIZED_DIR}")
    return AERIES_NORMALIZED_DIR


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--aeries-raw", type=Path)
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    run(args.aeries_raw)


if __name__ == "__main__":
    main()
