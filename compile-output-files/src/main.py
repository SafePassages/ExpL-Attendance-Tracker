"""Collect the public, Zoho-ready files into one folder.

sessions.csv comes from generate-session-uid; the attendance tables come
from aggregate-schools. Files are copied as is.
"""

import shutil
from pathlib import Path


TASK_DIR = Path("compile-output-files")
INPUT_DIR = TASK_DIR / Path("input")
OUTPUT_DIR = TASK_DIR / Path("output")

FILES = [
    "sessions.csv",
    "attendance_by_grade.csv",
    "attendance_by_race.csv",
]


def main():
    for name in FILES:
        shutil.copy(INPUT_DIR / name, OUTPUT_DIR / name)
        print(f"Copied {name}")


if __name__ == "__main__":
    main()
