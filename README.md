# Afterschool Attendance

Collects attendance and enrollment for the Safe Passages afterschool programs
from Aeries (counts only) and from OUSD Tableau Daily Attendance dashboards.

## Running the five-node pipeline (task.md)

Preferred pipeline (see `task.md` for the design):

```
make all   # node1 -> node2 -> node3 -> node4 -> node5
```

Each node is also independently runnable (`make node3` runs nodes 1–3).
Live runs open a browser for Tableau (node2) and Aeries SSO (node3).
For offline testing against an existing download, pass the folder:

```
.venv/bin/python scripts/node2_tableau_current.py --tableau-folder output/tableau_<ts> --as-of 2026-12-02
.venv/bin/python scripts/node3_gap_check.py --aeries-folder output/<aeries_ts> --as-of 2026-12-01
```

Layout and tables:

```
data/tableau_current/       node2 (current year only, overwritten each run)
data/aeries_raw/<run>/      node3 (raw Aeries pull, as-is)
data/aeries_normalized/     node4 (Tableau-shaped Aeries)
outputs/historical/*.csv   node1 (closed years aggregated, frozen)
outputs/upserts/            node5 (new/changed rows only)
reports/gap_report.csv      node3
reports/reconciliation_report.csv  node5
state/last_upload/          node5 snapshot for the next upsert diff
logs/pipeline.log           every node's audit trail
```

Key: `school_date_ID = {school_code}-{yyyy}-{mm}-{dd}`. Fact tables are long
format with `source` + `pulled_at`:

| Table | Columns |
| --- | --- |
| `school_days` | `school_date_ID, school_code, school_name, date` |
| `attendance_by_grade` | `school_date_ID, grade, attendance_count, source, pulled_at` |
| `attendance_by_race` | `school_date_ID, race, attendance_count, source, pulled_at` |
| `attendance_by_program` | `school_date_ID, program, attendance_count, source, pulled_at` |
| `program_enrollment` | `school_date_ID, program, enrollment, source, pulled_at` |

Inside the rolling window (default 8 weeks, `PIPELINE_WINDOW_WEEKS`) Aeries
wins; outside it Tableau wins. Missing Tableau rows are gap-filled from
Aeries. Race mapping is `config/race_codes.csv` (Aeries code -> Tableau
label; `Hispanic = Y` -> `Latino`).

Legacy single-shot commands (`make historical`, `make latest`,
`make Attendance`, `make Tableau`) still work and use the old
`session_day_id` tables under `output/`.

## Running it

### Aeries only

```
make Attendance
```

A Chrome window opens on the Aeries login page. Finish signing in there, then
press Enter in the terminal. For each school in `config/schools.csv` the script
switches Aeries to that school, runs seven queries on the Aeries Query page, and
at the end writes a folder named for the time the run started:

```
output/2026-11-24_141503/
    session_days.csv
    attendance_by_grade.csv
    attendance_by_ethnicity.csv
    school_day_codes.csv
    race_codes.csv
```

The run covers August 1 through eight days ago, because schools can take a week
to enter attendance. To pick the last day yourself:

```
.venv/bin/python src/main.py --through 2026-11-20
```

If a school fails (no access, a rejected query), the script prints
`Failed to gather data for <school>` and continues with the others.

### `make historical`

Downloads Tableau custom views (All Students + Grade + Ethnicity Group
breakdowns) and writes:

```
output/historical_<timestamp>/
    session_days.csv              # normalized, all years from Tableau
    attendance_by_grade.csv       # View by Group = Grade
    attendance_by_ethnicity.csv   # View by Group = Ethnicity (race/ethnicity labels)
    README.txt
```

Tableau is the historical source of truth (`Present Total` → `present`). Raw
crosstabs stay under `output/tableau_<timestamp>/` as
`<dashboard>.csv`, `<dashboard>__grade.csv`, `<dashboard>__ethnicity.csv`.

### `make latest`

Weekly current-year compile:

1. Download Tableau custom views.
2. Scrape Aeries for the current school year through yesterday (SSO pause).
3. Start from Tableau rows for the current academic year, then prefer Aeries for:
   - the past 60 days (~two months)
   - matched days where Tableau `present` is 0 and Aeries `present` is > 0

```
output/latest_<timestamp>/
    session_days.csv              # source column is tableau or aeries
    attendance_by_grade.csv       # Tableau Group breakdown (current year)
    attendance_by_ethnicity.csv   # Tableau Group breakdown (current year)
    README.txt
```

OUSD reports Tableau refreshes about every 24 hours; demogs and attendance can
still lag on different clocks. Exact day-level matches are strong overall, but
large Tableau zeros vs Aeries counts show up as sync holes — hence the Aeries
overlay on zeros and the recent window. Grade/ethnicity files stay Tableau-only
for now (Aeries overlay applies to session totals).

### Tableau download only

```
make Tableau
```

A Chrome/Chromium window opens, signs in with `TABLEAU_USERNAME` /
`TABLEAU_PASSWORD`, opens each configured custom view, and downloads Crosstab
sheet `WS - Daily Atten` (CSV) into `output/tableau_<timestamp>/` three times
per dashboard via the **View by Group** parameter:

| File | View by Group | Use |
| --- | --- | --- |
| `<dashboard>.csv` | All Students | session-day totals |
| `<dashboard>__grade.csv` | Grade | `attendance_by_grade.csv` |
| `<dashboard>__ethnicity.csv` | Ethnicity | `attendance_by_ethnicity.csv` |

Tableau has no separate Race View by Group option; **Ethnicity** is the combined
race/ethnicity category list (Latino, African American, Asian, …). Those labels
are written as `ethnicity` (not Aeries `hispanic` + `race_code`).

```
.venv/bin/python src/tableau_main.py --groups grade
.venv/bin/python src/tableau_main.py --groups ethnicity
```

Tableau scraping depends on saved custom views. The date filter on these
dashboards auto-advances to a single day, which leaves the viz empty and blocks
crosstab download, so filters are not set in the scraper. For each workbook you
care about:

1. Open Daily Attendance on [dashboards.ousd.org](https://dashboards.ousd.org).
2. Set Academic Year, View by = School, Network/School/Pathway to the Safe
   Passages schools, Month/Year of Calendar Date = (All), Support Program and
   Sess Num as needed.
3. Save a custom view (name it something like `Safe Passages View`) and make it
   the default for that view.
4. Put the custom-view path on the matching `Dashboard` in `src/tableau.py`
   (`custom_path=...`). Opening the base Daily Attendance URL should redirect to
   that default view; the scraper uses the explicit path.

Dashboards without a `custom_path` are skipped. High Schools is currently
skipped until that workbook loads and a custom view is confirmed.

```
.venv/bin/python src/tableau_main.py --dashboard elementary_middle
.venv/bin/python src/tableau_main.py --dashboard before_care
```

## Setup

- `.env` with `AERIES_USERNAME=<your OUSD email>`, plus
  `TABLEAU_USERNAME` / `TABLEAU_PASSWORD` for Tableau (no SSO).
- `config/schools.csv` with columns `school_name,school_code`. Leave
  `school_code` blank to have it matched by name against the Aeries school list.
  Other columns are ignored.
- `pip install -r requirements.txt`, then `playwright install chromium` if
  Chrome is not installed.

## Tables

`session_days` is the key table. Every other table refers to it by
`session_day_id`, which is `<school code>-<session code>-<YYYYMMDD>`.

| File | One row per | Columns |
| --- | --- | --- |
| `session_days.csv` | school, session, day | `session_day_id, school_code, school_name, session_code, session_name, program_id, date, scheduled, present, enrolled, absent_from_school, adjusted_enrolled` |
| `attendance_by_grade.csv` | session day, grade | `session_day_id, grade, present` (`Grade K` → `K`) |
| `attendance_by_ethnicity.csv` | session day, ethnicity | Aeries: `hispanic, race_code`; Tableau: `ethnicity` label |
| `school_day_codes.csv` | session day, school attendance code | `session_day_id, all_day_code, students` |
| `race_codes.csv` | race code | `race_code, description` |

`session_days.present` is the daily total. It equals the sum of `present` in
either breakdown table for that day; a day with nobody marked present has
`present = 0` and no rows in the breakdown tables.

A value that is blank in Aeries is written as `N/A`. That happens in three
columns: `hispanic`, `race_code` and `all_day_code`. In `all_day_code`, `N/A`
means the student has a school attendance record that day with no all-day code,
which counts as being at school. pandas reads `N/A` as a missing value unless
`read_csv` is given `keep_default_na=False`.

A session is one Aeries supplemental attendance session (for example "Master
List - After School"); `program_id` is its funding program (for example
`ASES22`). Every session a school has is included, so filter on `session_name`
or `program_id` for a single program. Some schools have more than one
afterschool list: United For Success has one for 21st Century and one for ASES.

## How the numbers are defined

- **Session day**: a day the session was scheduled to meet, or had at least one
  student marked present. `scheduled` is 1 when the day is on the session's
  Aeries calendar. A scheduled day with nobody present is either a day off or
  attendance not entered yet.
- **Present**: students with an attendance record in the session that day.
  Students who have since left the school are included. Records a transfer
  student brought from another school are not; they count at that school.
- **Grade**: the student's grade now, as `TK`, `K`, `1`...`12`.
- **Ethnicity**: Aeries stores a Hispanic flag (`Y`, `N` or blank) and race
  codes separately. Both are kept, using the first race code only, so a student
  with several races is counted under the first. `race_codes.csv` has the labels.
- **Enrolled**: session assignments that cover the day, from the start date to
  the end date. A blank end date means still enrolled. For a student who has
  left the school, enrollment stops the day before the school leave date.
- **Absent from school**: enrolled students whose school attendance for that
  day has an all-day code other than blank or `T`.
- **Adjusted enrolled**: `enrolled - absent_from_school`, the enrolled students
  who were at school that day.

Two of these rest on assumptions that Aeries Query could not confirm:

- Aeries Query has no descriptions for the all-day codes, so "everything except
  blank and `T` (tardy) is an absence" is a judgment call. It is one line,
  `AT_SCHOOL_CODES` in `src/tables.py`, and `school_day_codes.csv` has the raw
  counts per code so the adjustment can be recomputed.
  **It is wrong for at least MetWest**, where most enrolled students carry `L`
  or `F` on every day and so count as absent from school. Until those codes
  are confirmed, do not use `absent_from_school` or `adjusted_enrolled` there.
- The leave date is treated as the first day the student is no longer enrolled.

## Privacy

Only counts are written. Six of the seven queries are `TOTAL` queries, so Aeries
does the counting. The seventh reads each student's race code and its label,
with no name or ID, and is reduced to the list of distinct codes in memory.

Some counts are small. A row in `attendance_by_ethnicity.csv` can be a single
student, so treat that file with the same care as student data.

## Tests

```
make Test
```

`tests/test_tables.py` checks the arithmetic. `tests/test_query.py` drives the
real query client against a local copy of how the Aeries Query page behaves.
Neither needs an Aeries login.

## Notes

- `API_INFO.md` describes how the Aeries Query page works and the tables used.
- Not read any more, and left where they were: `config/holidays.csv`,
  `input/All_Schools.csv`, `cache/`, and earlier files in `output/`.
  `cache/enrollment/` and `output/reports/` hold student-level data from the
  previous version.
