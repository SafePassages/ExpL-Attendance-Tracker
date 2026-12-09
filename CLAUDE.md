# ExpL Attendance Tracker: Refactor Brief

This repo root is where the ground-up rewrite of the ETL pipeline is built. The old pipeline's code is in `legacy/` (formerly `src/`). Read this file fully before touching anything. Where this file says "open question", **ask Brandon; do not guess.**

## 0. How we work

- **One task (or smaller) at a time.** Brandon wants to move slowly. Never build the whole pipeline in one go. Finish a task, let him review, then move on.
- **Build together, from scratch.** Read the old code in `legacy/` for what it reveals about the websites and how to scrape them. Do not copy its structure. Rebuild each block with Brandon.
- **Simple over clever.** The old code was AI-generated and over-engineered (speculative retries, fallbacks, config layers). Add machinery only to handle failures that have actually been observed. Delete anything speculative.
- **Do not touch `legacy/`.** It holds the old pipeline (Tableau and Aeries code) and is frozen. Read it for reference only; never edit it, import it, or depend on it.
- **No PII in any output.** Attendance is aggregate counts only.
- **No new dependencies without asking.**
- **Never read, print, or log `.env`.** It holds Tableau credentials.
- Brandon prefers **complete scripts over snippets** when you propose code.

## 1. Goal

Reach a point where one command runs: download from Tableau, transform, and write the CSV tables Brandon uploads to Zoho by hand as upserts.

**Milestone for this week:** `make etl` runs start to finish (download, transform, validate) and produces the four CSVs below.

**Out of scope for now:** the before-care Tableau workbook (`AfterSchool_Attendance_BeforeCare`), Aeries integration, enrollment (`program_enrollment`, `attendance_by_ethnicity`), automation (Azure / GitHub Actions), and the Zoho upload itself (manual).

## 2. Data source

**Tableau is the source of truth.** Aeries is on hold. Tableau lags real life by roughly 2-3 weeks because site supervisors submit data late; this is a data-entry lag, not a Tableau problem, and is accepted.

Tableau refreshes about every 24 hours. The saved default view in Tableau selects the school year. **The pipeline contains no school-year logic**; to run another year, Brandon changes the saved view by hand.

### Downloads: 6 files

Two Tableau projects, three views each:

| Project | Code | Views |
|---|---|---|
| Elementary / Middle | `elem_midd` | program, grade, race |
| High School | `high` | program, grade, race |

- Each download is a crosstab **CSV** of sheet `WS - Daily Atten`, saved directly as `download-tableau/output/{code}_{view}.csv`, e.g. `elem_midd_program.csv`, `high_race.csv`. (xlsx was considered; CSV chosen. `openpyxl` is acceptable if xlsx is ever needed.)
- The CSVs are **UTF-16 LE, tab-separated, CRLF**. Read with `pd.read_csv(path, sep="\t", encoding="utf-16")`.
- Overwrite same-named files on each run.
- All 6 downloads happen in **one Playwright session**; do not close and reopen the browser between downloads.
- Browser: Playwright's bundled Chromium (already installed), `headless=False`.
- The high school Tableau page is slower and clunkier than the other. It gets a 120 s timeout (`HIGH_TIMEOUT`) vs Playwright's 30 s default.
- Login uses `TABLEAU_USERNAME` / `TABLEAU_PASSWORD` from `.env`, loaded with `python-dotenv` (`load_dotenv()`).
- Record the download time; it becomes `pulled_at` (not yet implemented; see open questions).

### Tableau site facts (verified 2026-12-08)

- Base URL `https://dashboards.ousd.org`. Plain username/password login at `/#/signin` (`input[name="username"]`, `input[name="password"]`, button "Sign In"); done when the URL leaves `#/signin`. No SSO.
- Workbooks: `AfterSchool_Attendance_2425_ElementaryMiddle` and `AfterSchool_Attendance_2425_HighSchools`. The "2425" is a historical name only; all years' data is inside the dashboard. Ignore it.
- View URL: `/views/{workbook}/DailyAttendance?:embed=y`. This opens Brandon's **saved default view** (school year + school filters); no custom-view GUID needed.
- The breakdown is the **View by Group** parameter: `All Students` (saved default) = program view, `Grade` = grade view, `Ethnicity` = race view (Tableau has no separate race option). Set it by appending `&View%20by%20Group=Grade` (or `Ethnicity`) to the URL; the saved filters are preserved. No need to click the dropdown. (The address bar does not change when filters are changed by hand; that's normal.)
- Page is ready when the toolbar download button `[data-tb-test-id="viz-viewer-toolbar-button-download"]` appears.
- **High school hangs** intermittently on load / filter change. Fix observed by Brandon: click **Pause** (auto updates), icon `[data-tb-test-id="tb-icons-DatasourceCanPauseIcon"]`, after the first high school page loads. The pause persists across the later URL loads in the session.
- Crosstab dialog: toolbar Download -> menuitem "Crosstab" -> dialog with sheet tiles `[role="option"][title="..."]` (sheets: `Demogs Fresh Date`, `WS - Daily Atten`). **Select CSV before the sheet** (changing format resets the sheet). **Sheet tiles toggle on click and may open already selected**, so click only if `aria-selected != "true"`, then confirm it is selected. Then click the dialog's "Download" button inside `page.expect_download()`.

### Crosstab columns (identical across both projects)

Header-style columns (`YR`, school, date, program) are filled only in the first row of each group, with NAs below. **`DataFrame.ffill()` fixes this.**

| Column | Meaning | Keep? |
|---|---|---|
| `YR1` | Selected school year | Drop (may be used to sanity-check there's one year) |
| `Network, School, or Pathway` | `"{school name} - {school code}"` | Keep, parse out the code |
| `Month, Day, Year of Calendar Date` | The date | Keep |
| `Group` | The breakdown: race or grade (depends on the view) | Keep |
| `Supp Prog` | Support program, often the funding grant | Keep (program view) |
| `Sess Num` | Splits before/after-school care and program | Open question |
| `Present Total` | **Attendance count (the important one)** | Keep |
| `Absent Total` | Absent students | Not output for now |
| `Session Enrollment` | Enrolled students (= Present + Absent, apparently) | Ignore (enrollment out of scope) |
| `Program Days By Month` | | Drop |
| `Max Session Enrollment` | | Drop |
| `ADA pct` | | Drop |
| `Present / Program Days` | | Drop |

- The view is already at school level. Network and pathway rows do not appear.
- School names are **not normalized**. Always identify a school by the **school code**, parsed from the `Network, School, or Pathway` string.
- **`school.csv`** (Brandon has it) maps Tableau names, school code, shorthand name, and full name. It is the lookup for school names, including `school_name` in `school_days`. Ask Brandon where it lives and which name column feeds `school_name`.

## 3. Output tables

Each is written as a CSV with exactly the column names Zoho expects. **All Zoho field names are lowercase.**

1. **`school_days`**: `school_date_id`, `school_code`, `school_name`, `date`
2. **`attendance_by_program`**: `school_date_id`, `program`, `attendance_count`, `source`, `pulled_at`
3. **`attendance_by_grade`**: `school_date_id`, `grade`, `attendance_count`, `source`, `pulled_at`
4. **`attendance_by_race`**: `school_date_id`, `race`, `attendance_count`, `source`, `pulled_at`

- `attendance_count` = `Present Total`.
- `source` is always the literal `tableau` (until Aeries returns).
- `pulled_at` is the datetime of the data download.
- **No enrollment column** for now.

### `school_days` (the glue table)

- Generated combinatorially: every school code x every date from min date to max date found in the Tableau downloads.
- If data exists for a holiday, site coordinators are responsible for marking it as a holiday in Tableau. We do not maintain a calendar.

### `school_date_id`

- Deterministic, derived from school code and date: **`{school_code}-{yyyy}-{mm}-{dd}`**.
- It is **not** a pandas index. Every table must be able to derive the same ID independently.

### Schools spanning grade bands

Treat each grade band as a **separate school**: e.g. CCPA 6-8 and CCPA 9-12, MLA TK-5 and MLA 6-8.

- CCPA is already split across the `elem_midd` and `high` Tableau projects.
- MLA is captured together in a single project and **must be split by us.**
- Working theory (unconfirmed): `Sess Num` splits programs by grade band. That would make the split possible in the program view.
- The race view is the hard case, since it may carry no grade or session information. Do not invent a split; resolve this through the program analysis task below.

## 4. Pipeline design

HRDAG-style (Patrick Ball) task folders, one per step, orchestrated by a **Makefile**. The "DAG" is simply a Makefile with one target per task, plus an `etl` target that runs them in order.

```
ExpL-Attendance-Tracker/
  Makefile
  CLAUDE.md
  download-tableau/   input/ (if any)  output/  src/
  <next-task>/        input/  output/  src/
  ...
```

- Each task folder has `input/` (only if the task has inputs), `output/`, and `src/`.
- A task's `input/` contains **symlinks** to the `output/` files of the earlier tasks it needs. Brandon is on macOS, so symlinks are fine.
- Inputs are never edited in place. A task only writes to its own `output/`.
- The pipeline is **local only** (Brandon's Mac) for now. Python 3, Playwright, pandas, and `uv`:
  - `uv venv .venv`
  - `uv pip install ...`

### Task order (draft, finalize together)

0. **program-analysis** (exploratory, before transform logic is locked): build a logic table of which schools have more than one program or `Sess Num`, what each appears to track (before-school, after-school, grade band, grant), and whether a student can appear in more than one. Its findings decide how MLA is split and whether the hard check can be exact. Brandon also wants more analysis of `Sess Num` generally (are codes school- or year-specific?).

1. **download-tableau**: one Playwright session, 6 CSV downloads saved into `output/`. **Working** (see section 5).
2. **transform**: load the 6 CSV files, `ffill`, drop unwanted columns, parse the school code, rename columns, split grade-band schools, add `source` and `pulled_at`.
3. **school-days**: derive `school_days` and `school_date_id` from min date, max date, and school codes.
4. **tables / export**: attach `school_date_id` and write the four Zoho-ready CSVs. (Transform and export may be merged; we'll decide when we get there.)
5. **validate** (final task before the DAG is "done"): hard checks. Failure stops the pipeline.

### Hard checks (final task)

- For each `school_date_id`, attendance summed across program, grade, and race should agree. A mismatch is a **hard failure**, not a warning.
- Every `school_date_id` in an attendance table exists in `school_days`.
- IDs are unique where they should be.
- Program totals may legitimately exceed grade/race totals where a student attends more than one program (e.g. before-school and after-school). The exact rule (per-school, per-program-type, or a different comparison) comes from the program-analysis logic table. Do not hard-code the check until then.

## 5. Status

**Done (2026-12-08):** audited `legacy/tableau.py` / `tableau_main.py`, dropped the over-engineering (saved session state, dataclasses/argparse, synthetic-click dropdown fallback, dialog fallbacks, swallowed per-download errors, timestamped folders), and built `download-tableau/src/main.py` block by block: login, open view (URL param), download crosstab. All 6 CSVs download successfully.

**Next session:**
- Remove Brandon's dev pause (`input("Dev pause...")` in `download_crosstab`) once he's happy.
- Decide `pulled_at` (open question) and record it in `download-tableau`.
- Wire `download-tableau` into the root `Makefile` (current `Makefile` is a WIP stub with typos: `ETl:`, `Tranform`).
- Then program-analysis / transform.
- Leftover old-pipeline items at the root (`scripts/`, `tests/`, `config/`, `data/`, `docs/`, `reports/`, `state/`, `logs/`, `notebooks/`, `explore/`, `requirements.txt`, `README.md`, `zeros-and-ones*`, scratch `button.html`) are untouched; some reference the old `src/` path and are broken. Ask Brandon before removing.

## 6. Open questions

Ask Brandon before depending on any of these.

- **`Sess Num`:** Are codes specific to a school or a school year? Does it need to be part of a key?
- **Meaning of `Group`/`Supp Prog` in the program view:** What exactly becomes `program` in `attendance_by_program` (Supp Prog, Sess Num, or both)?
- **Splitting MLA (and any other combined school):** Theory is that `Sess Num` separates grade bands; confirm in program-analysis. The race view may not be splittable. Do they have distinct school codes?
- **Hard check rule:** Depends on the program-analysis findings (see section 4).
- **`pulled_at`:** Timestamp of the download, or of the pipeline run? Which timezone? How is it passed from `download-tableau` to later tasks (e.g. a file in `output/`, or the CSVs' mtime)?
- **Absent Total:** Dropped from output for now; confirm it stays out.
- **Enrollment:** `Session Enrollment` vs `Max Session Enrollment` is not understood. A separate Tableau enrollment project exists with unknown accuracy. Deferred.
- **Tableau vs Aeries:** Still need to understand the differences. Deferred while Aeries is on hold.
