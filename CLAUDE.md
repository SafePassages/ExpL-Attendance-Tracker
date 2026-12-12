# ExpL Attendance Tracker: Refactor Brief

This repo root is where the ground-up rewrite of the ETL pipeline is built. The old pipeline's code is in `legacy/` (formerly `src/`). Read this file fully before touching anything. Where this file says "open question", **ask Brandon; do not guess.**

## 0. How we work

- **One task (or smaller) at a time.** Brandon wants to move slowly. Never build the whole pipeline in one go. Finish a task, let him review, then move on.
- **Build together, from scratch.** Read the old code in `legacy/` for what it reveals about the websites and how to scrape them. Do not copy its structure. Rebuild each block with Brandon.
- **Brandon writes much of the code himself.** Keep his structure, function names, and style when helping; fix and fill in rather than rewrite. `clean-downloads` is his and best shows his style (small single-purpose functions with type hints and a one-line docstring, chained in `main`); ask before editing it beyond obvious one-line bug fixes or changes he asked for. He edits `schools.csv` and `session_types.csv` himself.
- **Simple over clever.** The old code was AI-generated and over-engineered (speculative retries, fallbacks, config layers). Add machinery only to handle failures that have actually been observed. Delete anything speculative.
- **Do not touch `legacy/`.** It holds the old pipeline (Tableau and Aeries code) and is frozen. Read it for reference only; never edit it, import it, or depend on it.
- **No PII in any output.** Attendance is aggregate counts only.
- **No new dependencies without asking.**
- **Never read, print, or log `.env`.** It holds Tableau credentials.
- Brandon prefers **complete scripts over snippets** when you propose code.
- `make download-tableau` (and `make etl`) logs in with Brandon's credentials. Let Brandon run it; you can run the later tasks against the existing downloads.
- **pre-commit** is installed as a git hook (`.pre-commit-config.yaml`): pre-commit-hooks basics, `ruff --fix`, `ruff-format`, and a hook that blocks `.env` / binary data files (`.xls`, `.xlsx`, ...). `ruff-format` rewrites Python on commit, so files may change on disk after Brandon commits; take the on-disk version as current. Check code with `.venv/bin/pre-commit run --files <paths>`. pre-commit also lints/formats `legacy/` (Brandon's choice; formatting changes there are allowed, logic changes are not).

## 1. Goal

One command runs: download from Tableau, clean, and write the CSV tables that Zoho Analytics imports (upserts). A GitHub Actions workflow runs it daily and publishes the tables.

**Status:** `make etl` runs end to end and writes the three Zoho-ready CSVs to `compile-output-files/output/`. The remaining milestone piece is a **validate** task (section 4).

**Downstream (not in this repo):** Zoho Analytics pulls the CSVs from the `data` release by scheduled URL import (upsert on the keys in section 3), e.g. `https://github.com/SafePassages/ExpL-Attendance-Tracker/releases/download/data/sessions.csv` (Brandon confirmed Zoho follows the release redirect, 2026-12-11). Zoho Creator is used only for alert emails and is fed separately, not from this upload.

**Out of scope for now:** the before-care Tableau workbook (`AfterSchool_Attendance_BeforeCare`), Aeries integration, a separate enrollment table, and Azure.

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
- The program views are no longer output to Zoho, but are still downloaded (Brandon's choice): `generate-session-uid` reads them, and the validate task can check grade/race totals against them.
- Overwrite same-named files on each run.
- All 6 downloads happen in **one Playwright session**; do not close and reopen the browser between downloads.
- Browser: Playwright's bundled Chromium, `headless=True` (Brandon confirmed headless runs work, 2026-12-10).
- The high school dashboard is slow. It gets a 5 min timeout (`HIGH_TIMEOUT = 300_000`; 120 s timed out on GitHub Actions, 2026-12-11) vs Playwright's 30 s default. The workflow job limit is 60 min to fit it.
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

Header-style columns (year, school, date, program) are filled only in the first row of each group, with NAs below. **`DataFrame.ffill()` fixes this.** `clean-downloads` drops/renames as follows:

| Tableau column | Renamed to | Notes |
|---|---|---|
| `YR1` (elem_midd) / `YR` (high) | `school_year` | e.g. `2026-27` |
| `Network, School, or Pathway` | `school_name` | `"{tableau name} - {school code}"`; `school_code` is parsed from it |
| `Month, Day, Year of Calendar Date` | `date` | Text like `August 10, 2026`; rewritten in place as `YYYY-MM-DD` |
| `Group` | `group` | Race (Ethnicity) or grade, depending on the view; always `All Students` in the program view |
| `Supp Prog` | `support_program` | Funding program: `ASES22`, `ELOP22`, `21CCLC`, `ASSETS` |
| `Sess Num` | `sess_num` | Integer, e.g. `2627`. Present in all three views |
| `Present Total` | `present` | **Attendance count (the important one)** |
| `Absent Total` | `absent` | Kept in cleaned output; not output to Zoho |
| `Session Enrollment` | `session_enrollment` | Output to Zoho as `enrollment`. Always equals `present + absent` |
| `Program Days By Month`, `Max Session Enrollment`, `ADA pct`, `Present / Program Days` | (dropped) | |

`clean-downloads` then adds `school_code` and `session_id` (section 3).

- The view is already at school level. Network and pathway rows do not appear.
- Tableau school names are **not normalized**. Always identify a school by **`school_code`**, never by name.

### Sessions

- A session (`Sess Num`) is one program at one school. Most schools have 1-3 sessions (Laurel has 4: `2528`-`2531`); 28 in 2026-27. Session numbers are distinct within a school but **not across schools** (`2627` is used at 14 schools), so a session is identified by `school_code` + `sess_num`.
- **Each session has exactly one program** and one school year. A school can have several programs (one per session, e.g. UFSA `228`: 21CCLC, ASES22, ELOP22).
- **Some sessions are before-school care** (Brandon, 2026-12-10); usually the session with the lowest present/enrollment at a multi-session school. Which ones is recorded by hand in `session_types.csv`, not inferred.
- **A student can be enrolled in more than one session**, so summing across sessions can double-count students. **Sessions are kept separate in the output; never sum across them in the pipeline.** Zoho Analytics does any per-school roll-up (split by `session_type`).
- CCPA (`232`) has one Tableau school code for two grade bands; its sessions are `232-2627` (6-8, elem_midd project) and `232-2628` (9-12, high project), both `after_school`. There is no CCPA special case in the code. MLA is already split by Tableau into distinct codes (`152` TK-5, `235` 6-8).

### Lookup files (hand-maintained, in `generate-session-uid/input/`, tracked in git)

`generate-session-uid` fails loudly if any key in the data has zero or more than one row in either file (e.g. a new school or session, or a duplicate row).

- **`schools.csv`**: columns `School_Name, Short_Hand, OUSD_Code` (spaces after commas; read with `skipinitialspace=True`, `dtype=str`). One row per school code; `OUSD_Code` = `school_code` (CCPA is `232`). `School_Name` feeds `school_name`.
- **`session_types.csv`**: columns `school_code, session_number, session_type, note, human_check`. One row per session. `session_type` must be `after_school` or `before_school`; the pipeline reads only the first three columns. First drafted by Claude from present/enrollment rates (2026-12-10), then reviewed and edited by Brandon. New session numbers (e.g. a new school year) need new rows.

## 3. Output tables

Written to `compile-output-files/output/` (gitignored since 2026-12-11; the workflow publishes it to the `data` release, section 4). Column names are exactly what Zoho expects; **all Zoho field names are lowercase with underscores.**

| File | Columns | Key (Zoho upsert match columns) |
|---|---|---|
| `sessions.csv` (UID table) | `session_id, school_code, school_name, session_number, session_type, program, school_year` | `session_id` |
| `attendance_by_grade.csv` | `session_id, date, grade, attendance_count, enrollment, source, pulled_at` | `session_id, date, grade` |
| `attendance_by_race.csv` | `session_id, date, race, attendance_count, enrollment, source, pulled_at` | `session_id, date, race` |

- **`session_id`** = `{school_code}-{sess_num}`, e.g. `106-2627`, `232-2628`. Built once, in `clean-downloads` (`add_session_id`); every later task just reads it. Never split an ID to recover its pieces.
- `sessions` holds everything fixed per session; the attendance tables join to it on `session_id`.
- Attendance tables: one row per `(session_id, date, label)`. **No aggregation** across sessions.
- `date` = ISO `YYYY-MM-DD`. `attendance_count` = `present`. `enrollment` = `session_enrollment` (= present + absent; it varies day to day).
- `grade` and `race` are Tableau's labels as is (`Grade 1`, `Grade 10`, ..., `Grade TK`, `African American`, `Not Reported`, ...). Brandon wants grade labels kept as is.
- **No program table** (dropped 2026-12-10): per `(session_id, date)`, grade and race totals each equal the program view's totals exactly, and `program` is in `sessions`.
- **No school_days table** (dropped 2026-12-10). Missing session-days are just absent rows; sessions run on different schedules, so a full grid would mix "not running" with "not entered".
- `source` is always the literal `tableau` (until Aeries returns).
- `pulled_at` = the time `aggregate-schools` runs, Pacific time (`America/Los_Angeles`, also on GitHub's UTC servers), `YYYY-MM-DD HH:MM:SS`. The date is what matters (Tableau is believed to refresh overnight).

## 4. Pipeline design

HRDAG-style (Patrick Ball) task folders, one per step, each doing one logical job, orchestrated by a **Makefile**: one target per task, plus `etl` (all tasks in order) and `help`.

```
ExpL-Attendance-Tracker/
  Makefile
  download-tableau/      output/ 6 xlsx                                                  src/main.py
  clean-downloads/       input/ -> 6 xlsx                      output/ 6 csv               src/main.py
  generate-session-uid/  input/ -> 6 csv + schools.csv + session_types.csv  output/sessions.csv  src/main.py
  aggregate-schools/     input/ -> 4 grade/race csv            output/ 2 attendance_by_*.csv  src/main.py
  compile-output-files/  input/ -> sessions + 2 attendance tables  output/ (public; published as release assets)  src/main.py
  legacy/                old pipeline, frozen
```

1. **download-tableau**: one Playwright session, 6 xlsx downloads.
2. **clean-downloads**: row-level cleaning only (no aggregation, no joins). Load the 6 xlsx, drop/rename columns, `ffill`, fail on any remaining NA, rewrite `date` as ISO, add `school_code` and `session_id`, write 6 CSVs with the same stems.
3. **generate-session-uid**: `sessions.csv` from the distinct sessions in all 6 cleaned files (fails if a session has 2+ programs or school years), plus `school_name` (`schools.csv`) and `session_type` (`session_types.csv`), each attached with `attach_one` (exactly one match or fail).
4. **aggregate-schools**: for grade and race, stack elem_midd + high, rename to Zoho columns (fails on a duplicate `(session_id, date, label)`), add `source` and `pulled_at`.
5. **compile-output-files**: copy `sessions.csv` and the two attendance tables into one public folder.
6. **validate** (next, not built): hard checks; failure stops the pipeline.

- Each task folder has `input/` (only if the task has inputs), `output/`, and `src/main.py`.
- Scripts run **from the repo root** (`.venv/bin/python <task>/src/main.py`, which is what the Makefile does); paths are root-relative (`download-tableau` uses `__file__`).
- A task's `input/` contains **relative symlinks** (tracked in git) to earlier tasks' `output/` files. Create them from inside `input/`, e.g. `cd aggregate-schools/input && ln -s ../../clean-downloads/output/elem_midd_grade.csv .`. Do **not** use plain `ln` (hard links go stale when the upstream file is rewritten).
- Inputs are never edited in place. A task only writes to its own `output/`.
- `.gitignore` ignores every `output/`, including `compile-output-files/output` (published as release assets, not committed).
- Development: Brandon's Mac, Python 3.12 in `.venv` (`uv venv .venv`; `uv pip install -r requirements.txt`, plus `dev-requirements.txt` for pre-commit / ipykernel). Scheduled runs: GitHub Actions (below).

### GitHub Actions (`.github/workflows/etl.yml`)

- Runs only in **`SafePassages/ExpL-Attendance-Tracker`** (job-level `if: github.repository == ...`). Brandon develops in his fork `Brandonminer333/ExpL-Attendance-Tracker`, where the job is skipped.
- Triggers: `schedule` (`0 15 * * *`, UTC = 7am PST / 8am PDT; Brandon wants 7am daily) and `workflow_dispatch`. `concurrency: etl` prevents overlapping runs.
- **The repo uses git's SHA-256 object format** (64-character commit IDs). `actions/checkout` assumes SHA-1 and fails with "couldn't find remote ref <id>", so the workflow checks out by hand (`git init --object-format=sha256`, fetch `github.ref`, checkout). Expect the same with any other action that fetches git history.
- Steps: checkout, `.venv` with Python 3.12 + `requirements.txt`, `playwright install --with-deps chromium`, `mkdir -p` every task's `output/` (gitignored, so absent on checkout), `make etl` with `TABLEAU_USERNAME` / `TABLEAU_PASSWORD` from repo secrets (no `.env`; `load_dotenv()` is a no-op), upload the CSVs as an artifact (90 days), then `gh release upload data ... --clobber` (creates the `data` release if missing).
- Unverified: whether `dashboards.ousd.org` allows logins from GitHub's cloud IPs. The first manual run will tell.

### Hard checks (validate task)

- Per `(session_id, date)`, `attendance_count` and `enrollment` summed in `attendance_by_grade` and in `attendance_by_race` must **exactly equal** the cleaned program view's totals. A mismatch (e.g. Tableau dropping or suppressing a grade/race group) is a hard failure. Holds for all session-days as of 2026-12-10.
- Every `session_id` in an attendance table exists in `sessions`.
- `session_id` is unique in `sessions`; `(session_id, date, label)` is unique in each attendance table.

## 5. Status

**Done:**
- 2026-12-08 / 09: audited the old scraper; built `download-tableau`, the cleaning, school-day and Zoho-layout tasks, `compile-output-files`, and the Makefile; reorganized the repo (rewrite at root, `legacy/` frozen); added pre-commit.
- 2026-12-10 / 11: moved to a session-level model. Renamed `transform-data` -> `clean-downloads`, `generate-school-days` -> `generate-session-uid`, `zoho-layout` -> `aggregate-schools`. Added `sessions.csv` and `session_types.csv`; dropped `school_days.csv`, `attendance_by_program.csv`, `school_date_id`, and the CCPA code rule; added `enrollment`; dates are ISO; downloads run headless.
- 2026-12-11: added the GitHub Actions workflow; outputs moved from git to the `data` release.

**Next:**
- Build the **validate** task (checks above) and add it to `make etl`.
- Run the workflow by hand once in the SafePassages repo (after adding the secrets) to confirm Tableau login works from GitHub's servers.

## 6. Open questions

Ask Brandon before depending on any of these.

- **Tableau refresh time:** believed overnight; unverified. Matters for what `pulled_at`'s date means.
- **`Sess Num` across years:** Are codes year-specific (they look like `2627` = 2026-27, but Laurel uses `2528`-`2531`)? If a school reuses a session number in a later year, its `session_id` repeats and Zoho's upsert would overwrite that session's row (program, type, year) for past attendance too. The fix would be adding the year to `session_id`.
- **Session overlap:** how many students are in more than one session? Until known, per-school totals across sessions are student-sessions, not students.
- **Absent Total:** Dropped from Zoho output; confirm it stays out.
- **Enrollment:** `enrollment` uses `Session Enrollment` (Brandon's choice). `Max Session Enrollment` is still not understood and stays dropped. A separate Tableau enrollment project exists with unknown accuracy. Deferred.
- **Tableau vs Aeries:** Still need to understand the differences. Deferred while Aeries is on hold.
