"""Build sessions: one row per session_id, with everything fixed per session.

session_id = {school_code}-{sess_num} (built in clean-downloads), e.g. 106-2627.
school_name comes from schools.csv; session_type comes from session_types.csv.
Both lookups are maintained by hand and must have exactly one row per key.
"""

from pathlib import Path

import pandas as pd


TASK_DIR = Path("generate-session-uid")
INPUT_DIR = TASK_DIR / Path("input")
SCHOOLS_FILE = INPUT_DIR / Path("schools.csv")
SESSION_TYPES_FILE = INPUT_DIR / Path("session_types.csv")
OUTPUT_FILE = TASK_DIR / Path("output/sessions.csv")

SESSION_TYPES = {"after_school", "before_school"}


def get_paths(dir: Path) -> list[Path]:
    """Attendance files only (skips the lookup files and .DS_Store)."""
    return [
        p
        for p in sorted(dir.glob("*.csv"))
        if p not in (SCHOOLS_FILE, SESSION_TYPES_FILE)
    ]


def get_sessions(paths: list[Path]) -> pd.DataFrame:
    """Distinct sessions across every attendance file. Fails if a session has more than one program or school year."""
    columns = [
        "session_id",
        "school_code",
        "sess_num",
        "support_program",
        "school_year",
    ]
    sessions = pd.concat(
        [pd.read_csv(p, usecols=columns, dtype=str) for p in paths]
    ).drop_duplicates()

    dupes = sessions[sessions.duplicated("session_id", keep=False)]
    if len(dupes):
        raise ValueError(
            f"Each session needs exactly one program and school year:\n{dupes.to_string(index=False)}"
        )
    return sessions


def get_schools(schools_path: Path) -> pd.DataFrame:
    """schools.csv: one row per school code."""
    schools = pd.read_csv(
        schools_path, skipinitialspace=True, dtype=str
    )  # file has spaces after commas
    schools = schools.rename(
        columns={"OUSD_Code": "school_code", "School_Name": "school_name"}
    )
    return schools[["school_code", "school_name"]]


def get_session_types(session_types_path: Path) -> pd.DataFrame:
    """session_types.csv: one row per (school_code, session_number). Fails on an unknown session_type."""
    types = pd.read_csv(session_types_path, skipinitialspace=True, dtype=str)
    types = types.rename(columns={"session_number": "sess_num"})

    bad = types[~types["session_type"].isin(SESSION_TYPES)]
    if len(bad):
        raise ValueError(
            f"session_type must be one of {sorted(SESSION_TYPES)}:\n{bad.to_string(index=False)}"
        )
    return types[["school_code", "sess_num", "session_type"]]


def attach_one(
    left: pd.DataFrame, lookup: pd.DataFrame, on: list[str], lookup_name: str
) -> pd.DataFrame:
    """Merge lookup columns onto left. Fails unless each key in left has exactly one row in lookup."""
    merged = left.merge(lookup, on=on)

    keys = left[on].drop_duplicates()
    counts = lookup.groupby(on).size().rename("matches").reset_index()
    check = keys.merge(counts, how="left").fillna({"matches": 0})
    bad = check[check["matches"] != 1]
    if len(bad):
        raise ValueError(
            f"Each {on} needs exactly one row in {lookup_name}:\n{bad.to_string(index=False)}"
        )
    return merged


def main():
    paths = get_paths(INPUT_DIR)
    sessions = get_sessions(paths)

    sessions = attach_one(
        sessions, get_schools(SCHOOLS_FILE), ["school_code"], SCHOOLS_FILE.name
    )
    sessions = attach_one(
        sessions,
        get_session_types(SESSION_TYPES_FILE),
        ["school_code", "sess_num"],
        SESSION_TYPES_FILE.name,
    )

    sessions = sessions.rename(
        columns={"sess_num": "session_number", "support_program": "program"}
    ).sort_values("session_id")
    sessions = sessions[
        [
            "session_id",
            "school_code",
            "school_name",
            "session_number",
            "session_type",
            "program",
            "school_year",
        ]
    ]

    sessions.to_csv(OUTPUT_FILE, index=False)
    print(f"Wrote {len(sessions)} rows to {OUTPUT_FILE}")


if __name__ == "__main__":
    main()
