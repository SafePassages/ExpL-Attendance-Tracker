"""Sign in to OUSD Tableau Server and download afterschool attendance crosstabs.

Tableau uses username/password (no SSO). Downloads rely on saved custom views
("Safe Passages View") that already have View by School, date=(All), and the
Safe Passages school filter set. Opening the base Daily Attendance URL should
redirect to that default custom view when one is configured on the account.
"""

from __future__ import annotations

import os
import re
import time
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import quote, urlencode

from aeries import ENV_PATH, PROJECT_DIR, launch_browser, load_env

BASE_URL = "https://dashboards.ousd.org"
STATE_PATH = PROJECT_DIR / ".session" / "tableau_state.json"
SESSION_MAX_AGE_S = 8 * 60 * 60

CROSSTAB_SHEET = "WS - Daily Atten"
VIEWPORT = {"width": 1400, "height": 1100}

# Daily Attendance "View by Group" parameter. "All Students" is the session-day
# total; Grade / Ethnicity expand the crosstab Group column. Tableau has no
# separate Race option — Ethnicity is the combined race/ethnicity categories.
VIEW_BY_GROUP_FIELD = "View by Group"
GROUP_ALL_STUDENTS = "All Students"
GROUP_GRADE = "Grade"
GROUP_ETHNICITY = "Ethnicity"
GROUP_BREAKDOWNS = (
    (GROUP_ALL_STUDENTS, ""),
    (GROUP_GRADE, "__grade"),
    (GROUP_ETHNICITY, "__ethnicity"),
)


@dataclass(frozen=True)
class Dashboard:
    """One Daily Attendance dashboard to download from."""

    key: str
    workbook: str
    view: str = "DailyAttendance"
    # Saved custom view path. Required for make Tableau / --custom-view (default).
    custom_path: str | None = None

    def path(self) -> str:
        return self.custom_path or f"/views/{self.workbook}/{self.view}"


# High Schools is left without a custom_path until that workbook loads reliably
# and a Safe Passages View is confirmed.
DASHBOARDS = (
    Dashboard(
        "elementary_middle",
        "AfterSchool_Attendance_2425_ElementaryMiddle",
        custom_path=(
            "/views/AfterSchool_Attendance_2425_ElementaryMiddle/DailyAttendance/"
            "4b527f56-c62a-4ffa-b549-40a4949c5712/SafePassagesView"
        ),
    ),
    Dashboard(
        "high_schools",
        "AfterSchool_Attendance_2425_HighSchools",
        custom_path=None,
    ),
    Dashboard(
        "before_care",
        "AfterSchool_Attendance_BeforeCare",
        custom_path=(
            "/views/AfterSchool_Attendance_BeforeCare/DailyAttendance/"
            "4042dc19-6984-4fc0-a4fc-f786fa3c9572/SafePassagesView"
        ),
    ),
)


def credentials() -> tuple[str, str]:
    load_env(ENV_PATH)
    user = (os.environ.get("TABLEAU_USERNAME") or "").strip()
    password = (os.environ.get("TABLEAU_PASSWORD") or "").strip()
    if not user or not password:
        raise SystemExit(
            f"Set TABLEAU_USERNAME and TABLEAU_PASSWORD in the environment or in {ENV_PATH}"
        )
    return user, password


def session_is_fresh() -> bool:
    if not STATE_PATH.is_file():
        return False
    return time.time() - STATE_PATH.stat().st_mtime < SESSION_MAX_AGE_S


def view_url(dashboard: Dashboard, *, view_by_group: str | None = None) -> str:
    params = [(":embed", "y"), (":origin", "card_share_link")]
    if view_by_group:
        params.append((VIEW_BY_GROUP_FIELD, view_by_group))
    return f"{BASE_URL}{dashboard.path()}?{urlencode(params, quote_via=quote)}"


def login(page, username: str, password: str) -> None:
    page.goto(f"{BASE_URL}/#/signin")
    page.locator('input[name="username"]').wait_for(state="visible", timeout=30_000)
    page.locator('input[name="username"]').fill(username)
    page.locator('input[name="password"]').fill(password)
    page.get_by_role("button", name="Sign In").click()
    page.wait_for_url(lambda url: "#/signin" not in url, timeout=60_000)


def ensure_logged_in(page, context, username: str, password: str) -> None:
    page.goto(f"{BASE_URL}/#/home")
    page.wait_for_load_state("domcontentloaded")
    try:
        page.locator('input[name="username"]').or_(
            page.get_by_role("button", name="Download")
        ).or_(page.locator(".tabComboBox")).first.wait_for(state="visible", timeout=15_000)
    except Exception:
        pass
    if "#/signin" in page.url or page.locator('input[name="username"]').count():
        if session_is_fresh():
            print("Saved Tableau session was rejected. Signing in again.")
        login(page, username, password)
        STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
        context.storage_state(path=str(STATE_PATH))
        return
    print("Using the saved Tableau session.")


def wait_for_viz(page, timeout_ms: int = 90_000) -> None:
    page.wait_for_function(
        """() => {
          const boxes = document.querySelectorAll('.tabComboBox');
          if (boxes.length < 3) return false;
          return [...document.querySelectorAll('button')].some(
            (button) => (button.getAttribute('aria-label') || button.textContent || '')
              .trim() === 'Download'
          );
        }""",
        timeout=timeout_ms,
    )


def open_dashboard(
    page, dashboard: Dashboard, *, view_by_group: str | None = None
) -> None:
    page.goto(
        view_url(dashboard, view_by_group=view_by_group),
        wait_until="domcontentloaded",
    )
    if "#/signin" in page.url:
        raise RuntimeError("Tableau asked for a login while opening a view.")
    wait_for_viz(page)
    if view_by_group:
        # URL params usually stick; fall back to the parameter control if not.
        ensure_view_by_group(page, view_by_group)


def ensure_view_by_group(page, value: str) -> None:
    """Confirm / set the View by Group parameter to `value`."""
    btn = page.locator('[aria-label*="View by"][aria-label*="Group"]')
    try:
        btn.wait_for(state="visible", timeout=15_000)
    except Exception:
        return
    label = re.sub(r"\s+", " ", btn.get_attribute("aria-label") or "").strip()
    # aria-label looks like "View by Group Grade" — compare the value after Group.
    match = re.search(r"Group\s+(.+)$", label)
    if match and match.group(1).strip() == value:
        return
    dismiss_overlays(page)
    btn.click()
    page.wait_for_timeout(500)
    clicked = page.evaluate(
        """(value) => {
          const items = [...document.querySelectorAll(
            '[role=menuitem], .dijitMenuItem, .tabMenuItemName'
          )];
          const el = items.find((e) => (e.innerText || '').trim() === value);
          if (!el) return false;
          const target = el.closest('[role=menuitem], .dijitMenuItem') || el;
          for (const type of ['mouseover', 'mousedown', 'mouseup', 'click']) {
            target.dispatchEvent(
              new MouseEvent(type, {bubbles: true, cancelable: true, view: window})
            );
          }
          return true;
        }""",
        value,
    )
    if not clicked:
        raise RuntimeError(f"Could not select View by Group = {value!r}")
    page.wait_for_timeout(2_000)


def dismiss_overlays(page) -> None:
    page.keyboard.press("Escape")
    page.wait_for_timeout(300)
    page.keyboard.press("Escape")
    page.wait_for_timeout(300)


def download_crosstab(page, destination: Path, *, sheet: str = CROSSTAB_SHEET) -> Path:
    """Download Crosstab → `sheet` as CSV into `destination`."""
    destination.parent.mkdir(parents=True, exist_ok=True)
    dismiss_overlays(page)
    page.locator('button[data-tb-test-id="viz-viewer-toolbar-button-download"]').click(
        timeout=30_000
    )
    page.get_by_role("menuitem", name="Crosstab").click()

    dialog = page.locator('[role="dialog"]').filter(has_text="Crosstab").first
    if dialog.count() == 0:
        dialog = page.locator('[role="dialog"], .tab-dialog').last
    dialog.wait_for(state="visible", timeout=30_000)

    sheet_option = dialog.get_by_text(sheet, exact=True)
    if sheet_option.count() == 0:
        sheet_option = page.get_by_text(sheet, exact=True)
    sheet_option.first.click()

    csv_option = dialog.get_by_text("CSV", exact=True)
    if csv_option.count():
        csv_option.first.click()

    with page.expect_download(timeout=120_000) as pending:
        download_button = dialog.get_by_role("button", name="Download")
        if download_button.count() == 0:
            download_button = page.get_by_role("button", name="Download").last
        download_button.click()
    download = pending.value
    suggested = download.suggested_filename or destination.name
    if destination.suffix == "":
        destination = destination.with_name(suggested)
    elif destination.suffix.lower() != Path(suggested).suffix.lower():
        destination = destination.with_suffix(Path(suggested).suffix)
    download.save_as(str(destination))
    return destination
