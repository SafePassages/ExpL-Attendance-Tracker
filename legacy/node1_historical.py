"""Node1: historical check — freeze closed years from Tableau.

Closed school years are aggregated across years into one file per table under
``outputs/historical/`` (e.g. ``outputs/historical/school_days.csv``). Each
closed year is immutable: years already present in the aggregate are never
rewritten, and newly closed years are appended. A year counts as closed when
today is past its last session day (June 30) plus the lag window.

Legacy per-year folders (``outputs/historical/<school_year>/``) are folded
into the aggregate and removed.
"""

from __future__ import annotations

import argparse
import shutil
from datetime import date
from pathlib import Path

import pandas as pd

from pipeline_common import (
    HISTORICAL_DIR,
    TABLE_SCHEMAS,
    academic_year_for,
    ensure_dirs,
    is_closed_year,
    log_node,
    pulled_at_stamp,
    read_tables,
    window_weeks,
    write_tables,
)
from tableau_tables import split_by_academic_year, tableau_folder_to_tables


def _legacy_year_dirs() -> list[Path]:
    return sorted(
        path
        for path in HISTORICAL_DIR.iterdir()
        if path.is_dir() and (path / "school_days.csv").is_file()
    )


def _years_in(tables: dict[str, pd.DataFrame]) -> set[str]:
    days = tables.get("school_days")
    if days is None or days.empty:
        return set()
    return {
        academic_year_for(day)
        for day in pd.to_datetime(days["date"]).dt.date.unique()
    }


def _concat(parts: list[dict[str, pd.DataFrame]]) -> dict[str, pd.DataFrame]:
    out: dict[str, pd.DataFrame] = {}
    for name in TABLE_SCHEMAS:
        frames = [part[name] for part in parts if name in part and not part[name].empty]
        out[name] = (
            pd.concat(frames, ignore_index=True)
            if frames
            else pd.DataFrame(columns=TABLE_SCHEMAS[name])
        )
    return out


def run(
    tableau_folder: Path | None = None,
    *,
    as_of: date | None = None,
    weeks: int | None = None,
) -> Path:
    ensure_dirs()
    as_of = as_of or date.today()
    weeks = window_weeks() if weeks is None else weeks
    log_node("node1", f"Historical check as of {as_of} (window {weeks}w)")

    # Already-frozen data: the aggregate plus any legacy per-year folders.
    legacy_dirs = _legacy_year_dirs()
    parts = [read_tables(HISTORICAL_DIR)]
    parts.extend(read_tables(path) for path in legacy_dirs)
    frozen = _concat(parts)
    frozen_years = _years_in(frozen)
    if legacy_dirs:
        log_node("node1", f"Folding {len(legacy_dirs)} legacy per-year folder(s) into the aggregate")

    raw_folder = tableau_folder
    if raw_folder is None:
        from tableau_main import download_dashboards

        raw_folder = download_dashboards("all")
    raw_folder = Path(raw_folder)

    tables = tableau_folder_to_tables(raw_folder, pulled_at=pulled_at_stamp())
    by_year = split_by_academic_year(tables)
    new_parts: list[dict[str, pd.DataFrame]] = []
    for year, sliced in sorted(by_year.items()):
        if year in frozen_years:
            log_node("node1", f"{year}: already frozen; skipping")
            continue
        if not is_closed_year(year, as_of, weeks):
            log_node("node1", f"{year}: not closed yet; skipping")
            continue
        new_parts.append(sliced)
        log_node("node1", f"{year}: adding to historical")

    if new_parts or legacy_dirs:
        combined = _concat([frozen, *new_parts])
        for name, frame in combined.items():
            key = [c for c in frame.columns if c not in ("source", "pulled_at")]
            combined[name] = frame.drop_duplicates(subset=key, keep="first")
        write_tables(HISTORICAL_DIR, combined)
        for path in legacy_dirs:
            shutil.rmtree(path)
        for name, frame in combined.items():
            log_node("node1", f"{name}: {len(frame)} rows -> {HISTORICAL_DIR / (name + '.csv')}")
    log_node("node1", f"Historical check done ({len(new_parts)} new year(s))")
    return HISTORICAL_DIR


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--tableau-folder", type=Path)
    parser.add_argument("--as-of", type=date.fromisoformat)
    parser.add_argument("--window-weeks", type=int)
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    run(args.tableau_folder, as_of=args.as_of, weeks=args.window_weeks)


if __name__ == "__main__":
    main()
