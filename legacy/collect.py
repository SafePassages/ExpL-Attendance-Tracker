"""The Aeries queries run for each school.

Tables used:

    ATS  supplemental attendance sessions (one row per session)
    ATC  session calendar (days a session is scheduled to meet)
    ATA  session assignments (a student's enrollment in a session, with dates)
    ATD  session attendance (one row per student per day present)
    ATT  school-day attendance (only days with a mark are stored)
    STU  student demographics

Everything except the two small lookups is a TOTAL, so Aeries does the counting
and no student-level rows leave it. The race lookup returns one code and label
per student, with no identifiers, and is reduced to distinct codes straight
away. Nothing here is written to disk.

Aeries Query does not accept parentheses in IF and has no per-day enrollment
count, so enrollment is fetched as counts per (start date, end date) and turned
into per-day figures in tables.py.
"""

from __future__ import annotations

from dataclasses import dataclass

from query import TOTAL_COLUMN, run_query


@dataclass(frozen=True)
class Query:
    text: str
    columns: tuple[str, ...]


def total(tables: str, *fields: str) -> Query:
    """TOTAL query counting rows for every combination of `fields`."""
    listed = " ".join(fields)
    columns = (TOTAL_COLUMN, *(field.split(".", 1)[1] for field in fields))
    return Query(f"TOTAL {tables} {listed} BY {listed}", columns)


SESSIONS = Query(
    "LIST ATS ATS.SC ATS.SE ATS.NM ATS.PR ATS.SD ATS.ED",
    ("School", "Session", "Name", "Program_ID", "StartDate", "EndDate"),
)
CALENDAR = Query("LIST ATC ATC.SE ATC.DT", ("Session", "Date"))
# ATD and ATA rows follow the student, so a school's results include records
# from every school its students attended this year. SCL is the school the
# record belongs to; tables.py keeps only this school's rows. Session codes
# repeat across schools (most use 2627), so the session code alone is not enough.
PRESENT_BY_GRADE = total("STU ATD", "ATD.SCL", "ATD.SE", "ATD.DT", "STU.GR")
PRESENT_BY_ETHNICITY = total("STU ATD", "ATD.SCL", "ATD.SE", "ATD.DT", "STU.ETH", "STU.RC1")
# STU.TG is the student's status (blank when active) and STU.LD the leave date.
ENROLLMENT = total("STU ATA", "ATA.SCL", "ATA.SE", "ATA.DS", "ATA.DE", "STU.TG", "STU.LD")
SCHOOL_DAY_CODES = total(
    "STU ATA ATT",
    "ATA.SCL",
    "ATA.SE",
    "ATA.DS",
    "ATA.DE",
    "STU.TG",
    "STU.LD",
    "ATT.DT",
    "ATT.AL",
)
RACE_CODES = Query("LIST STU STU.RC1 STU.RC1?", ("Race1", "Description_STU_RC1"))


@dataclass(frozen=True)
class RawSchool:
    """One school's query results, each a list of rows of strings."""

    sessions: list[list[str]]
    calendar: list[list[str]]
    present_by_grade: list[list[str]]
    present_by_ethnicity: list[list[str]]
    enrollment: list[list[str]]
    school_day_codes: list[list[str]]
    race_codes: dict[str, str]


def collect_school(page) -> RawSchool:
    """Run every query against the school the Query page is showing."""

    def rows(query: Query) -> list[list[str]]:
        return run_query(page, query.text, list(query.columns))

    return RawSchool(
        sessions=rows(SESSIONS),
        calendar=rows(CALENDAR),
        present_by_grade=rows(PRESENT_BY_GRADE),
        present_by_ethnicity=rows(PRESENT_BY_ETHNICITY),
        enrollment=rows(ENROLLMENT),
        school_day_codes=rows(SCHOOL_DAY_CODES),
        race_codes={
            code.strip(): label.strip() for code, label in rows(RACE_CODES) if code.strip()
        },
    )
