"""Download Daily Attendance crosstabs from OUSD Tableau custom views.

Opens a visible browser, signs in with TABLEAU_USERNAME / TABLEAU_PASSWORD,
opens each dashboard's saved "Safe Passages View", and downloads Crosstab sheet
"WS - Daily Atten" (CSV) into output/tableau_<timestamp>/.

For each dashboard, downloads View by Group = All Students (session totals),
Grade, and Ethnicity (Tableau's combined race/ethnicity categories).

Dashboards without a configured custom_path are skipped. Create/save a default
custom view in Tableau first (see README).
"""

from __future__ import annotations

import argparse
from datetime import datetime
from pathlib import Path

from aeries import PROJECT_DIR, launch_browser
from tableau import (
    DASHBOARDS,
    GROUP_BREAKDOWNS,
    Dashboard,
    STATE_PATH,
    VIEWPORT,
    credentials,
    download_crosstab,
    ensure_logged_in,
    open_dashboard,
    session_is_fresh,
)

OUTPUT_DIR = PROJECT_DIR / "output"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--dashboard",
        choices=[d.key for d in DASHBOARDS] + ["all"],
        default="all",
        help="which Daily Attendance dashboard to download (default: all configured)",
    )
    parser.add_argument(
        "--groups",
        choices=["all", "totals", "grade", "ethnicity"],
        default="all",
        help="which View by Group downloads to take (default: all)",
    )
    return parser.parse_args()


def selected_dashboards(key: str) -> tuple[Dashboard, ...]:
    if key == "all":
        return DASHBOARDS
    return tuple(d for d in DASHBOARDS if d.key == key)


def selected_groups(choice: str) -> tuple[tuple[str, str], ...]:
    if choice == "all":
        return GROUP_BREAKDOWNS
    wanted = {
        "totals": "",
        "grade": "__grade",
        "ethnicity": "__ethnicity",
    }[choice]
    return tuple(item for item in GROUP_BREAKDOWNS if item[1] == wanted)


def download_dashboards(
    dashboard_key: str = "all", *, groups: str = "all"
) -> Path:
    """Download configured custom views; return the output folder."""
    username, password = credentials()
    started = datetime.now()
    folder = OUTPUT_DIR / f"tableau_{started.strftime('%Y-%m-%d_%H%M%S')}"
    folder.mkdir(parents=True, exist_ok=False)
    group_specs = selected_groups(groups)
    print("Using saved custom views")
    print(
        "View by Group: "
        + ", ".join(name for name, _suffix in group_specs)
    )
    print(f"Writing to {folder}")

    from playwright.sync_api import sync_playwright

    wrote = 0
    with sync_playwright() as playwright:
        browser = launch_browser(playwright)
        context_options: dict = {"accept_downloads": True, "viewport": VIEWPORT}
        if session_is_fresh():
            context_options["storage_state"] = str(STATE_PATH)
        context = browser.new_context(**context_options)
        page = context.new_page()
        try:
            ensure_logged_in(page, context, username, password)
            for dashboard in selected_dashboards(dashboard_key):
                print(f"Opening {dashboard.key} ({dashboard.workbook})")
                if not dashboard.custom_path:
                    print(f"  No custom view configured for {dashboard.key}; skipping")
                    continue
                for group_name, suffix in group_specs:
                    label = group_name if group_name else "All Students"
                    try:
                        open_dashboard(page, dashboard, view_by_group=group_name)
                        dest = folder / f"{dashboard.key}{suffix}.csv"
                        path = download_crosstab(page, dest)
                        if path != dest:
                            path.replace(dest)
                            path = dest
                        print(f"  Wrote {path.name} ({label})")
                        wrote += 1
                    except Exception as error:
                        print(f"  Failed to download {dashboard.key} / {label}")
                        print(f"    {error}")
        finally:
            browser.close()

    if not wrote:
        raise SystemExit("No Tableau dashboards produced data.")
    return folder


def run() -> None:
    args = parse_args()
    download_dashboards(args.dashboard, groups=args.groups)


if __name__ == "__main__":
    run()
