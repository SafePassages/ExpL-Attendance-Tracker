"""Pull Tableau custom views and compile them as historical source of truth.

Tableau holds multi-year Daily Attendance. This command downloads the configured
custom views and writes a normalized session_days.csv covering every year in
those files.
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

from aeries import PROJECT_DIR
from compile_attendance import compile_historical
from tableau_main import download_dashboards

OUTPUT_DIR = PROJECT_DIR / "output"


def run() -> Path:
    started = datetime.now()
    tableau_folder = download_dashboards("all")
    out = OUTPUT_DIR / f"historical_{started.strftime('%Y-%m-%d_%H%M%S')}"
    compile_historical(tableau_folder, out)
    raw_note = out / "README.txt"
    raw_note.write_text(
        "Historical attendance compiled from Tableau custom views.\n"
        f"Raw Tableau download: {tableau_folder}\n"
        "Includes View by Group breakdowns: attendance_by_grade.csv and "
        "attendance_by_ethnicity.csv (Tableau Ethnicity = race/ethnicity labels).\n"
        "Tableau is the source of truth for history; use `make latest` for the "
        "current year with Aeries overlay on recent / zero days.\n"
    )
    print(f"Done: {out}")
    return out


if __name__ == "__main__":
    run()
