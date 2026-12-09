"""Collect afterschool attendance and enrollment from the Aeries Query page.

Opens a visible browser, pauses for SSO, then for each school in
config/schools.csv switches the Aeries school, runs a handful of aggregate
queries, and writes one CSV per table to output/<date_time>/.

Only counts are written. No student-level rows are saved anywhere.

The most recent week is left out by default because schools can take that long
to enter attendance; pass --through to choose the last day yourself.
"""

from __future__ import annotations

import argparse
import csv
from datetime import date, datetime, timedelta
from pathlib import Path

from aeries import (
    PROJECT_DIR,
    STATE_PATH,
    School,
    SessionExpired,
    assign_school_codes,
    ensure_logged_in,
    is_ignored_school,
    launch_browser,
    open_query_for_school,
    session_is_fresh,
    set_school_year,
    username,
)
from collect import RawSchool, collect_school
from query import close_popups
from tables import (
    ETHNICITY_COLUMNS,
    GRADE_COLUMNS,
    RACE_CODE_COLUMNS,
    SCHOOL_DAY_CODE_COLUMNS,
    SESSION_DAY_COLUMNS,
    SchoolTables,
    build_school_tables,
)

CONFIG_PATH = PROJECT_DIR / "config" / "schools.csv"
OUTPUT_DIR = PROJECT_DIR / "output"
SCHOOL_YEAR_START = date(2026, 8, 1)
# Schools can take up to a week to enter attendance, so recent days are incomplete.
UPLOAD_DELAY = timedelta(days=7)
# Written in place of a blank value (no Hispanic flag, race code or all-day code).
MISSING = "N/A"

TABLES = {
    "session_days": SESSION_DAY_COLUMNS,
    "attendance_by_grade": GRADE_COLUMNS,
    "attendance_by_ethnicity": ETHNICITY_COLUMNS,
    "school_day_codes": SCHOOL_DAY_CODE_COLUMNS,
}


def load_schools(path: Path) -> list[School]:
    """Schools from config/schools.csv. Only school_name and school_code are used."""
    if not path.is_file():
        raise SystemExit(f"Missing school config: {path}")
    schools: list[School] = []
    with path.open(newline="") as handle:
        reader = csv.DictReader(handle)
        required = {"school_name", "school_code"}
        if reader.fieldnames is None or not required.issubset(reader.fieldnames):
            raise SystemExit(f"{path} must have columns school_name, school_code")
        for line_number, row in enumerate(reader, start=2):
            school = School(
                name=(row.get("school_name") or "").strip(),
                code=(row.get("school_code") or "").strip(),
            )
            if not school.name:
                raise SystemExit(f"{path}:{line_number} needs a school name")
            if school.code and not school.code.isdigit():
                raise SystemExit(f"{path}:{line_number} school code must be numeric")
            if is_ignored_school(school.name):
                print(f"Skipping {school.name}")
                continue
            schools.append(school)
    if not schools:
        raise SystemExit(f"No schools listed in {path}")
    return schools


def default_last_day(today: date | None = None) -> date:
    return (today or date.today()) - UPLOAD_DELAY - timedelta(days=1)


def fetch_school(page, context, email: str, school: School) -> RawSchool:
    """Switch to a school and run its queries, signing in again once if needed."""
    for attempt in range(2):
        try:
            open_query_for_school(page, school)
            return collect_school(page)
        except SessionExpired:
            if attempt:
                raise
            print("Aeries session expired; signing in again.")
            ensure_logged_in(page, context, email)
            set_school_year(page)
    raise AssertionError("unreachable")


def fill_missing(row: dict) -> dict:
    """The row with blank values replaced by MISSING."""
    return {
        key: MISSING if value is None or str(value).strip() == "" else value
        for key, value in row.items()
    }


def write_table(folder: Path, name: str, columns: list[str], rows: list[dict]) -> Path:
    path = folder / f"{name}.csv"
    with path.open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=columns, restval=MISSING)
        writer.writeheader()
        writer.writerows(fill_missing(row) for row in rows)
    return path


def write_output(
    results: list[SchoolTables], race_codes: dict[str, str], started: datetime
) -> Path:
    folder = OUTPUT_DIR / started.strftime("%Y-%m-%d_%H%M%S")
    folder.mkdir(parents=True, exist_ok=False)
    for name, columns in TABLES.items():
        rows = [row for tables in results for row in getattr(tables, name)]
        path = write_table(folder, name, columns, rows)
        print(f"Wrote {path} ({len(rows)} rows)")
    races = [
        {"race_code": code, "description": label} for code, label in sorted(race_codes.items())
    ]
    path = write_table(folder, "race_codes", RACE_CODE_COLUMNS, races)
    print(f"Wrote {path} ({len(races)} rows)")
    return folder


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--through",
        type=date.fromisoformat,
        metavar="YYYY-MM-DD",
        help="last day to include (default: eight days ago)",
    )
    parser.add_argument(
        "--from",
        dest="from_date",
        type=date.fromisoformat,
        metavar="YYYY-MM-DD",
        help=f"first day to include (default: {SCHOOL_YEAR_START.isoformat()})",
    )
    return parser.parse_args()


def collect_aeries(
    *,
    first_day: date | None = None,
    last_day: date | None = None,
    started: datetime | None = None,
) -> Path:
    """Run the Aeries scrape and return the output folder path."""
    started = started or datetime.now()
    first_day = first_day or SCHOOL_YEAR_START
    last_day = last_day or default_last_day()
    if last_day < first_day:
        raise SystemExit(f"last day {last_day} is before first day {first_day}")
    email = username()
    schools = load_schools(CONFIG_PATH)
    print(f"Collecting {first_day} through {last_day}")
    from playwright.sync_api import sync_playwright

    results: list[SchoolTables] = []
    race_codes: dict[str, str] = {}
    with sync_playwright() as playwright:
        browser = launch_browser(playwright)
        context_options = {}
        if session_is_fresh():
            context_options["storage_state"] = str(STATE_PATH)
        context = browser.new_context(**context_options)
        page = context.new_page()
        try:
            ensure_logged_in(page, context, email)
            close_popups(page)
            set_school_year(page)
            schools = assign_school_codes(page, schools)
            for school in schools:
                if not school.code:
                    print(f"Failed to gather data for {school.name}")
                    continue
                print(f"Running {school.name} (school {school.code})")
                try:
                    raw = fetch_school(page, context, email, school)
                    tables = build_school_tables(
                        school.name, school.code, raw, first_day, last_day
                    )
                except Exception as error:
                    print(f"Failed to gather data for {school.name}")
                    print(f"  {error}")
                    continue
                for code, label in raw.race_codes.items():
                    race_codes.setdefault(code, label)
                print(f"{school.name}: {len(tables.session_days)} session days")
                for note in tables.notes:
                    print(f"{school.name}: {note}")
                results.append(tables)
        finally:
            browser.close()

    if not results:
        raise SystemExit("No schools produced data.")
    return write_output(results, race_codes, started)


def run() -> None:
    args = parse_args()
    collect_aeries(first_day=args.from_date, last_day=args.through)


if __name__ == "__main__":
    run()
