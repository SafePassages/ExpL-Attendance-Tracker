"""Run Aeries Query statements and read the results as rows.

How the Query page works:

- The Run button posts the form back. Aeries keeps the query in the session and
  reloads Query.aspx.
- When the query was accepted, the reloaded page schedules a popup
  (NewWin('QueryDisplayBasic.aspx', ...)) and the tip reads "Results Have
  Opened in a New Window". When it was rejected, the tip starts with "Error - "
  and no popup is scheduled.
- The results are JSON at api/query/getqueryresults: {"Count", "Data": [...]},
  every row in one response.

That endpoint keeps serving the previous query's rows after a rejected query,
so results are only read once the page confirms it accepted this query.

Field codes Aeries does not recognise are not errors; they come back as a
column of literal text. Callers pass the column names they expect so a wrong
shape is caught here.
"""

from __future__ import annotations

from aeries import LOGIN_PATH, SessionExpired

QUERY_BOX = "#ctl00_MainContent_txtInput"
RUN_BUTTON = "#ctl00_MainContent_btnRun"
INCLUDE_INACTIVE = "#ctl00_MainContent_chkIncludeInactives"
TIP_LABEL = "#ctl00_MainContent_lblTip"
RESULTS_PATH = "api/query/getqueryresults"
QUERY_TIMEOUT_MS = 180_000

# First column of every TOTAL result.
TOTAL_COLUMN = "Total_Rcds"

READ_PAGE_STATE = """(selectors) => {
  // The accepted page opens a results window two seconds after loading.
  window.open = () => null;
  const text = (selector) => {
    const node = document.querySelector(selector);
    return node ? (node.value !== undefined ? node.value : node.textContent) : null;
  };
  const inactive = document.querySelector(selectors.inactive);
  return {
    query: text(selectors.box),
    tip: (text(selectors.tip) || "").replace(/\\s+/g, " ").trim(),
    accepted: /NewWin\\('QueryDisplayBasic/.test(document.documentElement.innerHTML),
    inactive: inactive ? inactive.checked : null,
  };
}"""

READ_RESULTS = """async (path) => {
  const response = await fetch(path, { credentials: "same-origin" });
  if (!response.ok) return { status: response.status };
  const body = await response.json();
  const data = body.Data || [];
  const columns = data.length ? Object.keys(data[0]) : [];
  return {
    status: response.status,
    count: body.Count,
    columns,
    rows: data.map((row) => columns.map((name) => (row[name] == null ? "" : String(row[name])))),
  };
}"""


class QueryError(RuntimeError):
    """Aeries rejected a query or returned something unexpected."""


def run_query(page, query: str, columns: list[str]) -> list[list[str]]:
    """Run one query on the open Query page and return its rows.

    Each row is a list of strings in the order of `columns`. Students who have
    since left the school are included, so past days keep their records.
    """
    page.locator(QUERY_BOX).fill(query)
    page.locator(INCLUDE_INACTIVE).check()
    with page.expect_navigation(wait_until="domcontentloaded", timeout=QUERY_TIMEOUT_MS):
        page.locator(RUN_BUTTON).click()
    if LOGIN_PATH in page.url:
        raise SessionExpired("Aeries asked for a login while running a query.")

    state = page.evaluate(
        READ_PAGE_STATE,
        {"box": QUERY_BOX, "tip": TIP_LABEL, "inactive": INCLUDE_INACTIVE},
    )
    if state["tip"].casefold().startswith("error"):
        raise QueryError(f"{state['tip']}: {query}")
    if not state["accepted"]:
        raise QueryError(f"Aeries did not open results ({state['tip'] or 'no message'}): {query}")
    if (state["query"] or "").strip() != query:
        raise QueryError(f"The Query page is showing a different query than the one sent: {query}")
    if state["inactive"] is not True:
        raise QueryError(f"Include Inactive Students did not stay ticked: {query}")

    result = page.evaluate(READ_RESULTS, RESULTS_PATH)
    if result.get("status") != 200:
        raise QueryError(f"Results request returned HTTP {result.get('status')}: {query}")
    rows = result["rows"]
    if result["count"] != len(rows):
        raise QueryError(f"Aeries reported {result['count']} rows but sent {len(rows)}: {query}")
    if rows and result["columns"] != columns:
        raise QueryError(f"Expected columns {columns}, got {result['columns']}: {query}")
    return rows


def close_popups(page) -> None:
    """Close any results window the Query page manages to open."""
    page.on("popup", lambda popup: popup.close())
