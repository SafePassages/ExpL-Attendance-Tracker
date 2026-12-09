"""Node3 gap check: flag expected program days with no/zero attendance.

Expected-to-run is ``program_enrollment > 0`` (the task.md assumption that
zero enrollment means the program did not run). Days listed in
``config/holidays.csv`` are excluded from flagging. Gaps inside the rolling
window are expected lag and are reported but not treated as actionable.
"""

from __future__ import annotations

from datetime import date

import pandas as pd

from pipeline_common import (
    GAP_REPORT_COLUMNS,
    load_holidays,
    parse_school_date_id,
    window_cutoff,
)


def compute_gap_report(
    tables: dict[str, pd.DataFrame],
    *,
    as_of: date,
    window_weeks: int,
) -> pd.DataFrame:
    enrollment = tables.get("program_enrollment")
    program = tables.get("attendance_by_program")
    school_days = tables.get("school_days")
    if enrollment is None or enrollment.empty:
        return pd.DataFrame(columns=GAP_REPORT_COLUMNS)

    cutoff = window_cutoff(as_of, window_weeks)
    holidays = load_holidays()

    attendance: dict[tuple[str, str], int] = {}
    if program is not None and not program.empty:
        for _, row in program.iterrows():
            key = (str(row["school_date_ID"]), str(row["program"]))
            attendance[key] = attendance.get(key, 0) + int(row.get("attendance_count") or 0)

    school_names: dict[str, tuple[str, str]] = {}
    if school_days is not None and not school_days.empty:
        for _, row in school_days.iterrows():
            school_names[str(row["school_date_ID"])] = (
                str(row.get("school_code") or ""),
                str(row.get("school_name") or ""),
            )

    rows: list[dict] = []
    for _, row in enrollment.iterrows():
        school_date = str(row["school_date_ID"])
        program_id = str(row["program"])
        try:
            school_code, day = parse_school_date_id(school_date)
        except ValueError:
            continue
        if day in holidays:
            continue
        enrolled = int(row.get("enrollment") or 0)
        present = attendance.get((school_date, program_id))
        in_window = day >= cutoff
        name = school_names.get(school_date, (school_code, ""))[1]

        gap_type = ""
        reason = ""
        if enrolled > 0 and present is None:
            gap_type = "missing_attendance"
            reason = "Enrollment > 0 but no attendance row"
        elif enrolled > 0 and present == 0:
            gap_type = "zero_attendance"
            reason = "Enrollment > 0 but attendance is zero"
        elif present is not None and enrolled == 0 and present > 0:
            gap_type = "attendance_with_zero_enrollment"
            reason = "Attendance > 0 with zero enrollment"
        elif present is not None and present > enrolled:
            gap_type = "attendance_above_enrollment"
            reason = "Attendance exceeds enrollment"
        if not gap_type:
            continue
        rows.append(
            {
                "school_date_ID": school_date,
                "school_code": school_code,
                "school_name": name,
                "date": day.isoformat(),
                "program": program_id,
                "enrollment": enrolled,
                "attendance": int(present) if present is not None else 0,
                "gap_type": gap_type,
                "in_window": in_window,
                "actionable": not in_window,
                "reason": reason,
            }
        )
    frame = pd.DataFrame(rows, columns=GAP_REPORT_COLUMNS)
    if not frame.empty:
        frame = frame.sort_values(["date", "school_code", "program"], kind="mergesort").reset_index(drop=True)
    return frame


def flagged_dates(gap: pd.DataFrame, *, as_of: date, window_weeks: int) -> list[date]:
    """Dates to pull from Aeries: actionable gaps plus the whole window."""
    cutoff = window_cutoff(as_of, window_weeks)
    dates = [cutoff]
    if not gap.empty:
        for raw in gap["date"].astype(str):
            try:
                dates.append(date.fromisoformat(raw))
            except ValueError:
                continue
    return sorted(set(dates))
