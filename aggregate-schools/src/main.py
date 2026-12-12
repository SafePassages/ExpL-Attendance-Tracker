"""Shape the cleaned Tableau data into the Zoho attendance tables.

For each view (grade, race):
- stack the elementary/middle and high school files,
- keep one row per session_id, date, and grade/race (sessions are NOT summed:
  a student can be enrolled in more than one session, so summing would double-count),
- rename to the Zoho columns and add `source` and `pulled_at`.

School, session number, program, and session type live in sessions.csv
(generate-session-uid); join on session_id. There is no program table:
grade and race each add up to the program totals per session and date.

Output: attendance_by_{view}.csv with columns
session_id, date, {view}, attendance_count, enrollment, source, pulled_at
"""

from datetime import datetime
from zoneinfo import ZoneInfo
from pathlib import Path

import pandas as pd


TASK_DIR = Path("aggregate-schools")
INPUT_DIR = TASK_DIR / Path("input")
OUTPUT_DIR = TASK_DIR / Path("output")

PROJECTS = ["elem_midd", "high"]

# view -> cleaned column that becomes the Zoho label column
LABEL_COLUMNS = {
    "grade": "group",
    "race": "group",
}

SOURCE = "tableau"
# Time this task runs, in Pacific time (GitHub Actions runs in UTC). The date is
# what matters: Tableau is believed to refresh overnight, so any run on a given
# day sees the same data.
PULLED_AT = datetime.now(ZoneInfo("America/Los_Angeles")).strftime("%Y-%m-%d %H:%M:%S")


def combine_projects(view: str) -> pd.DataFrame:
    """Stack elem_midd_{view}.csv and high_{view}.csv."""
    dfs = [
        pd.read_csv(INPUT_DIR / f"{project}_{view}.csv", dtype={"school_code": str})
        for project in PROJECTS
    ]
    if not all(list(df.columns) == list(dfs[0].columns) for df in dfs):
        raise Exception(
            f"Column mismatch in {view} files: {[list(df.columns) for df in dfs]}"
        )
    return pd.concat(dfs, ignore_index=True)


def zoho_table(df: pd.DataFrame, view: str) -> pd.DataFrame:
    """One row per (session_id, date, label)."""
    label = LABEL_COLUMNS[view]
    table = df.rename(
        columns={
            label: view,
            "present": "attendance_count",
            "session_enrollment": "enrollment",
        }
    )

    key = ["session_id", "date", view]
    dupes = table[table.duplicated(key, keep=False)]
    if len(dupes):
        raise ValueError(
            f"Expected one row per {key} in the {view} view:\n{dupes[key].to_string(index=False)}"
        )

    table["source"] = SOURCE
    table["pulled_at"] = PULLED_AT
    return table[
        key + ["attendance_count", "enrollment", "source", "pulled_at"]
    ].sort_values(key)


def main():
    for view in LABEL_COLUMNS:
        table = zoho_table(combine_projects(view), view)
        output_path = OUTPUT_DIR / f"attendance_by_{view}.csv"
        table.to_csv(output_path, index=False)
        print(f"Wrote {output_path.name} ({len(table)} rows)")


if __name__ == "__main__":
    main()
