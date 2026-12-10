# ExpL Attendance Tracker

Downloads Safe Passages afterschool attendance from the OUSD Tableau Daily
Attendance dashboards and turns it into CSV tables for upload to Zoho.
Attendance is aggregate counts only; no student-level data is written.

The pipeline is a set of task folders run in order by `make`. Each task reads
from its `input/` (symlinks to earlier tasks' outputs) and writes only to its
own `output/`.

```
download-tableau -> transform-data -> generate-school-days -> zoho-layout -> compile-output-files
```

The finished files are in **`compile-output-files/output/`**.

## Setup

Runs locally on macOS with Python 3.12.

```
uv venv .venv
uv pip install -r requirements.txt
uv pip install -r dev-requirements.txt   # pre-commit, ipykernel (development only)
.venv/bin/playwright install chromium
.venv/bin/pre-commit install
```

Create `.env` in the repo root:

```
TABLEAU_USERNAME=...
TABLEAU_PASSWORD=...
```

In Tableau, each Daily Attendance dashboard (Elementary/Middle and High
Schools) must have a **saved default view** with the school year and the Safe
Passages schools selected. The pipeline has no school-year logic: to pull a
different year, change the saved view in Tableau.

## Running it

```
make etl                    # everything below, in order
make download-tableau       # opens a browser, logs in, downloads 6 files
make transform-data         # cleans the downloads
make generate-school-days   # builds school_days.csv
make zoho-layout            # builds the attendance tables in Zoho format
make compile-output-files   # collects the 4 public files
make help
```

Run from the repo root. A failing step stops `make etl`.
`make download-tableau` runs Chromium headless (no window). The later steps can be rerun on their own without downloading again.

## Output

`compile-output-files/output/` (committed to git):

| File | Columns |
|---|---|
| `school_days.csv` | `school_date_id, school_code, school_name, date` |
| `attendance_by_program.csv` | `school_date_id, program, session_number, attendance_count, enrollment, source, pulled_at` |
| `attendance_by_grade.csv` | `school_date_id, grade, session_number, attendance_count, enrollment, source, pulled_at` |
| `attendance_by_race.csv` | `school_date_id, race, session_number, attendance_count, enrollment, source, pulled_at` |

- `school_date_id` is `{school_code}-{yyyy}-{mm}-{dd}`, e.g. `106-2026-08-10`.
  It links each attendance row to `school_days`.
- One row per school day, program/grade/race, and **session**. Sessions are
  not summed, because a student can be enrolled in more than one session; a
  sum across sessions counts student-sessions, not students.
- `session_number` is Tableau's Sess Num. `attendance_count` is Present Total.
  `enrollment` is Session Enrollment (always present + absent).
- `program` is Tableau's support program (`ASES22`, `ELOP22`, `21CCLC`,
  `ASSETS`). `grade` and `race` use Tableau's labels (`Grade 1`, `Latino`, ...).
- `source` is always `tableau`. `pulled_at` is when `zoho-layout` ran, local
  time (`YYYY-MM-DD HH:MM:SS`).
- `school_days` has every school x every date that appears in any download.

Tableau lags real attendance by about 2-3 weeks because sites enter data late.

## Tasks

### `download-tableau`

Logs in to `https://dashboards.ousd.org`, opens each dashboard's saved default
view, and downloads the `WS - Daily Atten` crosstab as Excel three times per
dashboard, changing **View by Group**:

| File | Dashboard | View by Group |
|---|---|---|
| `elem_midd_program.xlsx` | Elementary / Middle | All Students (default) |
| `elem_midd_grade.xlsx` | Elementary / Middle | Grade |
| `elem_midd_race.xlsx` | Elementary / Middle | Ethnicity |
| `high_program.xlsx` | High Schools | All Students (default) |
| `high_grade.xlsx` | High Schools | Grade |
| `high_race.xlsx` | High Schools | Ethnicity |

Files are overwritten on each run. The High Schools dashboard is slow and can
hang, so the script pauses its auto updates after the first page loads and
allows it up to 2 minutes per page.

### `transform-data`

For each download: drops unused columns, renames the rest, fills down the
header-style columns that Tableau leaves blank, fails if any blank remains, and
adds `school_code` and `school_date_id`. Writes one CSV per download.

`school_code` is parsed from the Tableau school name (`"Chabot - 106"` ->
`106`). Coliseum College Prep (CCPA) reports both its 6-8 and 9-12 programs
under code `232`, so it becomes `232-2627` (6-8) and `232-2628` (9-12) using
the session number.

### `generate-school-days`

Builds `school_days.csv`: every school code x every date that appears in any
download, with `school_name` from `schools.csv`.

### `zoho-layout`

For each view (program, grade, race): combines the Elementary/Middle and High
School files, renames columns to the Zoho names, and adds `source` and
`pulled_at`. Stops if any school day, program/grade/race, and session appears
more than once.

### `compile-output-files`

Copies `school_days.csv` and the three attendance tables into
`compile-output-files/output/`.

## `schools.csv`

`generate-school-days/input/schools.csv` maps school codes to names:

```
School_Name, Short_Hand, OUSD_Code
Chabot, Chabot, 106
Coliseum College Prep Academy 6-8, CCPA 6-8, 232-2627
...
```

There must be **exactly one row per school code** that appears in the data.
If not, `generate-school-days` stops and lists the codes with 0 or 2+ rows.
That usually means a new school appeared in Tableau (add a row) or a row was
duplicated (delete the copy).

## Troubleshooting

- **Login fails / `fill` error about `None`:** `TABLEAU_USERNAME` or
  `TABLEAU_PASSWORD` is missing from `.env`.
- **Timeout on a High Schools page:** the dashboard is having a slow day;
  rerun. If it keeps happening, raise `HIGH_TIMEOUT` in
  `download-tableau/src/main.py`.
- **`Expected all files ... to be excel`:** something other than the 6 `.xlsx`
  symlinks is in `transform-data/input/` (e.g. `.DS_Store`). Remove it.
- **`Expected no NAs`:** a download has a blank cell that filling down could not
  fix; open the file and check what changed in Tableau.
- **`Each school code needs exactly one row in schools.csv`:** see above.
- **Rebuilding an `input/` symlink:** create it from inside the `input/` folder
  with a relative path, e.g.
  `cd zoho-layout/input && ln -s ../../transform-data/output/*.csv .`
- **Commit fails after `ruff-format` "files were modified":** pre-commit
  reformatted your Python. `git add` the files and commit again.

## Not built yet

- A validate step that stops the pipeline if the tables disagree (program,
  grade, and race totals per school day; IDs present in `school_days`).

Out of scope for now: the before-care dashboard, Aeries, and a separate
enrollment table. Zoho Analytics imports the committed CSVs on a schedule.

## `legacy/`

The previous pipeline (Tableau and Aeries), kept for reference only. The new
pipeline does not use it.
