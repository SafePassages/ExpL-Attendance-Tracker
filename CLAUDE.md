# ExpL Attendance Tracker: Refactor Brief

This repo root is where the ground-up rewrite of the ETL pipeline is built. The old pipeline's code is in `legacy/` (formerly `src/`). Read this file fully before touching anything. Where this file says "open question", **ask Brandon; do not guess.**

## 0. How we work

- **One task (or smaller) at a time.** Brandon wants to move slowly. Never build the whole pipeline in one go. Finish a task, let him review, then move on.
- **Build together, from scratch.** Read the old code in `legacy/` for what it reveals about the websites and how to scrape them. Do not copy its structure. Rebuild each block with Brandon.
- **Brandon writes much of the code himself.** Keep his structure, function names, and style when helping; fix and fill in rather than rewrite. `transform-data` is his; ask before editing it beyond obvious one-line bug fixes. He edits `schools.csv` himself.
- **Simple over clever.** The old code was AI-generated and over-engineered (speculative retries, fallbacks, config layers). Add machinery only to handle failures that have actually been observed. Delete anything speculative.
- **Do not touch `legacy/`.** It holds the old pipeline (Tableau and Aeries code) and is frozen. Read it for reference only; never edit it, import it, or depend on it.
- **No PII in any output.** Attendance is aggregate counts only.
- **No new dependencies without asking.**
- **Never read, print, or log `.env`.** It holds Tableau credentials.
- Brandon prefers **complete scripts over snippets** when you propose code.
- `make download-tableau` (and `make etl`) opens a browser and logs in with Brandon's credentials. Let Brandon run it; you can run the later tasks against the existing downloads.

## 1. Goal

Reach a point where one command runs: download from Tableau, transform, and write the CSV tables Brandon uploads to Zoho by hand as upserts.

**Milestone:** `make etl` runs start to finish (download, transform, validate) and produces the four CSVs below. Download, transform, and `school_days` work today; the three attendance tables and validate are not built yet (see section 5).

**Out of scope for now:** the before-care Tableau workbook (`AfterSchool_Attendance_BeforeCare`), Aeries integration, enrollment (`program_enrollment`, `attendance_by_ethnicity`), automation (Azure / GitHub Actions), and the Zoho upload itself (manual).

## 2. Data source

**Tableau is the source of truth.** Aeries is on hold. Tableau lags real life by roughly 2-3 weeks because site supervisors submit data late; this is a data-entry lag, not a Tableau problem, and is accepted.

Tableau refreshes about every 24 hours. The saved default view in Tableau selects the school year. **The pipeline contains no school-year logic**; to run another year, Brandon changes the saved view by hand.

### Downloads: 6 files

Two Tableau projects, three views each:

| Project | Code | Workbook | Views |
|---|---|---|---|
| Elementary / Middle | `elem_midd` | `AfterSchool_Attendance_2425_ElementaryMiddle` | program, grade, race |
| High School | `high` | `AfterSchool_Attendance_2425_HighSchools` | program, grade, race |

- Each download is a crosstab **Excel (`.xlsx`)** of sheet `WS - Daily Atten`, saved directly as `download-tableau/output/{code}_{view}.xlsx`, e.g. `elem_midd_program.xlsx`, `high_race.xlsx`. (CSV was tried first; Tableau's CSV export is UTF-16 tab-separated and caused decode errors, so Brandon switched to Excel. `openpyxl` is installed.)
- Overwrite same-named files on each run.
- All 6 downloads happen in **one Playwright session**; do not close and reopen the browser between downloads.
- Browser: Playwright's bundled Chromium, `headless=False`.
- The high school dashboard is slow. It gets a 120 s timeout (`HIGH_TIMEOUT`) vs Playwright's 30 s default.
- Login uses `TABLEAU_USERNAME` / `TABLEAU_PASSWORD` from `.env`, loaded with `python-dotenv` (`load_dotenv()`).
- Record the download time; it becomes `pulled_at` (not yet implemented; see open questions).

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
| `YR1` (elem_midd) / `YR` (high) | `school_year` | e.g. `2026-27`. Kept for now |
| `Network, School, or Pathway` | `school_name` | `"{tableau name} - {school code}"`; `school_code` is parsed from it |
| `Month, Day, Year of Calendar Date` | `date` | Text like `August 10, 2026`; parse with `format="%B %d, %Y"` |
| `Group` | `group` | Race (Ethnicity) or grade, depending on the view; `All Students` in the program view |
| `Supp Prog` | `support_program` | Funding program, e.g. `ASES22`, `ELOP22`, `21CCLC`, `ASSETS` |
| `Sess Num` | `sess_num` | Integer, e.g. `2627`. Present in **all three views**, including race |
| `Present Total` | `present` | **Attendance count (the important one)** |
| `Absent Total` | `absent` | Kept in transform output; not output to Zoho for now |
| `Session Enrollment` | `session_enrollment` | Kept in transform output; enrollment out of scope |
| `Program Days By Month`, `Max Session Enrollment`, `ADA pct`, `Present / Program Days` | (dropped) | |

- The view is already at school level. Network and pathway rows do not appear.
- Tableau school names are **not normalized**. Always identify a school by **`school_code`**, never by name.
- Observed `(school_code, sess_num)` pairs (2026-27): most schools have 1-3 sessions (`2627`, `2628`, `2629`); Laurel uses `2528`-`2531`. Every pair appears in all three views of its project.

### `schools.csv` (school name lookup)

- Lives at `generate-school-days/input/schools.csv`. Brandon maintains it. Note: `.gitignore` has `*.csv`, so it is not tracked.
- Columns: `School_Name, Short_Hand, OUSD_Code` (spaces after commas; read with `skipinitialspace=True`, `dtype=str`).
- **One row per school code.** `OUSD_Code` matches the pipeline's `school_code` (including `232-2627` / `232-2628` for CCPA). `School_Name` feeds `school_name` in `school_days`.
- `generate-school-days` fails loudly if any code in the data has zero or more than one row here (e.g. a new school, or duplicate rows).

## 3. Output tables

Each is written as a CSV with exactly the column names Zoho expects. **All Zoho field names are lowercase.**

1. **`school_days`**: `school_date_id`, `school_code`, `school_name`, `date` (**built**: `generate-school-days/output/school_days.csv`)
2. **`attendance_by_program`**: `school_date_id`, `program`, `attendance_count`, `source`, `pulled_at`
3. **`attendance_by_grade`**: `school_date_id`, `grade`, `attendance_count`, `source`, `pulled_at`
4. **`attendance_by_race`**: `school_date_id`, `race`, `attendance_count`, `source`, `pulled_at`

- `attendance_count` = `Present Total` (`present`).
- `source` is always the literal `tableau` (until Aeries returns).
- `pulled_at` is the datetime of the data download.
- **No enrollment column** for now.

### `school_code`

- Text, parsed in `transform-data` (`add_school_code`) from `"{name} - {code}"`.
- **CCPA exception:** CCPA 6-8 and 9-12 share Tableau code `232`, so its code becomes `232-{sess_num}`: `232-2627` (6-8, elem_midd project) and `232-2628` (9-12, high project). This is a single hard-coded rule in transform; every later task just reads `school_code`.
- MLA is **already split by Tableau** into distinct codes (`152` TK-5, `235` 6-8); nothing to do.

### `school_date_id`

- Deterministic: **`{school_code}-{yyyy}-{mm}-{dd}`**, e.g. `106-2026-08-10`, `232-2627-2026-08-10`. (So IDs do not all have the same number of `-` parts; never split an ID to recover its pieces.)
- It is **not** a pandas index. Every table must be able to derive the same ID independently from `school_code` and `date`.
- Sessions are **not** part of the ID (except via CCPA's code). Multiple sessions at a school on a day are separate rows in the attendance tables under the same `school_date_id`.

### `school_days` (the glue table)

- Every school code found in the downloads x every date **observed in at least one download** (Brandon's decision; not every calendar date). Currently 16 schools x 95 dates = 1,520 rows.
- If data exists for a holiday, site coordinators are responsible for marking it as a holiday in Tableau. We do not maintain a calendar.

## 4. Pipeline design

HRDAG-style (Patrick Ball) task folders, one per step, orchestrated by a **Makefile**. The "DAG" is simply a Makefile with one target per task, plus an `etl` target that runs them in order.

```
ExpL-Attendance-Tracker/
  Makefile               etl, download-tableau, transform-data, generate-school-days, help
  CLAUDE.md
  README.md
  download-tableau/      output/ (6 xlsx)                src/main.py
  transform-data/        input/ (symlinks to 6 xlsx)      output/ (6 csv)          src/main.py
  generate-school-days/  input/ (symlinks to 6 csv + schools.csv)  output/school_days.csv  src/main.py
  legacy/                old pipeline, frozen
```

- Each task folder has `input/` (only if the task has inputs), `output/`, and `src/main.py`.
- Scripts are run **from the repo root** (`.venv/bin/python <task>/src/main.py`, which is what the Makefile does); `transform-data` and `generate-school-days` use root-relative paths.
- A task's `input/` contains **relative symlinks** to the `output/` files of earlier tasks. Create them from inside `input/`, e.g. `cd transform-data/input && ln -s ../../download-tableau/output/*.xlsx .`. Do **not** use plain `ln` (hard links go stale when the upstream file is rewritten).
- Inputs are never edited in place. A task only writes to its own `output/`.
- The pipeline is **local only** (Brandon's Mac). Python 3.12 in `.venv` (made with `uv venv .venv`; install with `uv pip install ...`). Packages in use: `playwright`, `pandas`, `openpyxl`, `python-dotenv`. `requirements.txt` does not yet list `python-dotenv`.

### Task order

1. **download-tableau** (done): one Playwright session, 6 xlsx downloads into `output/`.
2. **transform-data** (done): load the 6 xlsx files, drop/rename columns, `ffill`, fail on any remaining NA, add `school_code` (with the CCPA rule), write 6 CSVs with the same stems.
3. **generate-school-days** (done): `school_days.csv` from observed dates x school codes, named via `schools.csv`.
4. **export / attendance tables** (next): build `attendance_by_program`, `attendance_by_grade`, `attendance_by_race` with `school_date_id`, `source`, `pulled_at`. Needs the `program` decision and `pulled_at` (open questions).
5. **validate** (final task before the DAG is "done"): hard checks. Failure stops the pipeline.
- **program-analysis** (exploratory, before the hard-check rule is locked): logic table of which schools have more than one `support_program` / `sess_num`, what each tracks (before-school, after-school, grant), and whether a student can appear in more than one. Decides whether program totals can be compared exactly against grade/race totals.

### Hard checks (validate task)

- For each `school_date_id`, attendance summed across program, grade, and race should agree. A mismatch is a **hard failure**, not a warning.
- Every `school_date_id` in an attendance table exists in `school_days`.
- IDs are unique where they should be.
- Program totals may legitimately exceed grade/race totals where a student attends more than one program (e.g. before-school and after-school). The exact rule comes from program-analysis. Do not hard-code the check until then.

## 5. Status

**Done (2026-12-08 / 09):**
- Audited the old scraper; dropped its over-engineering (saved session state, dataclasses/argparse, synthetic-click fallbacks, swallowed errors, timestamped folders).
- `download-tableau`, `transform-data`, `generate-school-days` and the Makefile work: `make etl` runs end to end and produces `school_days.csv`.
- Reorganized repo: rewrite lives at the root; old `src/` renamed `legacy/`; `refactor/` removed.

**Next:**
- Decide `pulled_at` and how it reaches later tasks.
- Decide what becomes `program` in `attendance_by_program`.
- Build the export task (three attendance tables), then validate.
- Add `python-dotenv` to `requirements.txt` (ask first).
- Leftovers at the root not used by the new pipeline: `docs/`, `notebooks/`, `.session/`, `.cursor/`, `requirements.txt` (still lists the old set). Ask Brandon before removing.

## 6. Open questions

Ask Brandon before depending on any of these.

- **Meaning of `program`:** What exactly becomes `program` in `attendance_by_program` (`support_program`, `sess_num`, or both)?
- **`pulled_at`:** Timestamp of the download, or of the pipeline run? Which timezone? How is it passed from `download-tableau` to later tasks (e.g. a file in `output/`, or the files' mtime)?
- **`Sess Num`:** Are codes year-specific (they look like `2627` = 2026-27, but Laurel uses `2528`-`2531`)? If CCPA's change next year, update `add_school_code` and `schools.csv`.
- **Hard check rule:** Depends on the program-analysis findings (see section 4).
- **Absent Total:** Dropped from output for now; confirm it stays out.
- **Enrollment:** `Session Enrollment` vs `Max Session Enrollment` is not understood. A separate Tableau enrollment project exists with unknown accuracy. Deferred.
- **Tableau vs Aeries:** Still need to understand the differences. Deferred while Aeries is on hold.
