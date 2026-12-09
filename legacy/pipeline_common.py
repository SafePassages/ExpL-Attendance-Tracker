"""Shared helpers for the five-node ExpL Attendance pipeline (task.md).

New schema (task.md section 5) uses:

- ``school_date_ID`` = ``{school_code}-{yyyy}-{mm}-{dd}``
- Long-format fact tables with ``source`` + ``pulled_at`` audit columns
- Per-table upsert keys (``source`` is not part of the key)

Legacy ``session_day_id`` / ``session_days.csv`` layout is left in
``tableau_normalize`` / ``compile_attendance`` for the old ``make
historical`` / ``make latest`` commands. The ``node1``-``node5`` targets
use the tables defined here.
"""

from __future__ import annotations

import csv
import os
from datetime import date, datetime, timedelta
from pathlib import Path

import pandas as pd

PROJECT_DIR = Path(__file__).resolve().parents[1]
DATA_DIR = PROJECT_DIR / "data"
OUTPUTS_DIR = PROJECT_DIR / "outputs"
REPORTS_DIR = PROJECT_DIR / "reports"
STATE_DIR = PROJECT_DIR / "state"
LOGS_DIR = PROJECT_DIR / "logs"
CONFIG_DIR = PROJECT_DIR / "config"

TABLEAU_CURRENT_DIR = DATA_DIR / "tableau_current"
AERIES_RAW_DIR = DATA_DIR / "aeries_raw"
AERIES_NORMALIZED_DIR = DATA_DIR / "aeries_normalized"
HISTORICAL_DIR = OUTPUTS_DIR / "historical"
UPSERTS_DIR = OUTPUTS_DIR / "upserts"
LAST_UPLOAD_DIR = STATE_DIR / "last_upload"
PIPELINE_LOG = LOGS_DIR / "pipeline.log"

# Rolling recent window: inside it Aeries wins, outside Tableau wins.
# Conservative starting value; tune from the reconciliation report.
DEFAULT_WINDOW_WEEKS = 8

SCHOOL_DAYS_COLUMNS = ["school_date_ID", "school_code", "school_name", "date"]
GRADE_COLUMNS = [
    "school_date_ID",
    "grade",
    "attendance_count",
    "source",
    "pulled_at",
]
RACE_COLUMNS = [
    "school_date_ID",
    "race",
    "attendance_count",
    "source",
    "pulled_at",
]
PROGRAM_COLUMNS = [
    "school_date_ID",
    "program",
    "attendance_count",
    "source",
    "pulled_at",
]
ENROLLMENT_COLUMNS = [
    "school_date_ID",
    "program",
    "enrollment",
    "source",
    "pulled_at",
]

TABLE_SCHEMAS: dict[str, list[str]] = {
    "school_days": SCHOOL_DAYS_COLUMNS,
    "attendance_by_grade": GRADE_COLUMNS,
    "attendance_by_race": RACE_COLUMNS,
    "attendance_by_program": PROGRAM_COLUMNS,
    "program_enrollment": ENROLLMENT_COLUMNS,
}

# Fact-table value columns (for reconcile comparisons) and upsert keys.
TABLE_VALUE_COLUMN = {
    "attendance_by_grade": "attendance_count",
    "attendance_by_race": "attendance_count",
    "attendance_by_program": "attendance_count",
    "program_enrollment": "enrollment",
}
TABLE_KEY_COLUMNS = {
    "school_days": ["school_date_ID"],
    "attendance_by_grade": ["school_date_ID", "grade"],
    "attendance_by_race": ["school_date_ID", "race"],
    "attendance_by_program": ["school_date_ID", "program"],
    "program_enrollment": ["school_date_ID", "program"],
}

GAP_REPORT_COLUMNS = [
    "school_date_ID",
    "school_code",
    "school_name",
    "date",
    "program",
    "enrollment",
    "attendance",
    "gap_type",
    "in_window",
    "actionable",
    "reason",
]
RECONCILIATION_COLUMNS = [
    "table",
    "school_date_ID",
    "key",
    "date",
    "tableau_value",
    "aeries_value",
    "resolved_value",
    "decision",
    "reason",
]


def window_weeks() -> int:
    raw = os.environ.get("PIPELINE_WINDOW_WEEKS", "").strip()
    if raw:
        try:
            return int(raw)
        except ValueError:
            pass
    return DEFAULT_WINDOW_WEEKS


def window_cutoff(as_of: date, weeks: int | None = None) -> date:
    weeks = window_weeks() if weeks is None else weeks
    return as_of - timedelta(weeks=weeks)


def pulled_at_stamp(now: datetime | None = None) -> str:
    return (now or datetime.now()).isoformat(timespec="seconds")


def school_date_id(school_code: str, day: date) -> str:
    return f"{school_code}-{day:%Y-%m-%d}"


def parse_school_date_id(value: str) -> tuple[str, date]:
    """Split ``{school_code}-{yyyy}-{mm}-{dd}`` into (school_code, date)."""
    text = (value or "").strip()
    parts = text.split("-")
    if len(parts) < 4:
        raise ValueError(f"Cannot parse school_date_ID: {value!r}")
    school_code = "-".join(parts[:-3])
    day = date.fromisoformat("-".join(parts[-3:]))
    return school_code, day


def academic_year_for(day: date) -> str:
    start = day.year if day.month >= 7 else day.year - 1
    return f"{start}-{str(start + 1)[-2:]}"


def current_academic_year(as_of: date | None = None) -> str:
    as_of = as_of or date.today()
    return academic_year_for(as_of if as_of.month >= 7 else date(as_of.year, 8, 1))


def academic_year_end(label: str) -> date | None:
    """End of an OUSD academic year label like ``2021-22`` (June 30, 2022)."""
    try:
        start = int(label.split("-")[0])
    except (ValueError, IndexError):
        return None
    return date(start + 1, 6, 30)


def is_closed_year(label: str, as_of: date, weeks: int | None = None) -> bool:
    end = academic_year_end(label)
    if end is None:
        return False
    return as_of > end + timedelta(weeks=window_weeks() if weeks is None else weeks)


def ensure_dirs() -> None:
    for path in (
        DATA_DIR,
        TABLEAU_CURRENT_DIR,
        AERIES_RAW_DIR,
        AERIES_NORMALIZED_DIR,
        HISTORICAL_DIR,
        UPSERTS_DIR,
        REPORTS_DIR,
        LAST_UPLOAD_DIR,
        LOGS_DIR,
    ):
        path.mkdir(parents=True, exist_ok=True)


def log_node(node: str, message: str) -> None:
    ensure_dirs()
    stamp = datetime.now().isoformat(timespec="seconds")
    line = f"{stamp} [{node}] {message}"
    print(line, flush=True)
    with PIPELINE_LOG.open("a", encoding="utf-8") as handle:
        handle.write(line + "\n")


def empty_table(name: str) -> pd.DataFrame:
    return pd.DataFrame(columns=TABLE_SCHEMAS[name])


def write_table(folder: Path, name: str, frame: pd.DataFrame) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{name}.csv"
    columns = TABLE_SCHEMAS[name]
    frame = frame.reindex(columns=columns)
    frame.to_csv(path, index=False)
    return path


def write_tables(folder: Path, tables: dict[str, pd.DataFrame]) -> dict[str, Path]:
    ensure_dirs()
    return {name: write_table(folder, name, frame) for name, frame in tables.items()}


def read_table(folder: Path, name: str) -> pd.DataFrame:
    path = folder / f"{name}.csv"
    if not path.is_file():
        return empty_table(name)
    # Keep N/A and blank race-code strings intact.
    return pd.read_csv(path, keep_default_na=False, dtype=str)


def read_tables(folder: Path) -> dict[str, pd.DataFrame]:
    return {name: read_table(folder, name) for name in TABLE_SCHEMAS}


def write_text_table(folder: Path, name: str, frame: pd.DataFrame, columns: list[str]) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{name}.csv"
    frame.reindex(columns=columns).to_csv(path, index=False)
    return path


def load_holidays() -> set[date]:
    path = CONFIG_DIR / "holidays.csv"
    if not path.is_file():
        return set()
    days: set[date] = set()
    with path.open(newline="", encoding="utf-8") as handle:
        for row in csv.DictReader(handle):
            raw = (row.get("date") or "").strip()
            if raw:
                try:
                    days.add(date.fromisoformat(raw))
                except ValueError:
                    continue
    return days


def load_race_map(path: Path | None = None) -> dict[str, str]:
    """Map Aeries ``race_code`` -> Tableau race label from config/race_codes.csv.

    Hispanic flag handling lives in :func:`map_aeries_race`; this map only
    covers the code. A missing/unmapped code maps to ``Unknown`` (logged by
    the caller) so the pipeline does not halt on one stray code.
    """
    path = path or CONFIG_DIR / "race_codes.csv"
    mapping: dict[str, str] = {}
    if not path.is_file():
        return mapping
    with path.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        if reader.fieldnames is None or "race_code" not in reader.fieldnames:
            return mapping
        for row in reader:
            code = (row.get("race_code") or "").strip()
            race = (row.get("race") or "").strip()
            if code and race:
                mapping[code] = race
    return mapping


def map_aeries_race(hispanic: str, race_code: str, race_map: dict[str, str]) -> str:
    """Map one Aeries (hispanic, race_code) to a Tableau race label."""
    if (hispanic or "").strip() == "Y":
        return "Latino"
    code = (race_code or "").strip()
    if code in {"", "N/A"}:
        return "Not Reported"
    if code in race_map:
        return race_map[code]
    return "Unknown"


def compare_frames(old: pd.DataFrame, new: pd.DataFrame, table: str) -> pd.DataFrame:
    """Rows in ``new`` whose key/value differ from ``old`` (upserts)."""
    if old.empty:
        return new.copy()
    key = TABLE_KEY_COLUMNS[table]
    value = TABLE_VALUE_COLUMN.get(table)
    old_key = old[key].astype(str) if not old.empty else None
    old_index = {}
    if not old.empty:
        for _, row in old.iterrows():
            k = tuple(str(row[c]) for c in key)
            v = str(row[value]) if value else ""
            old_index[k] = v
    changed = []
    for _, row in new.iterrows():
        k = tuple(str(row[c]) for c in key)
        v = str(row[value]) if value else ""
        if k not in old_index or old_index[k] != v:
            changed.append(row)
    if not changed:
        return new.iloc[0:0].copy()
    return pd.DataFrame(changed, columns=new.columns)
