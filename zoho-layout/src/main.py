"""Shape the transformed Tableau data into the Zoho attendance tables.

For each view (program, grade, race):
- stack the elementary/middle and high school files,
- sum `present` across sessions for each school_date_id and program/grade/race
  (sessions are not separate before/after-school programs, so summing is safe),
- rename to the Zoho columns and add `source` and `pulled_at`.

Output: attendance_by_{view}.csv with columns
school_date_id, {view}, attendance_count, source, pulled_at
"""

from datetime import datetime
from pathlib import Path

import pandas as pd


TASK_DIR = Path("zoho-layout")
INPUT_DIR = TASK_DIR / Path("input")
OUTPUT_DIR = TASK_DIR / Path("output")

PROJECTS = ["elem_midd", "high"]

# view -> transform column that becomes the Zoho label column
LABEL_COLUMNS = {
    "program": "support_program",  # `group` is always "All Students" in the program view
    "grade": "group",
    "race": "group",
}

SOURCE = "tableau"
# Time this task runs, local time. The date is what matters: Tableau is
# believed to refresh overnight, so any run on a given day sees the same data.
PULLED_AT = datetime.now().strftime("%Y-%m-%d %H:%M:%S")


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
    """One row per (school_date_id, label), present summed across sessions."""
    label = LABEL_COLUMNS[view]
    table = (
        df.groupby(["school_date_id", label], as_index=False)["present"]
        .sum()
        .rename(columns={label: view, "present": "attendance_count"})
    )
    table["source"] = SOURCE
    table["pulled_at"] = PULLED_AT
    return table[["school_date_id", view, "attendance_count", "source", "pulled_at"]]


def main():
    for view in LABEL_COLUMNS:
        table = zoho_table(combine_projects(view), view)
        output_path = OUTPUT_DIR / f"attendance_by_{view}.csv"
        table.to_csv(output_path, index=False)
        print(f"Wrote {output_path.name} ({len(table)} rows)")


if __name__ == "__main__":
    main()
