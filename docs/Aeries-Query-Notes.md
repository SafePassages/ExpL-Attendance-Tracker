# Aeries Query notes

How `https://oaklandusd.aeries.net/admin/Query.aspx` behaves, as observed in
November 2026 (Aeries 10.26). The code that relies on this is `src/query.py`
and `src/collect.py`.

## Session scope

Query results are limited to the school and year the session has selected.

- School: `ChangeUserSchool.aspx?sc=<code>&ReturnURL=Query.aspx`
- Year: `ChangeUserYear.aspx?yr=2026-2027&ReturnURL=Default.aspx`
- The page header shows the current choice in `#ctl00_lblSchoolName` and
  `#ctl00_lblYearName`.
- The previous version of this project guarded against a switch that leaves
  another school selected (for example a school the user cannot access).
  `LIST ATS ATS.SC ...` returns the school code in the data, which is how the
  code checks it now.
- The session times out after about 40 minutes of inactivity and redirects to
  `Login.aspx`.

## Running a query

| Element | Selector |
| --- | --- |
| Query box | `#ctl00_MainContent_txtInput` |
| Run | `#ctl00_MainContent_btnRun` |
| Include Inactive Students | `#ctl00_MainContent_chkIncludeInactives` |
| Message | `#ctl00_MainContent_lblTip` |

Run posts the form back and reloads the page.

- Accepted: the message reads "Results Have Opened in a New Window" and the page
  contains `setTimeout("NewWin('QueryDisplayBasic.aspx', ...)", 2000)`.
- Rejected: the message starts with `Error - ` (for example
  `Error - Invalid table code`) and no window is scheduled.
- No matching rows is an accepted query with an empty result.

Results are JSON at `api/query/getqueryresults`:

```json
{"Count": 378, "PageSize": 0, "Offset": 0, "Data": [{"Total_Rcds": "18", "SE": "2627", "DT": "8/10/2026 12:00:00 AM", "GR": "6"}]}
```

- Every row arrives in one response. The 400-row paging is only in the grid.
- **After a rejected query this endpoint still returns the previous query's
  rows.** Read it only after the page confirms the query was accepted.
- `TOTAL` keys are `Total_Rcds` followed by the field codes. `LIST` keys are the
  column titles with spaces replaced (`Program_ID`, `Description_STU_RC1`).
- Dates are `08/10/2026` from `LIST` and `8/10/2026 12:00:00 AM` from `TOTAL`.
  Blank values are `""` or `null`.

## Query language

```
LIST  <tables> <fields> [BY <sort fields>] [IF <conditions>]
TOTAL <tables> <fields> BY <the same fields> [IF <conditions>]
```

- `TOTAL` needs every listed field repeated after `BY`, and adds `Total_Rcds`.
- Comparisons: `=`, `#` (not equal), `>`, `>=`, `<`, `<=`, `:` (contains),
  `;` (does not contain). Dates are written `MM/DD/YYYY` without quotes.
- Parentheses are not accepted in `IF`.
- A field code Aeries does not know is not an error. It comes back as a column
  of literal text (`ATA.SD` for every row).
- `FIELD?` adds the code's description in a `LIST`. In a `TOTAL` it returns
  nothing.
- Include Inactive Students is off by default. Left off, students who have since
  left the school disappear from every query that joins `STU`, including their
  past attendance. At United For Success that removed 196 of 2,156 present
  marks from one session.

## Tables

| Table | Holds | Fields used |
| --- | --- | --- |
| `ATS` | Sessions | `SC` school, `SE` session, `NM` name, `PR` program ID, `SD` start date, `ED` end date |
| `ATC` | Days a session is scheduled to meet | `SE`, `DT` |
| `ATA` | Student assignments to a session | `SCL` school, `SE`, `DS` date started, `DE` date ended (often blank) |
| `ATD` | One row per student per day present | `SCL` school, `SE`, `DT` |
| `ATT` | School-day attendance; only days with a mark are stored | `DT`, `AL` all-day code |
| `STU` | Students | `GR` grade (`0` = K, `-1` = TK), `ETH` Hispanic `Y`/`N`, `RC1` first race code, `TG` status (blank = active), `LD` leave date |
| `ATP` | District list of programs | not queried |

Not available in Query: `COD` (code descriptions) and `ABS` (absence codes)
both return `Error - Invalid table code`. `ATT.AL?` returns blank descriptions.

**`ATA` and `ATD` rows follow the student, not the school.** A query at one
school returns its students' records from every school they attended this year.
Session codes repeat across schools (most use `2627` for the afterschool master
list), so a transfer student's old records look like they belong to the new
school's session. At Chabot, 468 of the 21,189 present marks under session
`2627` belonged to five other schools. `SCL` is the school the record belongs
to; every query includes it and only rows for the selected school are kept.

After that filter a few rows can remain for session codes that are not in the
school's `ATS` list. They are left out and reported when the script runs.

All-day codes seen in `ATT.AL`: blank, `1`, `A`, `F`, `H`, `I`, `L`, `M`, `O`,
`P`, `S`, `T`, `U`, `V`, `X`, `Y`, `Z`. Middle and high schools mostly have
blank all-day codes because attendance is taken by period. The absence code
page (`AbsenceCodes.aspx`) is not available to this account, so what each code
means is not known from Aeries.

## The queries

```
LIST ATS ATS.SC ATS.SE ATS.NM ATS.PR ATS.SD ATS.ED
LIST ATC ATC.SE ATC.DT
TOTAL STU ATD ATD.SCL ATD.SE ATD.DT STU.GR BY ATD.SCL ATD.SE ATD.DT STU.GR
TOTAL STU ATD ATD.SCL ATD.SE ATD.DT STU.ETH STU.RC1 BY ATD.SCL ATD.SE ATD.DT STU.ETH STU.RC1
TOTAL STU ATA ATA.SCL ATA.SE ATA.DS ATA.DE STU.TG STU.LD BY ATA.SCL ATA.SE ATA.DS ATA.DE STU.TG STU.LD
TOTAL STU ATA ATT ATA.SCL ATA.SE ATA.DS ATA.DE STU.TG STU.LD ATT.DT ATT.AL BY ATA.SCL ATA.SE ATA.DS ATA.DE STU.TG STU.LD ATT.DT ATT.AL
LIST STU STU.RC1 STU.RC1?
```

Enrollment for a given day cannot be asked for directly, because the date range
differs for every day. The fifth query returns a count for each combination of
start date, end date, status and leave date, and `src/tables.py` adds up the
ones that cover each day. The sixth does the same for enrolled students with a
school attendance mark.
