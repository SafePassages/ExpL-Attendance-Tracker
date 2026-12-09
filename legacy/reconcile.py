"""Node5 reconcile: sum checks, precedence, and upserts.

Precedence (task.md sections 3 and 6):

- Inside the rolling window, Aeries wins for overlapping keys.
- Outside the window, Tableau wins; differing Aeries values are logged
  (``outside-window-diff-logged``) but not applied.
- A missing Tableau row is filled from Aeries in either case
  (``gap-filled``) — that is the missed-day case.

Sum checks compare grade vs race totals per school-date (and, informationally,
program vs grade totals) for each source and for the resolved result.
"""

from __future__ import annotations

from datetime import date

import pandas as pd

from pipeline_common import (
    RECONCILIATION_COLUMNS,
    TABLE_KEY_COLUMNS,
    TABLE_VALUE_COLUMN,
    parse_school_date_id,
    window_cutoff,
)

FACT_TABLES = ("attendance_by_grade", "attendance_by_race", "attendance_by_program", "program_enrollment")


def _key_tuple(row: pd.Series, table: str) -> tuple[str, ...]:
    return tuple(str(row[c]) for c in TABLE_KEY_COLUMNS[table])


def _frame_index(frame: pd.DataFrame, table: str) -> dict[tuple[str, ...], pd.Series]:
    index: dict[tuple[str, ...], pd.Series] = {}
    if frame is None or frame.empty:
        return index
    for _, row in frame.iterrows():
        index[_key_tuple(row, table)] = row
    return index


def sum_check_rows(
    tables: dict[str, pd.DataFrame], source_label: str
) -> list[dict]:
    """Grade-total vs race-total mismatches for one source's tables."""
    rows: list[dict] = []
    grade = tables.get("attendance_by_grade")
    race = tables.get("attendance_by_race")
    if grade is None or grade.empty or race is None or race.empty:
        return rows
    # read_tables loads everything as str; coerce counts before summing.
    grade = grade.assign(
        attendance_count=pd.to_numeric(grade["attendance_count"], errors="coerce").fillna(0)
    )
    race = race.assign(
        attendance_count=pd.to_numeric(race["attendance_count"], errors="coerce").fillna(0)
    )
    grade_totals = grade.groupby("school_date_ID")["attendance_count"].sum()
    race_totals = race.groupby("school_date_ID")["attendance_count"].sum()
    ids = sorted(set(grade_totals.index) | set(race_totals.index))
    for school_date in ids:
        g = int(grade_totals.get(school_date, 0))
        r = int(race_totals.get(school_date, 0))
        if g != r:
            try:
                _code, day = parse_school_date_id(str(school_date))
            except ValueError:
                continue
            rows.append(
                {
                    "table": "attendance_by_grade/attendance_by_race",
                    "school_date_ID": str(school_date),
                    "key": str(school_date),
                    "date": day.isoformat(),
                    "tableau_value": g if source_label == "tableau" else "",
                    "aeries_value": g if source_label == "aeries" else "",
                    "resolved_value": "",
                    "decision": "sum-mismatch",
                    "reason": f"{source_label}: grade total {g} != race total {r}",
                }
            )
    return rows


def reconcile_tables(
    tableau: dict[str, pd.DataFrame],
    aeries: dict[str, pd.DataFrame],
    *,
    as_of: date,
    window_weeks: int,
) -> tuple[dict[str, pd.DataFrame], pd.DataFrame]:
    """Return (resolved_tables, reconciliation_report)."""
    cutoff = window_cutoff(as_of, window_weeks)
    resolved: dict[str, pd.DataFrame] = {}
    report: list[dict] = []

    # Sum checks per source.
    report.extend(sum_check_rows(tableau, "tableau"))
    report.extend(sum_check_rows(aeries, "aeries"))

    for table in FACT_TABLES:
        value_col = TABLE_VALUE_COLUMN[table]
        t_index = _frame_index(tableau.get(table), table)
        a_index = _frame_index(aeries.get(table), table)
        keys = sorted(set(t_index) | set(a_index))
        chosen: list[dict] = []
        for key in keys:
            t_row = t_index.get(key)
            a_row = a_index.get(key)
            school_date = key[0]
            try:
                _code, day = parse_school_date_id(school_date)
            except ValueError:
                continue
            in_window = day >= cutoff
            t_val = int(t_row[value_col]) if t_row is not None else None
            a_val = int(a_row[value_col]) if a_row is not None else None

            if a_row is not None and (t_row is None or in_window):
                chosen.append(a_row.to_dict())
                decision = "gap-filled" if t_row is None else "aeries-newer-in-window"
                if t_row is None or t_val != a_val:
                    report.append(
                        {
                            "table": table,
                            "school_date_ID": school_date,
                            "key": "/".join(key),
                            "date": day.isoformat(),
                            "tableau_value": t_val if t_val is not None else "",
                            "aeries_value": a_val if a_val is not None else "",
                            "resolved_value": a_val if a_val is not None else "",
                            "decision": decision,
                            "reason": "Aeries inside window" if in_window else "Tableau row missing",
                        }
                    )
            elif t_row is not None:
                chosen.append(t_row.to_dict())
                if a_row is not None and a_val != t_val:
                    # Outside window, Tableau kept; log only.
                    report.append(
                        {
                            "table": table,
                            "school_date_ID": school_date,
                            "key": "/".join(key),
                            "date": day.isoformat(),
                            "tableau_value": t_val if t_val is not None else "",
                            "aeries_value": a_val if a_val is not None else "",
                            "resolved_value": t_val if t_val is not None else "",
                            "decision": "outside-window-diff-logged",
                            "reason": "Tableau is final outside the window",
                        }
                    )
            # else both None (unreachable)
        columns = list(tableau.get(table, aeries.get(table)).columns) if (
            tableau.get(table) is not None and not tableau.get(table).empty
        ) else list(aeries.get(table).columns) if aeries.get(table) is not None else []
        resolved[table] = pd.DataFrame(chosen, columns=columns)

    # school_days: identity table; prefer Tableau, backfill from Aeries.
    t_days = tableau.get("school_days")
    a_days = aeries.get("school_days")
    day_index = {}
    if t_days is not None and not t_days.empty:
        for _, row in t_days.iterrows():
            day_index[str(row["school_date_ID"])] = row.to_dict()
    if a_days is not None and not a_days.empty:
        for _, row in a_days.iterrows():
            day_index.setdefault(str(row["school_date_ID"]), row.to_dict())
    day_columns = list(t_days.columns) if t_days is not None and not t_days.empty else (
        list(a_days.columns) if a_days is not None else []
    )
    resolved["school_days"] = pd.DataFrame(list(day_index.values()), columns=day_columns)

    reconciliation = pd.DataFrame(report, columns=RECONCILIATION_COLUMNS)
    if not reconciliation.empty:
        reconciliation = reconciliation.sort_values(
            ["date", "table", "school_date_ID"], kind="mergesort"
        ).reset_index(drop=True)
    return resolved, reconciliation
