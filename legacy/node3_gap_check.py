"""Node3: gap check + raw Aeries pull.

Flags expected program days with no/zero attendance (see ``gap_check``),
writes ``reports/gap_report.csv``, then pulls Aeries for the flagged dates
plus the last N weeks and saves that pull as-is under
``data/aeries_raw/<run>/``.
"""

from __future__ import annotations

import argparse
import shutil
from datetime import date, datetime, timedelta
from pathlib import Path

from gap_check import compute_gap_report, flagged_dates
from pipeline_common import (
    AERIES_RAW_DIR,
    GAP_REPORT_COLUMNS,
    REPORTS_DIR,
    TABLEAU_CURRENT_DIR,
    ensure_dirs,
    log_node,
    read_tables,
    window_weeks,
    write_text_table,
)


def _copy_raw(src: Path, dest: Path) -> None:
    dest.mkdir(parents=True, exist_ok=True)
    for path in sorted(src.glob("*.csv")):
        shutil.copy2(path, dest / path.name)


def run(
    tableau_current: Path | None = None,
    aeries_folder: Path | None = None,
    *,
    as_of: date | None = None,
    weeks: int | None = None,
) -> Path:
    ensure_dirs()
    as_of = as_of or date.today()
    weeks = window_weeks() if weeks is None else weeks
    tableau_current = Path(tableau_current or TABLEAU_CURRENT_DIR)
    log_node("node3", f"Gap check as of {as_of} (window {weeks}w) on {tableau_current}")

    tables = read_tables(tableau_current)
    gap = compute_gap_report(tables, as_of=as_of, window_weeks=weeks)
    report_path = write_text_table(REPORTS_DIR, "gap_report", gap, GAP_REPORT_COLUMNS)
    actionable = int((gap["actionable"] == True).sum()) if not gap.empty else 0  # noqa: E712
    log_node("node3", f"Gap report: {len(gap)} rows ({actionable} actionable) -> {report_path}")

    dates = flagged_dates(gap, as_of=as_of, window_weeks=weeks)
    first_day = min(dates) if dates else as_of - timedelta(weeks=weeks)
    last_day = as_of - timedelta(days=1)
    log_node("node3", f"Aeries pull range {first_day} .. {last_day}")

    run_id = datetime.now().strftime("%Y-%m-%d_%H%M%S")
    raw_dest = AERIES_RAW_DIR / run_id
    if aeries_folder is not None:
        _copy_raw(Path(aeries_folder), raw_dest)
        log_node("node3", f"Copied raw Aeries pull {aeries_folder} -> {raw_dest}")
    else:
        from main import SCHOOL_YEAR_START, collect_aeries

        first_day = max(first_day, SCHOOL_YEAR_START)
        pulled = collect_aeries(first_day=first_day, last_day=last_day)
        _copy_raw(Path(pulled), raw_dest)
        log_node("node3", f"Raw Aeries pull {pulled} -> {raw_dest}")
    return raw_dest


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--tableau-current", type=Path)
    parser.add_argument("--aeries-folder", type=Path)
    parser.add_argument("--as-of", type=date.fromisoformat)
    parser.add_argument("--window-weeks", type=int)
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    run(args.tableau_current, args.aeries_folder, as_of=args.as_of, weeks=args.window_weeks)


if __name__ == "__main__":
    main()
