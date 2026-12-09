"""Compile Tableau (+ optional Aeries) into a single session-day table.

historical: Tableau is the source of truth for all years in the download.
latest: Tableau for the current school year, with Aeries overlaid on the past
`recent_days` and on suspicious Tableau zeros (present == 0 while Aeries > 0).

Also writes attendance_by_grade / attendance_by_ethnicity from Tableau
View by Group crosstabs when those files are present in the download folder.
"""

from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path

import pandas as pd

from tableau_normalize import (
    COMPILED_COLUMNS,
    ETHNICITY_COLUMNS,
    GRADE_COLUMNS,
    aeries_session_days_to_compiled,
    normalize_ethnicity_folder,
    normalize_folder,
    normalize_grade_folder,
    row_key,
)


def write_compiled(folder: Path, frame: pd.DataFrame) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "session_days.csv"
    ordered = frame.sort_values(
        ["academic_year", "school_code", "session_code", "date"],
        kind="mergesort",
    )
    ordered.to_csv(path, index=False, columns=COMPILED_COLUMNS)
    return path


def write_breakdowns(
    tableau_folder: Path,
    output_folder: Path,
    *,
    academic_year: str | None = None,
    session_day_ids: set[str] | None = None,
) -> tuple[Path | None, Path | None]:
    """Normalize Group crosstabs and write grade/ethnicity CSVs."""
    output_folder.mkdir(parents=True, exist_ok=True)
    grade = normalize_grade_folder(tableau_folder)
    ethnicity = normalize_ethnicity_folder(tableau_folder)

    if academic_year is not None or session_day_ids is not None:
        # Restrict breakdowns to session days kept in the compiled totals table.
        if session_day_ids is None:
            session_day_ids = set()
        if not grade.empty and session_day_ids:
            grade = grade[grade["session_day_id"].isin(session_day_ids)]
        if not ethnicity.empty and session_day_ids:
            ethnicity = ethnicity[ethnicity["session_day_id"].isin(session_day_ids)]

    grade_path = None
    ethnicity_path = None
    if not grade.empty:
        grade_path = output_folder / "attendance_by_grade.csv"
        grade.to_csv(grade_path, index=False, columns=GRADE_COLUMNS)
        print(f"  Grade breakdown: {len(grade)} rows -> {grade_path}")
    else:
        print("  Grade breakdown: no __grade crosstabs found")
    if not ethnicity.empty:
        ethnicity_path = output_folder / "attendance_by_ethnicity.csv"
        ethnicity.to_csv(ethnicity_path, index=False, columns=ETHNICITY_COLUMNS)
        print(f"  Ethnicity breakdown: {len(ethnicity)} rows -> {ethnicity_path}")
    else:
        print("  Ethnicity breakdown: no __ethnicity crosstabs found")
    return grade_path, ethnicity_path


def compile_historical(tableau_folder: Path, output_folder: Path) -> Path:
    frame = normalize_folder(tableau_folder)
    path = write_compiled(output_folder, frame)
    print(f"Historical: {len(frame)} rows from Tableau -> {path}")
    write_breakdowns(tableau_folder, output_folder)
    return path


def compile_latest(
    tableau_folder: Path,
    aeries_session_days: Path,
    output_folder: Path,
    *,
    academic_year: str,
    as_of: date,
    recent_days: int = 60,
) -> Path:
    """Current-year Tableau, replaced by Aeries for recent days and Tableau zeros."""
    tableau = normalize_folder(tableau_folder)
    tableau = tableau[tableau["academic_year"] == academic_year].copy()
    aeries = aeries_session_days_to_compiled(aeries_session_days)

    cutoff = as_of - timedelta(days=recent_days)
    by_key: dict[tuple[str, str, date], dict] = {}

    for _, row in tableau.iterrows():
        by_key[row_key(row)] = row.to_dict()

    replaced_recent = 0
    replaced_zero = 0
    added_recent = 0

    for _, row in aeries.iterrows():
        key = row_key(row)
        existing = by_key.get(key)
        recent = row["date"] >= cutoff
        suspicious_zero = (
            existing is not None
            and int(existing.get("present") or 0) == 0
            and int(row.get("present") or 0) > 0
        )
        if not recent and not suspicious_zero:
            continue
        payload = row.to_dict()
        if existing is None:
            if recent:
                by_key[key] = payload
                added_recent += 1
            continue
        by_key[key] = payload
        if suspicious_zero and not recent:
            replaced_zero += 1
        else:
            replaced_recent += 1

    frame = pd.DataFrame(list(by_key.values()), columns=COMPILED_COLUMNS)
    path = write_compiled(output_folder, frame)
    print(
        f"Latest ({academic_year}): {len(frame)} rows -> {path}\n"
        f"  Aeries overlay: {replaced_recent} recent replacements, "
        f"{replaced_zero} zero-hole replacements, {added_recent} recent-only adds "
        f"(cutoff {cutoff.isoformat()})"
    )
    # Demogs stay Tableau-only for now (Aeries overlay is session totals).
    write_breakdowns(
        tableau_folder,
        output_folder,
        academic_year=academic_year,
        session_day_ids=set(frame["session_day_id"].astype(str)),
    )
    return path
