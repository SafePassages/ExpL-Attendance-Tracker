"""Compile the public output files into one folder.

- school_days.csv is copied as is.
- For each view (program, grade, race), the elementary/middle and high school
  files are stacked into one attendance_by_{view}.csv.
"""

import shutil
from pathlib import Path

import pandas as pd


TASK_DIR = Path("compile-output-files")
INPUT_DIR = TASK_DIR/Path("input")
OUTPUT_DIR = TASK_DIR/Path("output")

PROJECTS = ["elem_midd", "high"]
VIEWS = ["program", "grade", "race"]


def combine_view(view:str)->pd.DataFrame:
    """Stack elem_midd_{view}.csv and high_{view}.csv. Read as text so values pass through unchanged."""
    dfs = [pd.read_csv(INPUT_DIR/f"{project}_{view}.csv", dtype=str) for project in PROJECTS]
    if not all(list(df.columns) == list(dfs[0].columns) for df in dfs):
        raise Exception(f"Column mismatch in {view} files: {[list(df.columns) for df in dfs]}")
    return pd.concat(dfs, ignore_index=True)

def main():
    shutil.copy(INPUT_DIR/"school_days.csv", OUTPUT_DIR/"school_days.csv")
    print("Copied school_days.csv")

    for view in VIEWS:
        output_path = OUTPUT_DIR/f"attendance_by_{view}.csv"
        df = combine_view(view)
        df.to_csv(output_path, index=False)
        print(f"Wrote {output_path.name} ({len(df)} rows)")

if __name__ == "__main__":
    main()
