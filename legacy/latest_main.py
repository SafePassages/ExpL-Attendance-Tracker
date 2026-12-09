"""Weekly current-year compile: Tableau base + Aeries for recent / zero days.

1. Download Tableau custom views.
2. Scrape Aeries for the current school year (through yesterday by default).
3. Keep Tableau for the current academic year, then overlay Aeries on:
   - the past `RECENT_DAYS` (default 60 ≈ two months)
   - any matched day where Tableau present is 0 and Aeries present is > 0
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from pathlib import Path

from aeries import PROJECT_DIR
from compile_attendance import compile_latest
from main import SCHOOL_YEAR_START, collect_aeries
from tableau_main import download_dashboards
from tableau_normalize import academic_year_for

OUTPUT_DIR = PROJECT_DIR / "output"
RECENT_DAYS = 60


def run() -> Path:
    started = datetime.now()
    as_of = date.today()
    academic_year = academic_year_for(as_of if as_of.month >= 7 else SCHOOL_YEAR_START)
    # Aeries: full school year through yesterday so the two-month window is covered.
    aeries_through = as_of - timedelta(days=1)

    print(f"Latest compile for {academic_year} (as of {as_of})")
    tableau_folder = download_dashboards("all")
    aeries_folder = collect_aeries(
        first_day=SCHOOL_YEAR_START,
        last_day=aeries_through,
        started=started,
    )

    out = OUTPUT_DIR / f"latest_{started.strftime('%Y-%m-%d_%H%M%S')}"
    compile_latest(
        tableau_folder,
        aeries_folder / "session_days.csv",
        out,
        academic_year=academic_year,
        as_of=as_of,
        recent_days=RECENT_DAYS,
    )
    (out / "README.txt").write_text(
        "Current-year attendance.\n"
        f"Academic year: {academic_year}\n"
        f"Tableau download: {tableau_folder}\n"
        f"Aeries download: {aeries_folder}\n"
        f"Aeries overlays the past {RECENT_DAYS} days and Tableau present==0 holes.\n"
        "Grade/ethnicity CSVs come from Tableau View by Group (not Aeries overlay).\n"
    )
    print(f"Done: {out}")
    return out


if __name__ == "__main__":
    run()
