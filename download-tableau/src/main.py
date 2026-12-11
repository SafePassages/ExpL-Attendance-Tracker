"""Download the Tableau attendance crosstabs into download-tableau/output/.

Needs TABLEAU_USERNAME and TABLEAU_PASSWORD in the environment.
"""

import os
from pathlib import Path

from dotenv import load_dotenv
from playwright.sync_api import sync_playwright

BASE_URL = "https://dashboards.ousd.org"
ELEM_MIDD = "AfterSchool_Attendance_2425_ElementaryMiddle"
HIGH = "AfterSchool_Attendance_2425_HighSchools"
HIGH_TIMEOUT = 300_000  # 5 min; high school is slow (120 s timed out in Actions)

# output file suffix -> View by Group value (None = saved default, All Students)
GROUPS = {"program": None, "grade": "Grade", "race": "Ethnicity"}

CROSSTAB_SHEET = "WS - Daily Atten"
DOWNLOAD_BUTTON = '[data-tb-test-id="viz-viewer-toolbar-button-download"]'
PAUSE_ICON = '[data-tb-test-id="tb-icons-DatasourceCanPauseIcon"]'

OUTPUT_DIR = Path(__file__).resolve().parent.parent / "output"

load_dotenv()


def login(page):
    page.goto(f"{BASE_URL}/#/signin")
    page.locator('input[name="username"]').fill(os.getenv("TABLEAU_USERNAME"))
    page.locator('input[name="password"]').fill(os.getenv("TABLEAU_PASSWORD"))
    page.get_by_role("button", name="Sign In").click()
    page.wait_for_url(lambda url: "#/signin" not in url)


def open_view(page, workbook, group=None, timeout=30_000):
    """Open the saved default view; `group` sets View by Group (e.g. "Grade")."""
    url = f"{BASE_URL}/views/{workbook}/DailyAttendance?:embed=y"
    if group:
        url += f"&View%20by%20Group={group}"
    page.goto(url, timeout=timeout)
    page.locator(DOWNLOAD_BUTTON).wait_for(timeout=timeout)


def pause_updates(page):
    icon = page.locator(PAUSE_ICON)
    icon.click()
    icon.wait_for(state="detached")  # icon swaps once paused


def download_crosstab(page, destination, timeout=30_000):
    """Download -> Crosstab -> CROSSTAB_SHEET as EXCEL, saved to `destination`."""
    page.locator(DOWNLOAD_BUTTON).click()
    page.get_by_role("menuitem", name="Crosstab").click()

    dialog = page.get_by_role("dialog")
    dialog.get_by_text(
        "Excel", exact=True
    ).click()  # before the sheet: changing format resets it
    # The sheet tile toggles on click, and Tableau sometimes opens it already selected.
    sheet = dialog.locator(f'[role="option"][title="{CROSSTAB_SHEET}"]')
    if sheet.get_attribute("aria-selected") != "true":
        sheet.click()
    dialog.locator(
        f'[role="option"][title="{CROSSTAB_SHEET}"][aria-selected="true"]'
    ).wait_for()

    with page.expect_download(timeout=timeout) as pending:
        dialog.get_by_role("button", name="Download").click()
    pending.value.save_as(destination)


def download_project(page, code, workbook, timeout=30_000, pause=False):
    """Download program, grade, and race crosstabs for one Tableau project."""
    for name, group in GROUPS.items():
        open_view(page, workbook, group, timeout)
        if pause and group is None:
            pause_updates(page)  # stays paused for the later views
        destination = OUTPUT_DIR / f"{code}_{name}.xlsx"
        download_crosstab(page, destination, timeout)
        print(f"Wrote {destination.name}")


def main():
    OUTPUT_DIR.mkdir(exist_ok=True)

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page(accept_downloads=True)

        login(page)
        print(f"Logged in: {page.url}")

        download_project(page, "elem_midd", ELEM_MIDD)
        download_project(page, "high", HIGH, HIGH_TIMEOUT, pause=True)

        browser.close()


if __name__ == "__main__":
    main()
