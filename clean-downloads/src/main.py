import os
from pathlib import Path

import pandas as pd


TASK_DIR = Path("clean-downloads")
INPUT_DIR = TASK_DIR / Path("input")
OUTPUT_DIR = TASK_DIR / Path("output")


def get_paths(dir: Path) -> list[Path]:
    """return a list of files and folders in a given directory with their extensions"""
    print(os.getcwd())
    return [dir / file for file in os.listdir(dir)]


def get_dataframes(file_paths: list[Path]) -> list[pd.DataFrame]:
    """load all excel files from list of files"""
    for fp in file_paths:
        if fp.suffix.lower() != ".xlsx":
            raise Exception(
                f"Expected all files in `file_paths` to be excel. {fp.name}"
            )
    dfs = [pd.read_excel(p) for p in file_paths]
    return dfs


def clean_tableau_dataframe(df: pd.DataFrame) -> pd.DataFrame:
    """Clean dataframe of data from OUSD Tableau"""
    df = df.drop(
        columns=[
            "Program Days By Month",
            "Max Session Enrollment",
            "ADA pct",
            "Present / Program Days",
        ]
    )
    df = df.rename(
        columns={
            "YR1": "school_year",
            "YR": "school_year",
            "Network, School, or Pathway": "school_name",
            "Month, Day, Year of Calendar Date": "date",
            "Group": "group",
            "Supp Prog": "support_program",
            "Sess Num": "sess_num",
            "Present Total": "present",
            "Absent Total": "absent",
            "Session Enrollment": "session_enrollment",
        }
    )
    df[df.columns] = df[df.columns].ffill()
    if df.shape != df.dropna().shape:
        raise Exception(
            f"Expected no NAs, but at least one was found:\nOriginal shape: {df.shape}\nDropna shape: {df.dropna().shape}"
        )
    else:
        return df


def to_iso_date(df: pd.DataFrame) -> pd.DataFrame:
    """Rewrite date in place from "August 10, 2026" to "2026-08-10"."""
    df["date"] = pd.to_datetime(df["date"], format="%B %d, %Y").dt.strftime("%Y-%m-%d")
    return df


def add_school_code(df: pd.DataFrame) -> pd.DataFrame:
    """Parse school_code from "{name} - {code}", e.g. "Chabot - 106" -> "106"."""
    # NOTE: We must infer code because that's the most consistent way to match data to schools.csv/sessions.csv/session_id.
    df["school_code"] = df["school_name"].str.rsplit(" - ", n=1).str[1]
    return df


def add_session_id(df: pd.DataFrame) -> pd.DataFrame:
    """session_id = {school_code}-{sess_num}, e.g. 106-2627. CCPA comes out as 232-2627 (6-8) / 232-2628 (9-12)."""
    df["session_id"] = df["school_code"] + "-" + df["sess_num"].astype(str)
    return df


def main():
    file_paths = get_paths(INPUT_DIR)
    dfs = get_dataframes(file_paths)
    dfs = [
        add_session_id(add_school_code(to_iso_date(clean_tableau_dataframe(df))))
        for df in dfs
    ]
    for df, path in zip(dfs, file_paths):
        output_path = Path(OUTPUT_DIR / path.stem).with_suffix(".csv")
        df.to_csv(output_path, index=False)


if __name__ == "__main__":
    main()
