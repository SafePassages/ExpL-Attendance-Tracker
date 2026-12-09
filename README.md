# ExpL Attendance Tracker

Downloads Safe Passages afterschool attendance from the OUSD Tableau Daily
Attendance dashboards and turns it into CSV tables for upload to Zoho.
Attendance is aggregate counts only; no student-level data is written.

The pipeline is a set of task folders run in order by `make`. Each task reads
from its `input/` (symlinks to earlier tasks' outputs) and writes only to its
own `output/`.

```
download-tableau  ->  transform-data  ->  generate-school-days
```

## Setup

Runs locally on macOS with Python 3.12.

```
uv venv .venv
uv pip install pandas openpyxl playwright python-dotenv
.venv/bin/playwright install chromium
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
make help
```

Run from the repo root. A failing step stops `make etl`.
`make download-tableau` opens a visible Chromium window; leave it alone until
it closes. The later steps can be rerun on their own without downloading again.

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

For each of the 6 downloads: drops unused columns, renames the rest,
fills down the header-style columns that Tableau leaves blank, fails if any
blank remains, and adds `school_code`. Writes a CSV per download to
`transform-data/output/` with columns:

`school_year, school_name, date, group, support_program, sess_num, present, absent, session_enrollment, school_code`

`school_code` is parsed from the Tableau school name (`"Chabot - 106"` ->
`106`). Coliseum College Prep (CCPA) reports both its 6-8 and 9-12 programs
under code `232`, so it becomes `232-2627` (6-8) and `232-2628` (9-12) using
the session number.

### `generate-school-days`

Builds `generate-school-days/output/school_days.csv`: every school code x every
date that appears in any download.

| Column | Example |
|---|---|
| `school_date_id` | `106-2026-08-10` (`{school_code}-{yyyy}-{mm}-{dd}`) |
| `school_code` | `106` |
| `school_name` | `Chabot` (from `schools.csv`) |
| `date` | `2026-08-10` |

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
duplicated (delete the copy). This file is matched by `*.csv` in `.gitignore`,
so it is not tracked by git; keep a copy.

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
- **Rebuilding an `input/` symlink:** create it from inside the `input/` folder
  with a relative path, e.g.
  `cd transform-data/input && ln -s ../../download-tableau/output/*.xlsx .`

## Not built yet

- `attendance_by_program`, `attendance_by_grade`, `attendance_by_race` (with
  `school_date_id`, `attendance_count`, `source`, `pulled_at`).
- A validate step that checks the tables against each other.

Out of scope for now: the before-care dashboard, Aeries, enrollment, and
automating the Zoho upload (done by hand).

## `legacy/`

The previous pipeline (Tableau and Aeries), kept for reference only. The new
pipeline does not use it.
