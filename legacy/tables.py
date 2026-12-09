"""Turn one school's Aeries aggregates into the output tables.

Tables (one CSV each):

    session_days             one row per school, session and day, with totals
    attendance_by_grade      students present, by session day and grade
    attendance_by_ethnicity  students present, by session day, Hispanic flag and race
    school_day_codes         enrolled students with a school attendance mark, by code

A session day is a day the session was scheduled to meet (ATC) or had at least
one student marked present (ATD).
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

from collect import RawSchool

SESSION_DAY_COLUMNS = [
    "session_day_id",
    "school_code",
    "school_name",
    "session_code",
    "session_name",
    "program_id",
    "date",
    "scheduled",
    "present",
    "enrolled",
    "absent_from_school",
    "adjusted_enrolled",
]
GRADE_COLUMNS = ["session_day_id", "grade", "present"]
ETHNICITY_COLUMNS = ["session_day_id", "hispanic", "race_code", "present"]
SCHOOL_DAY_CODE_COLUMNS = ["session_day_id", "all_day_code", "students"]
RACE_CODE_COLUMNS = ["race_code", "description"]

# ATT.AL (all-day code) values that mean the student was at school. Blank is a
# record with period marks only, and T is a tardy. Every other code counts as
# absent from school. Aeries Query has no descriptions for these codes, so this
# list is a judgment call; school_day_codes.csv keeps the raw counts.
AT_SCHOOL_CODES = frozenset({"", "T"})

GRADE_LABELS = {"-1": "TK", "0": "K"}


@dataclass
class SchoolTables:
    session_days: list[dict] = field(default_factory=list)
    attendance_by_grade: list[dict] = field(default_factory=list)
    attendance_by_ethnicity: list[dict] = field(default_factory=list)
    school_day_codes: list[dict] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


def parse_date(text: str) -> date | None:
    """Aeries dates: 08/10/2026 from LIST, 8/10/2026 12:00:00 AM from TOTAL."""
    text = (text or "").strip()
    if not text:
        return None
    return datetime.strptime(text.split()[0], "%m/%d/%Y").date()


def grade_label(code: str) -> str:
    code = (code or "").strip()
    if code in GRADE_LABELS:
        return GRADE_LABELS[code]
    return str(int(code)) if code.lstrip("-").isdigit() else code


def grade_order(label: str) -> tuple[int, str]:
    if label == "TK":
        return (-1, "")
    if label == "K":
        return (0, "")
    return (int(label), "") if label.isdigit() else (99, label)


def session_day_id(school_code: str, session_code: str, day: date) -> str:
    return f"{school_code}-{session_code}-{day:%Y%m%d}"


def enrollment_window(
    started: str, ended: str, status: str, left: str
) -> tuple[date | None, date | None]:
    """First and last day a session assignment counts as enrolled.

    Runs from the assignment's start date to its end date; a blank end date is
    open-ended. For a student who is no longer active the window also stops the
    day before the school leave date, the first day they are not enrolled.
    """
    first = parse_date(started)
    last = parse_date(ended)
    leave = parse_date(left)
    if status.strip() and leave is not None:
        last_at_school = leave - timedelta(days=1)
        last = last_at_school if last is None else min(last, last_at_school)
    return first, last


def in_window(day: date, first: date | None, last: date | None) -> bool:
    return (first is None or first <= day) and (last is None or day <= last)


def build_school_tables(
    school_name: str,
    school_code: str,
    raw: RawSchool,
    first_day: date,
    last_day: date,
) -> SchoolTables:
    tables = SchoolTables()

    sessions: dict[str, tuple[str, str]] = {}
    for school, code, name, program, _start, _end in raw.sessions:
        if school.strip() != school_code:
            raise ValueError(
                f"Aeries returned sessions for school {school.strip()!r}, expected {school_code}"
            )
        sessions[code.strip()] = (name.strip(), program.strip())
    if not sessions:
        tables.notes.append("no supplemental attendance sessions")
        return tables

    def in_range(day: date | None) -> bool:
        return day is not None and first_day <= day <= last_day

    scheduled: set[tuple[str, date]] = set()
    for code, day_text in raw.calendar:
        day = parse_date(day_text)
        if code.strip() in sessions and in_range(day):
            scheduled.add((code.strip(), day))

    def here(record_school: str) -> bool:
        # Students bring their records from other schools with them; those
        # belong to the other school, even when the session code is the same.
        return record_school.strip() == school_code

    unknown_sessions: Counter[str] = Counter()

    by_grade: Counter[tuple[str, date, str]] = Counter()
    for count, record_school, code, day_text, grade in raw.present_by_grade:
        if not here(record_school):
            continue
        code, day = code.strip(), parse_date(day_text)
        if code not in sessions:
            unknown_sessions[code] += int(count)
        elif in_range(day):
            by_grade[(code, day, grade_label(grade))] += int(count)

    by_ethnicity: Counter[tuple[str, date, str, str]] = Counter()
    for count, record_school, code, day_text, hispanic, race in raw.present_by_ethnicity:
        code, day = code.strip(), parse_date(day_text)
        if here(record_school) and code in sessions and in_range(day):
            by_ethnicity[(code, day, hispanic.strip(), race.strip())] += int(count)

    present: Counter[tuple[str, date]] = Counter()
    for (code, day, _grade), count in by_grade.items():
        present[(code, day)] += count
    present_by_ethnicity: Counter[tuple[str, date]] = Counter()
    for (code, day, _hispanic, _race), count in by_ethnicity.items():
        present_by_ethnicity[(code, day)] += count

    session_days = sorted(scheduled | set(present) | set(present_by_ethnicity))
    ids = {key: session_day_id(school_code, key[0], key[1]) for key in session_days}

    windows: dict[str, list[tuple[date | None, date | None, int]]] = {}
    for count, record_school, code, started, ended, status, left in raw.enrollment:
        code = code.strip()
        if not here(record_school) or code not in sessions:
            continue
        first, last = enrollment_window(started, ended, status, left)
        windows.setdefault(code, []).append((first, last, int(count)))

    codes: Counter[tuple[str, date, str]] = Counter()
    for row in raw.school_day_codes:
        count, record_school, code, started, ended, status, left, day_text, mark = row
        code, day = code.strip(), parse_date(day_text)
        if not here(record_school) or (code, day) not in ids:
            continue
        first, last = enrollment_window(started, ended, status, left)
        if in_window(day, first, last):
            codes[(code, day, mark.strip())] += int(count)

    absent: Counter[tuple[str, date]] = Counter()
    for (code, day, mark), count in codes.items():
        if mark not in AT_SCHOOL_CODES:
            absent[(code, day)] += count

    over_enrolled = 0
    for key in session_days:
        code, day = key
        name, program = sessions[code]
        enrolled = sum(
            count for first, last, count in windows.get(code, []) if in_window(day, first, last)
        )
        day_present = present[key]
        tables.session_days.append(
            {
                "session_day_id": ids[key],
                "school_code": school_code,
                "school_name": school_name,
                "session_code": code,
                "session_name": name,
                "program_id": program,
                "date": day.isoformat(),
                "scheduled": int(key in scheduled),
                "present": day_present,
                "enrolled": enrolled,
                "absent_from_school": absent[key],
                "adjusted_enrolled": enrolled - absent[key],
            }
        )
        if day_present > enrolled:
            over_enrolled += 1

    for (code, day, grade), count in sorted(
        by_grade.items(), key=lambda item: (item[0][0], item[0][1], grade_order(item[0][2]))
    ):
        tables.attendance_by_grade.append(
            {"session_day_id": ids[(code, day)], "grade": grade, "present": count}
        )
    for (code, day, hispanic, race), count in sorted(by_ethnicity.items()):
        tables.attendance_by_ethnicity.append(
            {
                "session_day_id": ids[(code, day)],
                "hispanic": hispanic,
                "race_code": race,
                "present": count,
            }
        )
    for (code, day, mark), count in sorted(codes.items()):
        tables.school_day_codes.append(
            {"session_day_id": ids[(code, day)], "all_day_code": mark, "students": count}
        )

    if unknown_sessions:
        listed = ", ".join(f"{code or '(blank)'}: {n}" for code, n in sorted(unknown_sessions.items()))
        tables.notes.append(f"present marks left out for sessions not in the session list ({listed})")
    mismatched = sum(1 for key in session_days if present[key] != present_by_ethnicity[key])
    if mismatched:
        tables.notes.append(
            f"{mismatched} session days total differently by grade and by ethnicity"
        )
    if over_enrolled:
        tables.notes.append(f"{over_enrolled} session days have more students present than enrolled")
    absent_codes = sorted({mark for (_c, _d, mark) in codes if mark not in AT_SCHOOL_CODES})
    if absent_codes:
        tables.notes.append(f"school codes counted as absent: {', '.join(absent_codes)}")
    return tables
