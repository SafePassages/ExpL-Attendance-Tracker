"""Reshape raw Aeries pulls into the task.md fact tables (node4).

Input is a raw Aeries output folder as written by ``src/main.py``
(``session_days.csv``, ``attendance_by_grade.csv``,
``attendance_by_ethnicity.csv``), saved as-is by node3. Output matches the
Tableau shape except ``source = aeries``; Aeries race codes are mapped to
Tableau labels via ``config/race_codes.csv`` (``Hispanic = Y`` -> ``Latino``).
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd

from pipeline_common import (
    ENROLLMENT_COLUMNS,
    GRADE_COLUMNS,
    PROGRAM_COLUMNS,
    RACE_COLUMNS,
    SCHOOL_DAYS_COLUMNS,
    load_race_map,
    map_aeries_race,
    pulled_at_stamp,
    school_date_id,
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


def aeries_folder_to_tables(
    folder: Path,
    *,
    pulled_at: str | None = None,
    race_map: dict[str, str] | None = None,
) -> tuple[dict[str, pd.DataFrame], list[str]]:
    """Normalize one raw Aeries folder. Returns (tables, unmapped_notes)."""
    stamp = pulled_at or pulled_at_stamp()
    mapping = load_race_map() if race_map is None else race_map
    tables = _empty()
    notes: list[str] = []

    session_path = folder / "session_days.csv"
    if not session_path.is_file():
        raise SystemExit(f"No session_days.csv in Aeries raw folder: {folder}")
    sessions = pd.read_csv(session_path, keep_default_na=False)
    sessions["date"] = pd.to_datetime(sessions["date"], errors="coerce").dt.date
    sessions = sessions.dropna(subset=["date"]).copy()
    sessions = sessions[sessions["school_code"].astype(str).str.strip() != ""]
    sessions["school_date_ID"] = [
        school_date_id(code, day)
        for code, day in zip(
            sessions["school_code"].astype(str).str.strip(), sessions["date"]
        )
    ]
    sessions["program"] = sessions["program_id"].astype(str).str.strip()

    school_days = (
        sessions[["school_date_ID", "school_code", "school_name", "date"]]
        .drop_duplicates()
        .sort_values(["school_code", "date"], kind="mergesort")
    )
    school_days["date"] = pd.to_datetime(school_days["date"]).dt.strftime("%Y-%m-%d")
    tables["school_days"] = school_days[SCHOOL_DAYS_COLUMNS]

    program = (
        sessions.groupby(["school_date_ID", "program"], as_index=False)["present"]
        .sum()
        .rename(columns={"present": "attendance_count"})
        .query("attendance_count > 0")
        .assign(source="aeries", pulled_at=stamp)
    )
    program["attendance_count"] = program["attendance_count"].astype(int)
    tables["attendance_by_program"] = program.sort_values(
        ["school_date_ID", "program"], kind="mergesort"
    )[PROGRAM_COLUMNS]

    enrollment = (
        sessions.groupby(["school_date_ID", "program"], as_index=False)["enrolled"]
        .sum()
        .assign(source="aeries", pulled_at=stamp)
    )
    enrollment["enrolled"] = enrollment["enrolled"].fillna(0).astype(int)
    enrollment = enrollment.rename(columns={"enrolled": "enrollment"})
    tables["program_enrollment"] = enrollment.sort_values(
        ["school_date_ID", "program"], kind="mergesort"
    )[ENROLLMENT_COLUMNS]

    key_to_id = dict(
        zip(sessions["session_day_id"].astype(str), sessions["school_date_ID"].astype(str))
    )

    grade_path = folder / "attendance_by_grade.csv"
    if grade_path.is_file():
        grades = pd.read_csv(grade_path, keep_default_na=False)
        grades["school_date_ID"] = grades["session_day_id"].astype(str).map(key_to_id)
        grades = grades.dropna(subset=["school_date_ID"])
        grades["present"] = pd.to_numeric(grades["present"], errors="coerce").fillna(0).astype(int)
        grouped = (
            grades.groupby(["school_date_ID", "grade"], as_index=False)["present"]
            .sum()
            .rename(columns={"present": "attendance_count"})
            .query("attendance_count > 0")
            .assign(source="aeries", pulled_at=stamp)
        )
        tables["attendance_by_grade"] = grouped.sort_values(
            ["school_date_ID", "grade"], kind="mergesort"
        )[GRADE_COLUMNS]

    eth_path = folder / "attendance_by_ethnicity.csv"
    if eth_path.is_file():
        races = pd.read_csv(eth_path, keep_default_na=False)
        races["school_date_ID"] = races["session_day_id"].astype(str).map(key_to_id)
        races = races.dropna(subset=["school_date_ID"]).copy()
        races["present"] = pd.to_numeric(races["present"], errors="coerce").fillna(0).astype(int)
        races["race"] = [
            map_aeries_race(h, c, mapping)
            for h, c in zip(races["hispanic"].astype(str), races["race_code"].astype(str))
        ]
        unknown = sorted(races.loc[races["race"] == "Unknown", "race_code"].unique().tolist())
        if unknown:
            notes.append(f"Unmapped Aeries race codes -> Unknown: {', '.join(unknown)}")
        grouped = (
            races.groupby(["school_date_ID", "race"], as_index=False)["present"]
            .sum()
            .rename(columns={"present": "attendance_count"})
            .query("attendance_count > 0")
            .assign(source="aeries", pulled_at=stamp)
        )
        tables["attendance_by_race"] = grouped.sort_values(
            ["school_date_ID", "race"], kind="mergesort"
        )[RACE_COLUMNS]

    return tables, notes


def latest_aeries_raw(root: Path) -> Path | None:
    """Most recent ``data/aeries_raw/<run>/`` folder, if any."""
    if not root.is_dir():
        return None
    candidates = [p for p in root.iterdir() if p.is_dir() and (p / "session_days.csv").is_file()]
    if not candidates:
        # Allow a flat raw folder.
        if (root / "session_days.csv").is_file():
            return root
        return None
    return max(candidates, key=lambda p: p.stat().st_mtime)
