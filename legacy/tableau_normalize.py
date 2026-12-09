"""Load Tableau Daily Attendance crosstabs into a common session-day table."""

from __future__ import annotations

import re
from datetime import date, datetime
from pathlib import Path

import pandas as pd

# Before Care labels omit the trailing school code.
BEFORE_CARE_CODES = {
    "chabot": "106",
    "laurel": "131",
    "emerson": "115",
    "pride": "107",
    "east oakland pride": "107",
}

COMPILED_COLUMNS = [
    "session_day_id",
    "school_code",
    "school_name",
    "session_code",
    "program_id",
    "date",
    "present",
    "enrolled",
    "max_enrolled",
    "absent",
    "source",
    "dashboard",
    "academic_year",
]

GRADE_COLUMNS = ["session_day_id", "grade", "present"]
# Tableau Ethnicity is combined race/ethnicity labels (not Aeries hispanic+RC1).
ETHNICITY_COLUMNS = ["session_day_id", "ethnicity", "present"]

BREAKDOWN_SUFFIXES = {
    "__grade": "grade",
    "__ethnicity": "ethnicity",
}


def _num(series: pd.Series) -> pd.Series:
    return pd.to_numeric(
        series.astype(str).str.replace(",", "", regex=False).str.replace("%", "", regex=False),
        errors="coerce",
    )


def parse_school_label(label: str) -> tuple[str, str]:
    """Return (school_name, school_code) from Tableau's 'Name - 106' labels."""
    text = re.sub(r"\s+", " ", (label or "").strip())
    match = re.match(r"^(.*?)\s*-\s*(\d+)\s*$", text)
    if match:
        return match.group(1).strip(), match.group(2)
    key = text.casefold()
    code = BEFORE_CARE_CODES.get(key)
    if code:
        return text, code
    return text, ""


def academic_year_for(day: date) -> str:
    """OUSD-style academic year label: July–June becomes YYYY-(YY+1)."""
    start = day.year if day.month >= 7 else day.year - 1
    return f"{start}-{str(start + 1)[-2:]}"


def grade_from_group(label: str) -> str:
    """Map Tableau 'Grade K' / 'Grade 6' Group values to TK/K/1..12."""
    text = re.sub(r"\s+", " ", (label or "").strip())
    match = re.match(r"(?i)^grade\s+(.+)$", text)
    return match.group(1).strip() if match else text


def load_crosstab(path: Path) -> pd.DataFrame:
    df = pd.read_csv(path, encoding="utf-16", sep="\t", low_memory=False)
    return df.loc[:, ~df.columns.astype(str).str.startswith("Unnamed")]


def _base_frame(raw: pd.DataFrame, dashboard: str) -> pd.DataFrame:
    year_col = "YR1" if "YR1" in raw.columns else "YR"
    school_col = "Network, School, or Pathway"
    date_col = "Month, Day, Year of Calendar Date"

    parsed = raw[school_col].map(parse_school_label)
    frame = pd.DataFrame(
        {
            "school_name": [name for name, _ in parsed],
            "school_code": [code for _, code in parsed],
            "session_code": raw["Sess Num"].astype(str).str.strip(),
            "program_id": raw["Supp Prog"].astype(str).str.strip(),
            "date": pd.to_datetime(raw[date_col], errors="coerce"),
            "present": _num(raw["Present Total"]).fillna(0).astype(int),
            "enrolled": _num(raw["Session Enrollment"]),
            "max_enrolled": _num(raw["Max Session Enrollment"]),
            "absent": _num(raw["Absent Total"]),
            "academic_year": raw[year_col].astype(str).str.strip(),
            "source": "tableau",
            "dashboard": dashboard,
            "group": raw["Group"].astype(str).str.strip() if "Group" in raw.columns else "",
        }
    )
    frame = frame.dropna(subset=["date"]).copy()
    frame["date"] = frame["date"].dt.date
    frame["session_day_id"] = frame.apply(
        lambda row: f"{row.school_code or 'NA'}-{row.session_code}-{row.date.strftime('%Y%m%d')}",
        axis=1,
    )
    blank_year = frame["academic_year"].isin({"", "nan", "None"})
    frame.loc[blank_year, "academic_year"] = frame.loc[blank_year, "date"].map(academic_year_for)
    return frame


def load_base_frame(path: Path, dashboard: str) -> pd.DataFrame:
    """Raw per-session frame (keeps ``group``) for the new pipeline tables."""
    return _base_frame(load_crosstab(path), dashboard)


def normalize_crosstab(path: Path, dashboard: str) -> pd.DataFrame:
    """One row per school/session/day from a Tableau WS - Daily Atten CSV."""
    raw = load_crosstab(path)
    frame = _base_frame(raw, dashboard)
    if "group" in frame.columns and frame["group"].ne("").any():
        # Prefer All Students rows when a totals export still carries Group.
        all_students = frame["group"].eq("All Students")
        if all_students.any():
            frame = frame.loc[all_students].copy()
    return frame[COMPILED_COLUMNS]


def normalize_grade_crosstab(path: Path, dashboard: str) -> pd.DataFrame:
    """Present counts by session day and grade from View by Group = Grade."""
    frame = _base_frame(load_crosstab(path), dashboard)
    frame = frame.loc[frame["group"].str.startswith("Grade", na=False)].copy()
    frame["grade"] = frame["group"].map(grade_from_group)
    out = (
        frame.groupby(["session_day_id", "grade"], as_index=False)["present"]
        .sum()
        .sort_values(["session_day_id", "grade"], kind="mergesort")
    )
    return out[GRADE_COLUMNS]


def normalize_ethnicity_crosstab(path: Path, dashboard: str) -> pd.DataFrame:
    """Present counts by session day and Tableau ethnicity Group label."""
    frame = _base_frame(load_crosstab(path), dashboard)
    frame = frame.loc[
        frame["group"].ne("")
        & frame["group"].ne("All Students")
        & ~frame["group"].str.startswith("Grade", na=False)
    ].copy()
    frame = frame.rename(columns={"group": "ethnicity"})
    out = (
        frame.groupby(["session_day_id", "ethnicity"], as_index=False)["present"]
        .sum()
        .sort_values(["session_day_id", "ethnicity"], kind="mergesort")
    )
    return out[ETHNICITY_COLUMNS]


def _dashboard_key(path: Path) -> str:
    stem = path.stem
    for suffix in BREAKDOWN_SUFFIXES:
        if stem.endswith(suffix):
            return stem[: -len(suffix)]
    return stem


def is_totals_crosstab(path: Path) -> bool:
    return not any(path.stem.endswith(suffix) for suffix in BREAKDOWN_SUFFIXES)


def normalize_folder(folder: Path) -> pd.DataFrame:
    """Normalize every totals `<dashboard>.csv` crosstab in a Tableau download folder."""
    frames: list[pd.DataFrame] = []
    for path in sorted(folder.glob("*.csv")):
        if not is_totals_crosstab(path):
            continue
        frames.append(normalize_crosstab(path, _dashboard_key(path)))
    if not frames:
        raise SystemExit(f"No Tableau crosstabs found in {folder}")
    return pd.concat(frames, ignore_index=True)


def normalize_grade_folder(folder: Path) -> pd.DataFrame:
    frames: list[pd.DataFrame] = []
    for path in sorted(folder.glob("*__grade.csv")):
        frames.append(normalize_grade_crosstab(path, _dashboard_key(path)))
    if not frames:
        return pd.DataFrame(columns=GRADE_COLUMNS)
    return pd.concat(frames, ignore_index=True)


def normalize_ethnicity_folder(folder: Path) -> pd.DataFrame:
    frames: list[pd.DataFrame] = []
    for path in sorted(folder.glob("*__ethnicity.csv")):
        frames.append(normalize_ethnicity_crosstab(path, _dashboard_key(path)))
    if not frames:
        return pd.DataFrame(columns=ETHNICITY_COLUMNS)
    return pd.concat(frames, ignore_index=True)


def aeries_session_days_to_compiled(path: Path) -> pd.DataFrame:
    """Map an Aeries session_days.csv into the compiled schema."""
    raw = pd.read_csv(path, keep_default_na=False)
    frame = pd.DataFrame(
        {
            "session_day_id": raw["session_day_id"],
            "school_code": raw["school_code"].astype(str).str.strip(),
            "school_name": raw["school_name"].astype(str).str.strip(),
            "session_code": raw["session_code"].astype(str).str.strip(),
            "program_id": raw["program_id"].astype(str).str.strip(),
            "date": pd.to_datetime(raw["date"], errors="coerce").dt.date,
            "present": pd.to_numeric(raw["present"], errors="coerce").fillna(0).astype(int),
            "enrolled": pd.to_numeric(raw["enrolled"], errors="coerce"),
            "max_enrolled": pd.NA,
            "absent": pd.NA,
            "source": "aeries",
            "dashboard": "aeries",
            "academic_year": pd.NA,
        }
    )
    frame = frame.dropna(subset=["date"]).copy()
    frame["academic_year"] = frame["date"].map(academic_year_for)
    return frame[COMPILED_COLUMNS]


def row_key(row: pd.Series) -> tuple[str, str, date]:
    return str(row["school_code"]), str(row["session_code"]), row["date"]
