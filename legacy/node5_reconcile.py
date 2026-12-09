"""Node5: reconcile and emit upserts.

Runs the sum checks, applies the window precedence rule, compares the
resolved result against ``state/last_upload/``, writes only new/changed
rows to ``outputs/upserts/``, updates the snapshot, and writes
``reports/reconciliation_report.csv``.
"""

from __future__ import annotations

import argparse
import shutil
from datetime import date
from pathlib import Path

from pipeline_common import (
    AERIES_NORMALIZED_DIR,
    LAST_UPLOAD_DIR,
    RECONCILIATION_COLUMNS,
    REPORTS_DIR,
    TABLEAU_CURRENT_DIR,
    UPSERTS_DIR,
    compare_frames,
    ensure_dirs,
    log_node,
    read_tables,
    window_weeks,
    write_tables,
    write_text_table,
)
from reconcile import reconcile_tables


def run(
    tableau_current: Path | None = None,
    aeries_normalized: Path | None = None,
    *,
    as_of: date | None = None,
    weeks: int | None = None,
) -> Path:
    ensure_dirs()
    as_of = as_of or date.today()
    weeks = window_weeks() if weeks is None else weeks
    tableau_current = Path(tableau_current or TABLEAU_CURRENT_DIR)
    aeries_normalized = Path(aeries_normalized or AERIES_NORMALIZED_DIR)
    log_node("node5", f"Reconcile as of {as_of} (window {weeks}w)")

    tableau = read_tables(tableau_current)
    aeries = read_tables(aeries_normalized)
    resolved, reconciliation = reconcile_tables(
        tableau, aeries, as_of=as_of, window_weeks=weeks
    )
    report_path = write_text_table(
        REPORTS_DIR, "reconciliation_report", reconciliation, RECONCILIATION_COLUMNS
    )
    log_node("node5", f"Reconciliation report: {len(reconciliation)} rows -> {report_path}")

    # Upserts: only new/changed vs the last-upload snapshot.
    # Snapshot is updated when node5 finishes (before the Creator upload
    # is confirmed) — see task.md open items; revisit if uploads need
    # confirm-gated snapshots.
    previous = read_tables(LAST_UPLOAD_DIR)
    total_upserts = 0
    for name, frame in resolved.items():
        changed = compare_frames(previous.get(name), frame, name) if frame is not None else frame
        if changed is None:
            continue
        # Always rewrite the upsert file so a table with no changes does
        # not keep a stale file from a previous run.
        bump = changed.copy()
        bump.to_csv(UPSERTS_DIR / f"{name}.csv", index=False)
        total_upserts += len(bump)
        log_node("node5", f"Upsert {name}: {len(bump)} new/changed rows")
    log_node("node5", f"Total upsert rows: {total_upserts}")

    # Update snapshot to the resolved result.
    write_tables(LAST_UPLOAD_DIR, resolved)
    log_node("node5", f"Updated snapshot in {LAST_UPLOAD_DIR}")
    return UPSERTS_DIR


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--tableau-current", type=Path)
    parser.add_argument("--aeries-normalized", type=Path)
    parser.add_argument("--as-of", type=date.fromisoformat)
    parser.add_argument("--window-weeks", type=int)
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    run(args.tableau_current, args.aeries_normalized, as_of=args.as_of, weeks=args.window_weeks)


if __name__ == "__main__":
    main()
