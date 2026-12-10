# ExpL Attendance Tracker: Refactor Brief

This repo root is where the ground-up rewrite of the ETL pipeline is built. The old pipeline's code is in `legacy/` (formerly `src/`). Read this file fully before touching anything. Where this file says "open question", **ask Brandon; do not guess.**

## 0. How we work

- **One task (or smaller) at a time.** Brandon wants to move slowly. Never build the whole pipeline in one go. Finish a task, let him review, then move on.
- **Build together, from scratch.** Read the old code in `legacy/` for what it reveals about the websites and how to scrape them. Do not copy its structure. Rebuild each block with Brandon.
- **Brandon writes much of the code himself.** Keep his structure, function names, and style when helping; fix and fill in rather than rewrite. `transform-data` is his; ask before editing it beyond obvious one-line bug fixes or changes he asked for. He edits `schools.csv` himself.
- **Simple over clever.** The old code was AI-generated and over-engineered (speculative retries, fallbacks, config layers). Add machinery only to handle failures that have actually been observed. Delete anything speculative.
- **Do not touch `legacy/`.** It holds the old pipeline (Tableau and Aeries code) and is frozen. Read it for reference only; never edit it, import it, or depend on it.
- **No PII in any output.** Attendance is aggregate counts only.
- **No new dependencies without asking.**
- **Never read, print, or log `.env`.** It holds Tableau credentials.
- Brandon prefers **complete scripts over snippets** when you propose code.
- `make download-tableau` (and `make etl`) opens a browser and logs in with Brandon's credentials. Let Brandon run it; you can run the later tasks against the existing downloads.
- **pre-commit** is installed as a git hook (`.pre-commit-config.yaml`): pre-commit-hooks basics, `ruff --fix`, `ruff-format`, and a hook that blocks `.env` / binary data files. `ruff-format` rewrites Python on commit, so files may change on disk after Brandon commits; take the on-disk version as current. Check code with `.venv/bin/pre-commit run --files <paths>`.

## 1. Goal

One command runs: download from Tableau, transform, and write the CSV tables that Zoho Analytics imports (upserts) from the committed files.

**Status:** `make etl` runs end to end and writes the four Zoho-ready CSVs to `compile-output-files/output/`. The remaining milestone piece is a **validate** task (section 4).

**Out of scope for now:** the before-care Tableau workbook (`AfterSchool_Attendance_BeforeCare`), Aeries integration, a separate enrollment table (`program_enrollment`, `attendance_by_ethnicity`), automation (Azure / GitHub Actions), and the Zoho upload itself (Zoho Analytics will pull the committed CSVs by scheduled URL import; Zoho Creator is only for alert emails, split off from this upload).

## 2. Data source

**Tableau is the source of truth.** Aeries is on hold. Tableau lags real life by roughly 2-3 weeks because site supervisors submit data late; this is a data-entry lag, not a Tableau problem, and is accepted.

Tableau refreshes about every 24 hours, believed to be overnight (unverified). The saved default view in Tableau selects the school year. **The pipeline contains no school-year logic**; to run another year, Brandon changes the saved view by hand.

### Downloads: 6 files

Two Tableau projects, three views each:

| Project | Code | Workbook | Views |
|---|---|---|---|
| Elementary / Middle | `elem_midd` | `AfterSchool_Attendance_2425_ElementaryMiddle` | program, grade, race |
| High School | `high` | `AfterSchool_Attendance_2425_HighSchools` | program, grade, race |

- Each download is a crosstab **Excel (`.xlsx`)** of sheet `WS - Daily Atten`, saved directly as `download-tableau/output/{code}_{view}.xlsx`, e.g. `elem_midd_program.xlsx`, `high_race.xlsx`. (CSV was tried first; Tableau's CSV export is UTF-16 tab-separated and caused decode errors, so Brandon switched to Excel.)
- Overwrite same-named files on each run.
- All 6 downloads happen in **one Playwright session**; do not close and reopen the browser between downloads.
- Browser: Playwright's bundled Chromium, `headless=True` (Brandon confirmed headless runs work, 2026-12-10).
- The high school dashboard is slow. It gets a 120 s timeout (`HIGH_TIMEOUT`) vs Playwright's 30 s default.
- Login uses `TABLEAU_USERNAME` / `TABLEAU_PASSWORD` from `.env`, loaded with `python-dotenv` (`load_dotenv()`).

### Tableau site facts (verified 2026-12-08)

- Base URL `https://dashboards.ousd.org`. Plain username/password login at `/#/signin` (`input[name="username"]`, `input[name="password"]`, button "Sign In"); done when the URL leaves `#/signin`. No SSO.
- The "2425" in the workbook names is historical only; all years' data is inside the dashboard. Ignore it.
- View URL: `/views/{workbook}/DailyAttendance?:embed=y`. This opens Brandon's **saved default view** (school year + school filters); no custom-view GUID needed.
- The breakdown is the **View by Group** parameter: `All Students` (saved default) = program view, `Grade` = grade view, `Ethnicity` = race view (Tableau has no separate race option). Set it by appending `&View%20by%20Group=Grade` (or `Ethnicity`) to the URL; the saved filters are preserved. No need to click the dropdown. (The address bar does not change when filters are changed by hand; that's normal.)
- Page is ready when the toolbar download button `[data-tb-test-id="viz-viewer-toolbar-button-download"]` appears.
- **High school hangs** intermittently on load / filter change. Fix observed by Brandon: click **Pause** (auto updates), icon `[data-tb-test-id="tb-icons-DatasourceCanPauseIcon"]`, after the first high school page loads. The pause persists across the later URL loads in the session.
- Crosstab dialog: toolbar Download -> menuitem "Crosstab" -> dialog with sheet tiles `[role="option"][title="..."]` (sheets: `Demogs Fresh Date`, `WS - Daily Atten`). **Select the format (Excel) before the sheet** (changing format resets the sheet). **Sheet tiles toggle on click and may open already selected**, so click only if `aria-selected != "true"`, then confirm it is selected. Then click the dialog's "Download" button inside `page.expect_download()`.

### Crosstab columns (identical across both projects, except the year header)

Header-style columns (year, school, date, program) are filled only in the first row of each group, with NAs below. **`DataFrame.ffill()` fixes this.** `transform-data` drops/renames as follows:

| Tableau column | Renamed to | Notes |
|---|---|---|
| `YR1` (elem_midd) / `YR` (high) | `school_year` | e.g. `2026-27` |
| `Network, School, or Pathway` | `school_name` | `"{tableau name} - {school code}"`; `school_code` is parsed from it |
| `Month, Day, Year of Calendar Date` | `date` | Text like `August 10, 2026`; parse with `format="%B %d, %Y"` |
| `Group` | `group` | Race (Ethnicity) or grade, depending on the view; always `All Students` in the program view |
| `Supp Prog` | `support_program` | Funding program: `ASES22`, `ELOP22`, `21CCLC`, `ASSETS` |
| `Sess Num` | `sess_num` | Integer, e.g. `2627`. Present in all three views |
| `Present Total` | `present` | **Attendance count (the important one)** |
| `Absent Total` | `absent` | Kept in transform output; not output to Zoho |
| `Session Enrollment` | `session_enrollment` | Output to Zoho as `enrollment`. Always equals `present + absent` |
| `Program Days By Month`, `Max Session Enrollment`, `ADA pct`, `Present / Program Days` | (dropped) | |

transform then adds `school_code` and `school_date_id` (section 3).

- The view is already at school level. Network and pathway rows do not appear.
- Tableau school names are **not normalized**. Always identify a school by **`school_code`**, never by name.
- **Sessions:** most schools have 1-3 `sess_num` values per day (Laurel uses `2528`-`2531`). Sessions are not before-school programs, but **a student can be enrolled in more than one session** (Brandon, 2026-12-10), so summing across sessions can double-count students. **Sessions are kept separate in the output; never sum across them in the pipeline.** Each session has exactly one support program, and `(school_date_id, label, sess_num)` is unique in every view.

### `schools.csv` (school name lookup)

- Lives at `generate-school-days/input/schools.csv`; tracked in git. Brandon maintains it.
- Columns: `School_Name, Short_Hand, OUSD_Code` (spaces after commas; read with `skipinitialspace=True`, `dtype=str`).
- **One row per school code.** `OUSD_Code` matches the pipeline's `school_code` (including `232-2627` / `232-2628` for CCPA). `School_Name` feeds `school_name` in `school_days`.
- `generate-school-days` fails loudly if any code in the data has zero or more than one row here (e.g. a new school, or duplicate rows).

## 3. Output tables

Written to `compile-output-files/output/` (committed to git; it is the public output). Column names are exactly what Zoho expects; **all Zoho field names are lowercase.**

1. **`school_days.csv`**: `school_date_id`, `school_code`, `school_name`, `date`
2. **`attendance_by_program.csv`**: `school_date_id`, `program`, `session_number`, `attendance_count`, `enrollment`, `source`, `pulled_at`
3. **`attendance_by_grade.csv`**: `school_date_id`, `grade`, `session_number`, `attendance_count`, `enrollment`, `source`, `pulled_at`
4. **`attendance_by_race.csv`**: `school_date_id`, `race`, `session_number`, `attendance_count`, `enrollment`, `source`, `pulled_at`

- One row per `(school_date_id, label, session_number)`. **No aggregation** across sessions (see section 2).
- `session_number` = `sess_num`. `attendance_count` = `present`. `enrollment` = `session_enrollment` (= present + absent; it varies day to day).
- `program` = `support_program` (`group` is always "All Students" in the program view).
- `grade` and `race` are Tableau's labels as is (`Grade 1`, `Grade 10`, ..., `African American`, `Not Reported`, ...). Brandon wants grade labels kept as is.
- `source` is always the literal `tableau` (until Aeries returns).
- `pulled_at` = the time `zoho-layout` runs, local time, `YYYY-MM-DD HH:MM:SS`. The date is what matters (Tableau is believed to refresh overnight).

### `school_code`

- Text, parsed in `transform-data` (`add_school_code`) from `"{name} - {code}"`.
- **CCPA exception:** CCPA 6-8 and 9-12 share Tableau code `232`, so its code becomes `232-{sess_num}`: `232-2627` (6-8, elem_midd project) and `232-2628` (9-12, high project). This is a single hard-coded rule in transform; every later task just reads `school_code`.
- MLA is **already split by Tableau** into distinct codes (`152` TK-5, `235` 6-8); nothing to do.

### `school_date_id`

- Deterministic: **`{school_code}-{yyyy}-{mm}-{dd}`**, e.g. `106-2026-08-10`, `232-2627-2026-08-10`. (IDs do not all have the same number of `-` parts; never split an ID to recover its pieces.)
- Built in two places: `transform-data` (`add_school_date_id`, carried into the attendance tables) and `generate-school-days` (which must build IDs for every school x date, including combinations with no data). It is **not** a pandas index.

### `school_days` (the glue table)

- Every school code found in the downloads x every date **observed in at least one download** (Brandon's decision; not every calendar date). 16 schools x 95 dates = 1,520 rows as of 2026-12-09.
- If data exists for a holiday, site coordinators are responsible for marking it as a holiday in Tableau. We do not maintain a calendar.

## 4. Pipeline design

HRDAG-style (Patrick Ball) task folders, one per step, orchestrated by a **Makefile**: one target per task, plus `etl` (all tasks in order) and `help`.

```
ExpL-Attendance-Tracker/
  Makefile
  download-tableau/      output/ 6 xlsx                                   src/main.py
  transform-data/        input/ -> 6 xlsx            output/ 6 csv          src/main.py
  generate-school-days/  input/ -> 6 csv + schools.csv  output/school_days.csv  src/main.py
  zoho-layout/           input/ -> 6 csv             output/ 3 attendance_by_*.csv  src/main.py
  compile-output-files/  input/ -> school_days + 3 attendance tables  output/ (public, committed)  src/main.py
  legacy/                old pipeline, frozen
```

1. **download-tableau**: one Playwright session, 6 xlsx downloads.
2. **transform-data**: load the 6 xlsx, drop/rename columns, `ffill`, fail on any remaining NA, add `school_code` (CCPA rule) and `school_date_id`, write 6 CSVs with the same stems.
3. **generate-school-days**: `school_days.csv` from observed dates x school codes, named via `schools.csv`.
4. **zoho-layout**: per view, stack elem_midd + high, rename to Zoho columns (one row per `(school_date_id, label, session_number)`; fails on a duplicate key), add `source` and `pulled_at`.
5. **compile-output-files**: copy `school_days.csv` and the three attendance tables into one public folder.
6. **validate** (next, not built): hard checks; failure stops the pipeline.

- Each task folder has `input/` (only if the task has inputs), `output/`, and `src/main.py`.
- Scripts run **from the repo root** (`.venv/bin/python <task>/src/main.py`, which is what the Makefile does); paths are root-relative (`download-tableau` uses `__file__`).
- A task's `input/` contains **relative symlinks** (tracked in git) to earlier tasks' `output/` files. Create them from inside `input/`, e.g. `cd zoho-layout/input && ln -s ../../transform-data/output/*.csv .`. Do **not** use plain `ln` (hard links go stale when the upstream file is rewritten).
- Inputs are never edited in place. A task only writes to its own `output/`.
- `.gitignore` ignores every `output/` **except** `compile-output-files/output`.
- Local only (Brandon's Mac). Python 3.12 in `.venv` (`uv venv .venv`; `uv pip install -r requirements.txt`, plus `dev-requirements.txt` for pre-commit / ipykernel).

### Hard checks (validate task)

- For each `school_date_id`, `attendance_count` and `enrollment` summed over each table must be **exactly equal** across program, grade, and race (this is a consistency check between views, not a student count). A mismatch is a hard failure. Holds for all IDs as of 2026-12-10.
- Every `school_date_id` in an attendance table exists in `school_days`.
- `(school_date_id, label, session_number)` is unique in each attendance table; `school_date_id` is unique in `school_days`.

## 5. Status

**Done (2026-12-08 / 09):**
- Audited the old scraper and dropped its over-engineering.
- Built `download-tableau`, `transform-data`, `generate-school-days`, `zoho-layout`, `compile-output-files`, and the Makefile. `make etl` produces the four Zoho-ready CSVs.
- Reorganized the repo (rewrite at root, `legacy/` frozen), added pre-commit.

**Next:**
- Build the **validate** task (checks above) and add it to `make etl`.
- File size is not a concern: `attendance_by_race.csv` (largest) is ~850 KB for ~4 months with sessions and enrollment, so ~2.1 MB per school year. `check-added-large-files` (`--maxkb=1000`) only checks newly *added* files, and the output CSVs are already tracked, so it won't block their updates.
- pre-commit lints/formats `legacy/` too (Brandon's choice; formatting changes there are allowed, logic changes are not). The data-block hook covers `.xls` and `.xlsx`.

## 6. Open questions

Ask Brandon before depending on any of these.

- **Tableau refresh time:** believed overnight; unverified. Matters for what `pulled_at`'s date means.
- **`Sess Num`:** Are codes year-specific (they look like `2627` = 2026-27, but Laurel uses `2528`-`2531`)? If CCPA's change next year, update `add_school_code` and `schools.csv`.
- **Absent Total:** Dropped from Zoho output; confirm it stays out.
- **Enrollment:** `enrollment` uses `Session Enrollment` (Brandon's choice). `Max Session Enrollment` is still not understood and stays dropped. A separate Tableau enrollment project exists with unknown accuracy. Deferred.
- **Session overlap:** how many students are in more than one session? Until known, per-school totals across sessions are student-sessions, not students.
- **Tableau vs Aeries:** Still need to understand the differences. Deferred while Aeries is on hold.
