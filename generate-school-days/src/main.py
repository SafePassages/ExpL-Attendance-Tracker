"""Build school_days: every school code x every date seen in the downloads.

school_date_id = {school_code}-{yyyy}-{mm}-{dd}
school_code comes from transform-data (CCPA is already split into 232-2627 / 232-2628 there).
"""

from pathlib import Path

import pandas as pd


TASK_DIR = Path("generate-school-days")
INPUT_DIR = TASK_DIR / Path("input")
SCHOOLS_FILE = INPUT_DIR / Path("schools.csv")
OUTPUT_FILE = TASK_DIR / Path("output/school_days.csv")


def get_paths(dir: Path) -> list[Path]:
    """Attendance files only (skips schools.csv and .DS_Store)."""
    return [p for p in sorted(dir.glob("*.csv")) if p != SCHOOLS_FILE]


def get_attendance(paths: list[Path]) -> pd.DataFrame:
    """school_code and date from every attendance file."""
    df = pd.concat(
        [
            pd.read_csv(p, usecols=["school_code", "date"], dtype={"school_code": str})
            for p in paths
        ]
    )
    df["date"] = pd.to_datetime(df["date"], format="%B %d, %Y")  # "August 10, 2026"
    return df


def compile_dates(attendance: pd.DataFrame) -> list[pd.Timestamp]:
    """Every date observed in any download."""
    return sorted(attendance["date"].unique())


def get_schools(schools_path: Path) -> pd.DataFrame:
    """schools.csv: one row per school code."""
    schools = pd.read_csv(
        schools_path, skipinitialspace=True, dtype=str
    )  # file has spaces after commas
    schools = schools.rename(
        columns={"OUSD_Code": "school_code", "School_Name": "school_name"}
    )
    return schools[["school_code", "school_name"]]


def name_schools(codes: pd.DataFrame, schools_df: pd.DataFrame) -> pd.DataFrame:
    """Attach school_name to each school_code. Fails unless each has exactly one match."""
    named = codes.merge(schools_df, on="school_code")

    counts = named.groupby("school_code").size().rename("matches").reset_index()
    check = codes.merge(counts, how="left").fillna({"matches": 0})
    bad = check[check["matches"] != 1]
    if len(bad):
        raise ValueError(
            f"Each school code needs exactly one row in schools.csv:\n{bad.to_string(index=False)}"
        )
    return named


def propagate_school_date_ids(
    codes: pd.DataFrame, schools_df: pd.DataFrame, dates: list
) -> pd.DataFrame:
    """Cross join named school codes with dates and build school_date_id."""
    school_days = name_schools(codes, schools_df).merge(
        pd.DataFrame({"date": dates}), how="cross"
    )
    school_days["school_date_id"] = (
        school_days["school_code"] + "-" + school_days["date"].dt.strftime("%Y-%m-%d")
    )
    school_days = school_days.sort_values(["school_code", "date"])
    return school_days[["school_date_id", "school_code", "school_name", "date"]]


def main():
    paths = get_paths(INPUT_DIR)
    attendance = get_attendance(paths)

    dates = compile_dates(attendance)
    codes = attendance[["school_code"]].drop_duplicates()

    schools_df = get_schools(SCHOOLS_FILE)

    school_days_df = propagate_school_date_ids(codes, schools_df, dates)

    school_days_df.to_csv(OUTPUT_FILE, index=False)
    print(f"Wrote {len(school_days_df)} rows to {OUTPUT_FILE}")


if __name__ == "__main__":
    main()
