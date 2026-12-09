# ExpL Attendance Pipeline: Architecture

**Status:** Implemented (five-node pipeline in `scripts/node*.py` + `src/node*.py`)
**Implemented decisions:** window = 8 weeks (`PIPELINE_WINDOW_WEEKS`); unmapped
race codes -> `Unknown` + log entry; snapshot updated when node5 finishes;
gap check excludes `config/holidays.csv` dates; zero-count breakdown rows
omitted
**Scope:** How attendance data from Tableau and Aeries is pulled, normalized, reconciled, and prepared for upload to the Zoho Creator app.
**Runs on:** Local laptop, on demand (not a continuously running system).

---

## 1. Summary of decisions

| Decision | Choice |
|---|---|
| Orchestration | A **Makefile**: one command per node plus a runner that executes them in order |
| Conditional logic | Lives inside each node's script, not in the orchestrator |
| Nodes | **Five**: historical, current-year Tableau, gap check + raw Aeries pull, Aeries-to-Tableau normalization, reconcile + emit upserts |
| Source of truth (finalized data) | **Tableau** (OUSD's "correct" numbers) |
| Source for the most recent window | **Aeries** (fresher, but provisional) |
| Tableau lag | **Accepted.** Aeries covers the lag window |
| Audit trail | `source` + `pulled_at` columns on every fact row, plus a local log file |
| Outputs | Two sets: **historical** and **upserts** (new and changed data) |
| Upload semantics | Closed years append once and freeze; current-year window upserts |
| Keys | `school_date_ID` = `{school_code}-{yyyy}-{mm}-{dd}`, generated in the pipeline |
| Calendar table | `school_days` (renamed from `session_days`) |
| Enrollment | Own table, `program_enrollment`; assumed to be a daily snapshot; Aeries over-count accepted for now |
| Race mapping | Existing `config/race_codes.csv`, applied in the normalization node |
| Long-term direction | Move as much logic as possible into Zoho Creator; local audit and logging is fine for now |

---

## 2. Why a Makefile (and not Ray, Airflow, Dagster, etc.)

The original instinct toward a DAG came from wanting conditional paths. Putting the conditions inside each node's script removes that need. What remains is a short, linear dependency chain:

```
node1 -> node2 -> node3 -> node4 -> node5
```

A Makefile covers this well:

- **Stops on first failure.** A node that exits non-zero halts the run, so later nodes never act on bad inputs.
- **Zero infrastructure.** No scheduler, server, or new dependency to maintain or hand off.
- **Readable by the next person.** Five commands plus a runner is easy to document and hand over.
- **Each node stays independently runnable**, which is useful for debugging and for rerunning just one step.

Ray is a distributed compute framework and does not provide run history, retries, or artifact-aware skipping. Airflow is far more than a laptop-run batch job needs.

**Triggers to revisit this choice** (any one of these):

- Nodes need to run on a schedule on a shared machine or server.
- More than one person needs run history and alerting.
- The graph gains real branching, fan-out per school, or many more nodes.
- Backfills across many partitions become routine.

If that happens, **Dagster** (partitioned assets by school year) is the most natural next step.

---

## 3. Data sources and trust model

| | Aeries | Tableau |
|---|---|---|
| Nature | Raw student records; daily counts must be derived (clunky) | Downstream of Aeries; OUSD's official results |
| Freshness | Freshest | Lags Aeries; refreshed "daily" with a delay |
| Role here | **Provisional** data for the recent window | **Final** data for everything outside the window |

**Core rule:**

> Inside the rolling window (the last **N** weeks), Aeries wins. Outside it, Tableau wins.

`N` should be set from observation: measure how long Tableau takes to converge with Aeries, then add a buffer. Start with a conservative guess and tune it from the reconciliation report (section 7).

Before comparing the sources, confirm they share the same **grain and definitions** (school, date, grade, race, program, what counts as attendance). Some differences between them may be definitional rather than lag, and those should be identified, not silently "fixed."

---

## 4. Pipeline architecture

```
 +-------------------------+
 | node1: historical       |  Tableau, closed school years
 +------------+------------+
              |
 +------------v------------+
 | node2: tableau_current  |  Tableau, school year to date
 +------------+------------+
              |
 +------------v------------+
 | node3: gap_check        |  flag gaps, pull raw Aeries
 +------------+------------+
              |
 +------------v------------+
 | node4: normalize        |  reshape Aeries into Tableau's format
 +------------+------------+
              |
 +------------v------------+
 | node5: reconcile        |  checks, precedence, emit upserts
 +------------+------------+
              |
              v
   outputs/historical/   outputs/upserts/   reports/   logs/
```

### Makefile shape

Targets are phony because each script owns its own idempotency (it decides internally whether there is work to do). Dependencies are declared explicitly so ordering holds even under `make -j`.

```make
.PHONY: node1 node2 node3 node4 node5 all

node1:
	python scripts/node1_historical.py

node2: node1
	python scripts/node2_tableau_current.py

node3: node2
	python scripts/node3_gap_check.py

node4: node3
	python scripts/node4_normalize.py

node5: node4
	python scripts/node5_reconcile.py

all: node5
```

Running `make all` executes the whole chain; `make node4` runs nodes 1 through 4.

### Node 1: Historical check

**Purpose:** Ensure closed school years exist locally as final Tableau data.

- Treat each **closed school year as an immutable partition**. Once pulled and verified, it is never touched again.
- Determine "closed" from the **session-days calendar** (the existing session-days data lists program days per school), not from an assumed end-of-May date. A year is closed when today is past its last session day plus the lag window.
- If the historical data already covers the required years, **do nothing**.

### Node 2: Current school year (Tableau)

**Purpose:** Pull school-year-to-date data from Tableau.

- Writes **separate files** from historical data; it never appends to them.
- **Idempotent:** rerunning overwrites the current-year files rather than adding to them.
- Stamps `source = tableau` and `pulled_at` on every row.

### Node 3: Gap check and raw Aeries pull

**Purpose:** Find problems in the Tableau data and pull Aeries for the dates that need it.

**Gap check**

- Using the calendar and enrollment, flag expected program days that have **no rows** or a **total of zero** attendance. If zero enrollment reliably means "program did not run" (to be confirmed), then expected-to-run means enrollment greater than zero.
- Flag **anomalies**: attendance above zero with enrollment of zero, or attendance above enrollment. Either suggests a stale or missing enrollment figure.
- Optionally flag days where Tableau is far below Aeries.
- Because of the lag, the newest days will often be missing in Tableau. That is expected and should not raise an alarm. Alarm only on gaps **before** the lag window.
- The flagged school-dates become the **follow-up list for site coordinators** (section 6).

**Raw Aeries pull**

- Pull Aeries counts for the flagged dates plus the last **N** weeks.
- Save the pull **as-is**, before any reshaping, so problems can be traced to the source.

### Node 4: Normalize Aeries to Tableau's format (the glue)

**Purpose:** Make Aeries data directly comparable to Tableau data.

- Map Aeries race codes to Tableau's race labels using the existing `config/race_codes.csv`.
- Map school identifiers so both sources share `school_code`.
- Generate `school_date_ID` and shape rows into the same tables and columns as the Tableau data, with `source = aeries`.

### Node 5: Reconcile and emit

**Purpose:** Validate, apply precedence, and write the files that go to Creator.

- Run the **sum checks** (section 5): for each school-date, grade totals must equal race totals. Mismatches are written to the reconciliation report.
- Apply the precedence rule from section 3 (Aeries inside the window, Tableau outside).
- Compare the result against the snapshot of what was last uploaded and write **only new and changed rows** to `outputs/upserts/`.
- Log every replacement decision.

---

## 5. Data model

### Tables

```
school_days            school_date_ID, school_code, school_name, date
attendance_by_grade    school_date_ID, grade,   attendance_count, source, pulled_at
attendance_by_race     school_date_ID, race,    attendance_count, source, pulled_at
attendance_by_program  school_date_ID, program, attendance_count, source, pulled_at
program_enrollment     school_date_ID, program, enrollment,       source, pulled_at
```

- **`school_date_ID`** is generated by the pipeline as `{school_code}-{yyyy}-{mm}-{dd}` (for example, `123-2026-12-02`). This format sorts chronologically as plain text and cannot be misread as month-first. Every fact table references it, and joins are done in Zoho Analytics SQL.
- **`school_code`** (the Aeries school code) is the link between Tableau and Aeries. `school_name` stays for readability.
- Fact tables are **long format**: one row per school-date and category. Do not synthesize zero rows for categories with no attendees; gap detection works on the day total.

### Upsert keys

| Table | Key |
|---|---|
| `school_days` | `school_date_ID` (insert-only in practice) |
| `attendance_by_grade` | `school_date_ID` + `grade` |
| `attendance_by_race` | `school_date_ID` + `race` |
| `attendance_by_program` | `school_date_ID` + `program` |
| `program_enrollment` | `school_date_ID` + `program` |

`source` is **not** part of the key. Creator holds one resolved row per key, with `source` and `pulled_at` as audit columns. The history of replacements lives in the local log.

### Sum checks

For a given school-date and source, each student has one grade and one race, so **grade totals must equal race totals**. A mismatch is a free data-quality check and is reported by Node 5.

Program totals may legitimately differ if a student can be in more than one program, so that comparison is informational only.

### Enrollment

- Enrollment is stored in its **own table** because its source, refresh cadence, and reliability differ from attendance.
- It is assumed to be a **daily snapshot** (unverified; see open items), and it is believed to be zero on days a program does not run.
- **The Aeries over-count is accepted for now.** Aeries over-counts because removals are entered late, and Tableau's enrollment is monthly and likely has the same issue since Aeries is its source, so neither corrects the other.
- Any proportional ADA metric (attendance divided by enrollment) will be deflated by the over-count. Keep that in mind when interpreting it.
- Tableau's monthly enrollment may later serve as a **sanity check** on Aeries, not as a second source to merge. This is deferred.

### Race mapping

Tableau supplies race labels directly. Aeries race codes are mapped to those labels in Node 4 using the existing `config/race_codes.csv`. How to handle a missing file or an unmapped code is deliberately left open for now (see open items).

---

## 6. The late-edit scenario

**Situation:** A site coordinator misses a day, then goes back and updates Aeries later. Tableau has not caught up and is now outdated relative to Aeries.

There are two cases:

| Case | What Tableau shows | Handling |
|---|---|---|
| **A: Missed day** | Day is missing or zero | Node 3 flags it; Aeries fills it if the coordinator has since entered it |
| **B: Late correction** | Day exists but is stale | The Aeries re-pull inside the window shows a different value; Node 5 upserts the Aeries row |

**How the pipeline knows what can be updated:** **window membership.**

- **Inside the last N weeks:** Aeries is treated as authoritative. Differences are expected, applied as upserts, and logged.
- **Outside the window:** Tableau is final. Any Aeries-vs-Tableau difference is **logged but not applied automatically**, since it signals either a definitional difference or a very late edit that deserves a human look.

**Accepting the lag is deliberate.** Using Aeries for the recent window means the dashboards stay current, and the gap report lets you email site coordinators to finish their Aeries entry. Over time that nudges data entry earlier, which shrinks the disconnect before it happens.

**Known limitation:** an Aeries edit to a date older than the window is not caught by the regular run. Options if this matters: widen `N`, or run an occasional full-year Aeries-vs-Tableau reconciliation (weekly or monthly), accepting that Aeries pulls are slow.

---

## 7. Reconciliation and tuning

- Log every Aeries-vs-Tableau difference found on overlap days to the reconciliation report.
- Use the report to estimate the real Tableau lag and set `N` (observed lag + buffer).
- Differences that persist well past the lag are candidates for **definitional mismatches** (for example withdrawn students or enrollment-based rules). Identify them and document them, since they may be worth raising with OUSD or management.

---

## 8. Files made and updated at each step

### Directory layout

```
config/
  race_codes.csv               existing; read by node 4
  schools.csv                  Tableau school name -> school_code (proposed)
data/
  tableau_current/             node 2 output (overwritten each run)
  aeries_raw/                  node 3 output (raw Aeries pulls)
  aeries_normalized/           node 4 output (Tableau-shaped)
outputs/
  historical/<table>.csv       node 1 output (all closed years aggregated; each year appended once)
  upserts/                     node 5 output (new and changed rows only)
reports/
  gap_report.csv               node 3 output
  reconciliation_report.csv    node 5 output
state/
  last_upload/                 snapshot of what was last uploaded
logs/
  pipeline.log                 appended by every node
```

### Per node

| Node | Reads | Creates or overwrites | Appends |
|---|---|---|---|
| **1. historical** | Calendar (existing session-days data); `outputs/historical/` to see what exists | `outputs/historical/<table>.csv` (aggregated across years; rows for each newly closed year appended once) (enrollment source for closed years is an open item) | `logs/pipeline.log` |
| **2. tableau_current** | Tableau | `data/tableau_current/` (all fact tables, overwritten each run) | `logs/pipeline.log` |
| **3. gap_check** | `data/tableau_current/`; calendar; enrollment | `reports/gap_report.csv`; `data/aeries_raw/` (flagged dates + last N weeks) | `logs/pipeline.log` |
| **4. normalize** | `data/aeries_raw/`; `config/race_codes.csv`; `config/schools.csv` | `data/aeries_normalized/` | `logs/pipeline.log` |
| **5. reconcile** | `data/tableau_current/`; `data/aeries_normalized/`; `state/last_upload/` | `outputs/upserts/`; `reports/reconciliation_report.csv`; updated `state/last_upload/` | `logs/pipeline.log` |

### Log file

`logs/pipeline.log` is the audit trail. Every upsert or replacement decision is recorded, for example:

- run timestamp and which node ran
- `school_date_ID` and table affected
- old value and source, new value and source
- reason (`gap-filled`, `aeries-newer-in-window`, `tableau-superseded`, `outside-window-diff-logged`)

The `source` and `pulled_at` columns plus this log should be enough to reconstruct why any value is what it is.

### Keeping uploads small

Node 5 compares against `state/last_upload/` and sends only rows whose values changed. Upload size stays small no matter how large the window grows, which addresses the scaling concern with continuous upserts.

---

## 9. Zoho Creator upload semantics

| Data | Operation |
|---|---|
| Closed years (`outputs/historical/`) | **Append once**, then freeze |
| Current year, inside window (`outputs/upserts/`) | **Upsert** on the keys in section 5 |
| Current year, outside window | Frozen unless a reconciliation says otherwise |

Creator holds one resolved row per key; `source` and `pulled_at` are audit columns, so downstream Zoho Analytics graphs stay simple.

---

## 10. Long-term direction

Local audit logic is fine for now, but the preferred end state is **maximizing logic inside Zoho Creator**. When that happens, the local pipeline shrinks toward "fetch and normalize," while precedence rules, the audit trail, and the coordinator follow-up move into the app.

---

## 11. Open items

- [ ] Choose the initial value of `N` (lag window) and plan to tune it from the reconciliation report.
- [ ] Confirm Aeries and Tableau share the same grain and definitions.
- [ ] **Verify enrollment is a snapshot.** Compare an old weekly enrollment CSV against a fresh Aeries pull for the same past dates. If they differ, enrollment is recalculated retroactively and should be treated as revisable.
- [ ] **Historical enrollment source:** Tableau enrollment is monthly, so daily enrollment for closed years would have to come from Aeries, or be stored at monthly grain. Decide.
- [ ] Decide how to handle a missing `race_codes.csv` or an unmapped race code (options discussed: generate a template and halt, and send unmapped codes to an `Unknown` bucket with a log entry).
- [ ] Confirm the Tableau-to-`school_code` mapping (`config/schools.csv` is proposed).
- [ ] Confirm whether zero enrollment reliably means "program did not run," and whether `school_days` covers every school day or only program days.
- [ ] Check whether Tableau suppresses small counts; if so, grade and race counts will not sum to the day total, and some Aeries-vs-Tableau differences will be suppression artifacts.
- [ ] Decide what happens when a sum check fails (log and flag only, or hold those rows out of the upserts).
- [ ] Decide when `state/last_upload/` is updated: when node 5 finishes, or only after the upload is confirmed.
- [ ] Decide on a periodic full-year reconciliation cadence (or none).
- [ ] Decide how the coordinator follow-up list is delivered (manual email for now).
- [ ] Later: use Tableau's monthly enrollment as a sanity check on Aeries.