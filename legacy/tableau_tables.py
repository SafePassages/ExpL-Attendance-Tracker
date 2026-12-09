"""Convert Tableau crosstab downloads to the task.md fact tables.

Tableau ``WS - Daily Atten`` is per-school / per-session / per-day with a
``Group`` column driven by the *View by Group* parameter:

- ``All Students``  -> school-day totals, program attendance, enrollment
- ``Grade``         -> ``attendance_by_grade`` (``Grade K`` -> ``K``)
- ``Ethnicity``     -> ``attendance_by_race`` (Tableau's combined
  race/ethnicity labels; there is no separate Race option)

The new grain collapses sessions: ``school_date_ID`` is
``{school_code}-{yyyy}-{mm}-{dd}`` and grade/race tables carry no program
column. Zero-count breakdown rows are omitted (gap detection works on the
day/program total, not on synthesized zeros).
"""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pandas as pd

from pipeline_common import (
    ENROLLMENT_COLUMNS,
    GRADE_COLUMNS,
    PROGRAM_COLUMNS,
    RACE_COLUMNS,
    SCHOOL_DAYS_COLUMNS,
    academic_year_for,
    pulled_at_stamp,
    school_date_id,
)
from tableau_normalize import (
    BREAKDOWN_SUFFIXES,
    _dashboard_key,
    grade_from_group,
    is_totals_crosstab,
    load_base_frame,
)

TABLE_NAMES = (
    "school_days",
    "attendance_by_grade",
    "attendance_by_race",
    "attendance_by_program",
    "program_enrollment",
)


def _empty() -> dict[str, pd.DataFrame]:
    return {
        "school_days": pd.DataFrame(columns=SCHOOL_DAYS_COLUMNS),
        "attendance_by_grade": pd.DataFrame(columns=GRADE_COLUMNS),
        "attendance_by_race": pd.DataFrame(columns=RACE_COLUMNS),
        "attendance_by_program": pd.DataFrame(columns=PROGRAM_COLUMNS),
        "program_enrollment": pd.DataFrame(columns=ENROLLMENT_COLUMNS),
    }


def _filter_year(frame: pd.DataFrame, academic_year: str | None) -> pd.DataFrame:
    if academic_year is None or frame.empty:
        return frame
    return frame[frame["academic_year"] == academic_year].copy()


def tableau_folder_to_tables(
    folder: Path,
    *,
    pulled_at: str | None = None,
    academic_year: str | None = None,
) -> dict[str, pd.DataFrame]:
    """Normalize every Tableau crosstab in ``folder`` to the five fact tables."""
    stamp = pulled_at or pulled_at_stamp()
    tables = _empty()

    totals_frames: list[pd.DataFrame] = []
    grade_frames: list[pd.DataFrame] = []
    race_frames: list[pd.DataFrame] = []

    for path in sorted(folder.glob("*.csv")):
        dashboard = _dashboard_key(path)
        try:
            base = load_base_frame(path, dashboard)
        except Exception:
            continue
        if base.empty:
            continue
        if is_totals_crosstab(path):
            frame = base[base["group"].eq("All Students")].copy() if "group" in base else base
            totals_frames.append(frame)
        elif path.stem.endswith("__grade"):
            grade_frames.append(base)
        elif path.stem.endswith("__ethnicity"):
            race_frames.append(base)
        else:
            # Unknown suffix: treat like totals only when it has All Students.
            if base["group"].eq("All Students").any():
                totals_frames.append(base[base["group"].eq("All Students")].copy())

    if totals_frames:
        totals = pd.concat(totals_frames, ignore_index=True)
        totals = totals[totals["school_code"].astype(str).str.strip() != ""].copy()
        totals["academic_year"] = totals["date"].map(academic_year_for)
        totals = _filter_year(totals, academic_year)
        if not totals.empty:
            totals["school_date_ID"] = [
                school_date_id(code, day)
                for code, day in zip(totals["school_code"].astype(str), totals["date"])
            ]
            totals["program"] = totals["program_id"].astype(str).str.strip()

            school_days = (
                totals[["school_date_ID", "school_code", "school_name", "date"]]
                .drop_duplicates()
                .sort_values(["school_code", "date"], kind="mergesort")
            )
            school_days["date"] = pd.to_datetime(school_days["date"]).dt.strftime("%Y-%m-%d")
            tables["school_days"] = school_days[SCHOOL_DAYS_COLUMNS]

            program = (
                totals.groupby(["school_date_ID", "program"], as_index=False)["present"]
                .sum()
                .rename(columns={"present": "attendance_count"})
                .query("attendance_count > 0")
                .assign(source="tableau", pulled_at=stamp)
                .sort_values(["school_date_ID", "program"], kind="mergesort")
            )
            tables["attendance_by_program"] = program[PROGRAM_COLUMNS]

            enrollment = (
                totals.groupby(["school_date_ID", "program"], as_index=False)["enrolled"]
                .sum()
                .assign(source="tableau", pulled_at=stamp)
                .sort_values(["school_date_ID", "program"], kind="mergesort")
            )
            enrollment["enrollment"] = enrollment.pop("enrolled")
            enrollment["enrollment"] = enrollment["enrollment"].fillna(0).astype(int)
            tables["program_enrollment"] = enrollment[ENROLLMENT_COLUMNS]

    if grade_frames:
        grades = pd.concat(grade_frames, ignore_index=True)
        grades = grades[grades["school_code"].astype(str).str.strip() != ""].copy()
        grades["academic_year"] = grades["date"].map(academic_year_for)
        grades = _filter_year(grades, academic_year)
        if not grades.empty:
            grades["school_date_ID"] = [
                school_date_id(code, day)
                for code, day in zip(grades["school_code"].astype(str), grades["date"])
            ]
            grades["grade"] = grades["group"].map(grade_from_group)
            grades = grades[grades["group"].str.startswith("Grade", na=False)]
            grouped = (
                grades.groupby(["school_date_ID", "grade"], as_index=False)["present"]
                .sum()
                .rename(columns={"present": "attendance_count"})
                .query("attendance_count > 0")
                .assign(source="tableau", pulled_at=stamp)
            )
            tables["attendance_by_grade"] = grouped.sort_values(
                ["school_date_ID", "grade"], kind="mergesort"
            )[GRADE_COLUMNS]

    if race_frames:
        races = pd.concat(race_frames, ignore_index=True)
        races = races[races["school_code"].astype(str).str.strip() != ""].copy()
        races["academic_year"] = races["date"].map(academic_year_for)
        races = _filter_year(races, academic_year)
        if not races.empty:
            races["school_date_ID"] = [
                school_date_id(code, day)
                for code, day in zip(races["school_code"].astype(str), races["date"])
            ]
            races = races[
                races["group"].ne("")
                & races["group"].ne("All Students")
                & ~races["group"].str.startswith("Grade", na=False)
            ].rename(columns={"group": "race"})
            grouped = (
                races.groupby(["school_date_ID", "race"], as_index=False)["present"]
                .sum()
                .rename(columns={"present": "attendance_count"})
                .query("attendance_count > 0")
                .assign(source="tableau", pulled_at=stamp)
            )
            tables["attendance_by_race"] = grouped.sort_values(
                ["school_date_ID", "race"], kind="mergesort"
            )[RACE_COLUMNS]

    for name, frame in tables.items():
        if frame.empty:
            continue
    return tables


def split_by_academic_year(
    tables: dict[str, pd.DataFrame],
) -> dict[str, dict[str, pd.DataFrame]]:
    """Split fact tables into ``{school_year_label: {table: frame}}``."""
    days = tables.get("school_days")
    if days is None or days.empty:
        return {}
    days = days.copy()
    days["_date"] = pd.to_datetime(days["date"]).dt.date
    days["_year"] = days["_date"].map(academic_year_for)
    years = sorted(days["_year"].unique().tolist())
    out: dict[str, dict[str, pd.DataFrame]] = {}
    for year in years:
        ids = set(days.loc[days["_year"] == year, "school_date_ID"].astype(str))
        sliced: dict[str, pd.DataFrame] = {}
        for name, frame in tables.items():
            if frame.empty:
                sliced[name] = frame
            elif "school_date_ID" in frame.columns:
                sliced[name] = frame[frame["school_date_ID"].isin(ids)].copy()
            else:
                sliced[name] = frame
        out[year] = sliced
    return out
