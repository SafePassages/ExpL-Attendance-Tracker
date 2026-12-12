# ExpL Attendance Tracker

Downloads Safe Passages afterschool attendance from the OUSD Tableau Daily
Attendance dashboards and turns it into CSV tables that Zoho Analytics imports.
Attendance is aggregate counts only; no student-level data is written.

The pipeline is a set of task folders run in order by `make`. Each task reads
from its `input/` (symlinks to earlier tasks' outputs, plus hand-maintained
lookup files) and writes only to its own `output/`.

```
download-tableau -> clean-downloads -> generate-session-uid -> aggregate-schools -> compile-output-files
```

The finished files are written to **`compile-output-files/output/`** (not
tracked in git). The scheduled GitHub workflow publishes them to the `data`
release, which is where Zoho Analytics imports them from.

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
make download-tableau       # logs in to Tableau, downloads 6 files
make clean-downloads        # cleans the downloads
make generate-session-uid   # builds sessions.csv
make aggregate-schools      # builds the attendance tables in Zoho format
make compile-output-files   # collects the 3 public files
make help
```

Run from the repo root. A failing step stops `make etl`.
`make download-tableau` runs Chromium headless (no window). The later steps can
be rerun on their own without downloading again.

## Output

`compile-output-files/output/`, published by the workflow to the `data` release.
Zoho Analytics imports each file by URL on a schedule:

```
https://github.com/SafePassages/ExpL-Attendance-Tracker/releases/download/data/sessions.csv
https://github.com/SafePassages/ExpL-Attendance-Tracker/releases/download/data/attendance_by_grade.csv
https://github.com/SafePassages/ExpL-Attendance-Tracker/releases/download/data/attendance_by_race.csv
```

Use these `github.com/.../releases/download/...` URLs, never the
`release-assets.githubusercontent.com` link they redirect to (it expires).

| File | Columns | Unique key |
|---|---|---|
| `sessions.csv` | `session_id, school_code, school_name, session_number, session_type, program, school_year` | `session_id` |
| `attendance_by_grade.csv` | `session_id, date, grade, attendance_count, enrollment, source, pulled_at` | `session_id, date, grade` |
| `attendance_by_race.csv` | `session_id, date, race, attendance_count, enrollment, source, pulled_at` | `session_id, date, race` |

- A **session** is one program at one school (Tableau's Sess Num).
  `session_id` is `{school_code}-{session_number}`, e.g. `106-2627`. It links
  the attendance tables to `sessions`. A school can have several sessions,
  each with its own program.
- `session_type` is `after_school` or `before_school`, from the hand-maintained
  `session_types.csv`.
- Attendance rows are **per session**. Sessions are never summed in the
  pipeline, because a student can be enrolled in more than one session; a sum
  across a school's sessions counts student-sessions, not students.
- `date` is `YYYY-MM-DD`. `attendance_count` is Tableau's Present Total.
  `enrollment` is Session Enrollment (always present + absent).
- `grade` and `race` use Tableau's labels (`Grade 1`, `Latino`, ...). There is
  no program table: grade and race each add up to the program totals per
  session and date, and the program is in `sessions`.
- `source` is always `tableau`. `pulled_at` is when `aggregate-schools` ran,
  in Pacific time (`YYYY-MM-DD HH:MM:SS`), including on GitHub Actions.

Tableau lags real attendance by about 2-3 weeks because sites enter data late.

## Scheduled runs (GitHub Actions)

`.github/workflows/etl.yml` runs `make etl` and publishes the results:

- **When:** daily at 7am PST (15:00 UTC; 8am during daylight saving), plus on demand from the
  Actions tab ("Run workflow"). Cron is UTC only, scheduled runs can start late,
  and they run from the default branch only. Schedule Zoho's import an hour or
  more after the workflow.
- **Where:** only in `SafePassages/ExpL-Attendance-Tracker`. In forks the job
  is skipped.
- **Secrets:** `TABLEAU_USERNAME` and `TABLEAU_PASSWORD` in the SafePassages
  repo (Settings -> Secrets and variables -> Actions).
- **Output:** the three CSVs replace the files on the `data` release (created on
  the first run if missing), and each run's files are kept as an artifact for
  90 days.
- **To change the time:** edit the `cron` line (`minute hour * * *`, UTC).
- GitHub disables scheduled workflows in a public repo after 60 days with no
  commits; re-enable it from the Actions tab if that happens.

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
allows it up to 5 minutes per page.

### `clean-downloads`

For each download, row by row (no aggregating or joining): drops unused
columns, renames the rest, fills down the header-style columns that Tableau
leaves blank, fails if any blank remains, rewrites `date` as `YYYY-MM-DD`, and
adds `school_code` (parsed from the Tableau school name, `"Chabot - 106"` ->
`106`) and `session_id`. Writes one CSV per download.

### `generate-session-uid`

Builds `sessions.csv`: every session found in the downloads, with its program
and school year from the data, `school_name` from `schools.csv`, and
`session_type` from `session_types.csv`. Stops if a session has more than one
program or school year.

### `aggregate-schools`

For grade and race: combines the Elementary/Middle and High School files,
renames columns to the Zoho names, and adds `source` and `pulled_at`. Stops if
any session, date, and grade/race appears more than once.

### `compile-output-files`

Copies `sessions.csv` and the two attendance tables into
`compile-output-files/output/` (the folder the workflow publishes).

## Lookup files (maintained by hand)

Both live in `generate-session-uid/input/` and are tracked in git.
`generate-session-uid` stops and lists the problem keys if either one has 0 or
2+ rows for a key that appears in the data. That usually means a new school or
session appeared in Tableau (add a row) or a row was duplicated (delete the
copy).

### `schools.csv`: one row per school code

```
School_Name, Short_Hand, OUSD_Code
Chabot, Chabot, 106
Coliseum College Prep Academy, CCPA, 232
...
```

### `session_types.csv`: one row per session

```
school_code,session_number,session_type,note,human_check
106,2627,after_school,...
106,2629,before_school,...
```

`session_type` must be `after_school` or `before_school`. The other columns are
notes for people; the pipeline ignores them. A new school year usually brings
new session numbers, so expect to add rows each year.

## Troubleshooting

- **Login fails / `fill` error about `None`:** `TABLEAU_USERNAME` or
  `TABLEAU_PASSWORD` is missing from `.env`.
- **Timeout on a High Schools page:** the dashboard is having a slow day;
  rerun. If it keeps happening, raise `HIGH_TIMEOUT` in
  `download-tableau/src/main.py`.
- **`Expected all files ... to be excel`:** something other than the 6 `.xlsx`
  symlinks is in `clean-downloads/input/` (e.g. `.DS_Store`). Remove it.
- **`Expected no NAs`:** a download has a blank cell that filling down could not
  fix; open the file and check what changed in Tableau.
- **`... needs exactly one row in schools.csv` / `session_types.csv`:** see
  Lookup files above.
- **`session_type must be one of ...`:** a typo in `session_types.csv`.
- **`Each session needs exactly one program and school year`:** Tableau shows a
  session with two programs, or the same session number in two years. Check
  the downloads before changing anything.
- **Rebuilding an `input/` symlink:** create it from inside the `input/` folder
  with a relative path, e.g.
  `cd aggregate-schools/input && ln -s ../../clean-downloads/output/elem_midd_grade.csv .`
- **Commit fails after `ruff-format` "files were modified":** pre-commit
  reformatted your Python. `git add` the files and commit again.

## Not built yet

- A validate step that stops the pipeline if the tables disagree (grade and
  race totals per session and date; every `session_id` present in `sessions`).

Out of scope for now: the before-care dashboard, Aeries, and a separate
enrollment table.

## `legacy/`

The previous pipeline (Tableau and Aeries), kept for reference only. The new
pipeline does not use it.
