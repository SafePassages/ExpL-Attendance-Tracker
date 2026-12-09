import os
from pathlib import Path

import pandas as pd


TASK_DIR = Path("transform-data")
INPUT_DIR = TASK_DIR/Path("input")
OUTPUT_DIR = TASK_DIR/Path("output")

def get_paths(dir: Path)->list[Path]:
    """return a list of files and folders in a given directory with their extensions"""
    print(os.getcwd())
    return [dir/file for file in os.listdir(dir)]

def get_dataframes(file_paths:list[Path]) -> list[pd.DataFrame]:
    """load all excel files from list of files"""
    for fp in file_paths:
        if fp.suffix.lower() != ".xlsx":
            raise Exception(f"Expected all files in `file_paths` to be excel. {fp.name}")
    dfs = [pd.read_excel(p) for p in file_paths]
    return dfs

def clean_tableau_dataframe(df: pd.DataFrame) -> pd.DataFrame:
    """Clean dataframe of data from OUSD Tableau"""
    df = df.drop(columns=['Program Days By Month','Max Session Enrollment','ADA pct','Present / Program Days'])
    df = df.rename(columns={
        "YR1":"school_year",
        "YR":"school_year",
        "Network, School, or Pathway":"school_name",
        "Month, Day, Year of Calendar Date":"date",
        "Group": "group",
        "Supp Prog":"support_program",
        "Sess Num":"sess_num",
        "Present Total":"present",
        "Absent Total": "absent",
        "Session Enrollment": "session_enrollment"
    })
    df[df.columns] = df[df.columns].ffill()
    if df.shape != df.dropna(inplace=False).shape:
        raise Exception(f"Expected no NAs, but at least one was found:\nOriginal shape: {df.shape}\nDropna shape: {df.dropna().shape}")
    else:
        return df

def add_school_code(df: pd.DataFrame) -> pd.DataFrame:
    """Parse school_code from "{name} - {code}". CCPA (232) spans two grade bands
    under one code, so its code becomes "232-{sess_num}" (232-2627 = 6-8, 232-2628 = 9-12)."""
    df["school_code"] = df["school_name"].str.rsplit(" - ", n=1).str[1]
    ccpa = df["school_code"] == "232"
    df.loc[ccpa, "school_code"] = "232-" + df.loc[ccpa, "sess_num"].astype(str)
    return df


def main():
    file_paths = get_paths(INPUT_DIR)
    dfs = get_dataframes(file_paths)
    dfs = [add_school_code(clean_tableau_dataframe(df)) for df in dfs]
    for df, path in zip(dfs, file_paths):
        output_path = Path(OUTPUT_DIR/path.stem).with_suffix(".csv")
        df.to_csv(output_path, index=False)

if __name__ == "__main__":
    main()