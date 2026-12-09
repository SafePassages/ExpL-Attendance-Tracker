"""Sign in to the Aeries admin site and choose the school year and school.

Opens a visible browser, signs in through SSO (finished by hand), and switches
the school the session is scoped to. Aeries Query results are always limited to
the school and year selected here.
"""

from __future__ import annotations

import os
import re
import time
from dataclasses import dataclass, replace
from pathlib import Path
from urllib.parse import quote

PROJECT_DIR = Path(__file__).resolve().parents[1]
ENV_PATH = PROJECT_DIR / ".env"
STATE_PATH = PROJECT_DIR / ".session" / "state.json"

BASE_URL = "https://oaklandusd.aeries.net/admin/"
LOGIN_PATH = "Login.aspx"
HOME_PATH = "Default.aspx"
QUERY_PATH = "Query.aspx"
SCHOOL_YEAR = "2026-2027"
SESSION_MAX_AGE_S = 30 * 60

SCHOOL_LABEL = "#ctl00_lblSchoolName"
YEAR_LABEL = "#ctl00_lblYearName"

# Shown when no school is selected; never a school we report on.
IGNORED_SCHOOLS = {"oakland unified school district"}


class SessionExpired(RuntimeError):
    """Aeries sent the browser back to the login page."""


@dataclass(frozen=True)
class School:
    name: str
    code: str


def load_env(path: Path) -> None:
    if not path.is_file():
        return
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip("'\""))


def username() -> str:
    load_env(ENV_PATH)
    value = (os.environ.get("AERIES_USERNAME") or "").strip()
    if not value:
        raise SystemExit(f"Set AERIES_USERNAME in the environment or in {ENV_PATH}")
    return value


def admin_url(path: str) -> str:
    return BASE_URL + path


def normalize_school_name(name: str) -> str:
    text = re.sub(r"\s+", " ", (name or "").strip()).casefold()
    text = re.sub(r"^\d+\s*[-:]?\s*", "", text)
    text = text.replace("-", " ")
    text = re.sub(r"\bhs\b", "high school", text)
    text = re.sub(r"[^a-z0-9 ]", "", text)
    return re.sub(r"\s+", " ", text).strip()


def is_ignored_school(name: str) -> bool:
    return normalize_school_name(name) in IGNORED_SCHOOLS


def school_name_tokens(name: str) -> list[str]:
    skip = frozenset({"the", "for", "elementary", "of", "high", "academy", "school"})
    return [token for token in normalize_school_name(name).split() if token not in skip]


def school_directory_entries(page) -> list[tuple[str, str]]:
    """(name, code) for every school the signed-in user can switch to."""
    found = page.evaluate(
        """() => {
          const found = [];
          const add = (name, code) => {
            name = (name || "").replace(/\\s+/g, " ").trim();
            code = (code || "").trim();
            if (!name || !/^\\d+$/.test(code) || code === "0") return;
            found.push([name, code]);
          };
          document.querySelectorAll(
            "#ctl00_ucNavigation_ddlSchool, #ctl00_ddlSchool, select[id*='ddlSchool'], select[name*='ddlSchool']"
          ).forEach((select) => {
            [...select.options].forEach((option) => add(option.text, option.value));
          });
          document.querySelectorAll("a[href*='sc=']").forEach((link) => {
            const match = (link.getAttribute("href") || "").match(/[?&]sc=(\\d+)/i);
            if (match) add(link.textContent, match[1]);
          });
          return found;
        }"""
    )
    entries: list[tuple[str, str]] = []
    seen: set[tuple[str, str]] = set()
    for name, code in found or []:
        item = (str(name), str(code))
        if item not in seen:
            seen.add(item)
            entries.append(item)
    return entries


def match_school_code(entries: list[tuple[str, str]], wanted: str) -> str | None:
    wanted_name = normalize_school_name(wanted)
    wanted_tokens = school_name_tokens(wanted)
    exact: list[str] = []
    partial: list[str] = []
    for name, code in entries:
        if normalize_school_name(name) == wanted_name:
            exact.append(code)
        elif wanted_tokens and all(token in normalize_school_name(name) for token in wanted_tokens):
            partial.append(code)
    if exact:
        return exact[0]
    if len(set(partial)) == 1:
        return partial[0]
    return None


def assign_school_codes(page, schools: list[School]) -> list[School]:
    """Fill in missing school codes by matching names against the Aeries school list."""
    if all(school.code for school in schools):
        return schools
    entries = school_directory_entries(page)
    if not entries:
        page.goto(admin_url("ChangeUserSchool.aspx"))
        page.wait_for_load_state("domcontentloaded")
        entries = school_directory_entries(page)
    if not entries:
        print("Could not read the Aeries school list. Schools without a code will be skipped.")
    assigned: list[School] = []
    for school in schools:
        if school.code:
            assigned.append(school)
            continue
        code = match_school_code(entries, school.name)
        if not code:
            print(f"{school.name}: no matching school code in Aeries")
            assigned.append(school)
            continue
        print(f"{school.name} -> school {code}")
        assigned.append(replace(school, code=code))
    return assigned


def session_is_fresh() -> bool:
    if not STATE_PATH.is_file():
        return False
    return time.time() - STATE_PATH.stat().st_mtime < SESSION_MAX_AGE_S


def launch_browser(playwright):
    try:
        return playwright.chromium.launch(headless=False, channel="chrome")
    except Exception:
        # Channel install is optional; fall back to whatever Chromium Playwright has.
        print("Google Chrome is not available to Playwright. Using bundled Chromium.")
        return playwright.chromium.launch(headless=False)


def login(page, email: str) -> None:
    page.goto(admin_url(LOGIN_PATH))
    page.locator("#divLoginContainer").wait_for(state="visible", timeout=30_000)
    page.locator("#LoginButtonContainer_OIDC button").click()
    email_field = page.locator("#Username_OIDC")
    email_field.wait_for(state="visible")
    email_field.fill(email)
    page.locator("#btnSignIn_OIDC").click()
    input("Finish signing in in the browser, then press Enter to continue... ")
    if LOGIN_PATH in page.url:
        raise SystemExit("Still on the Aeries login page.")


def ensure_logged_in(page, context, email: str) -> None:
    page.goto(admin_url(HOME_PATH))
    if LOGIN_PATH not in page.url:
        print("Using the saved Aeries session.")
        return
    if session_is_fresh():
        print("Saved Aeries session was rejected. Sign in again.")
    login(page, email)
    STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    context.storage_state(path=str(STATE_PATH))


def label_text(page, selector: str) -> str:
    label = page.locator(selector)
    if label.count() == 0:
        return ""
    return re.sub(r"\s+", " ", label.first.inner_text()).strip()


def set_school_year(page) -> None:
    page.goto(
        admin_url(f"ChangeUserYear.aspx?yr={SCHOOL_YEAR}&ReturnURL={quote(HOME_PATH, safe='')}")
    )
    page.wait_for_load_state("domcontentloaded")
    if LOGIN_PATH in page.url:
        raise SessionExpired("Aeries asked for a login while setting the school year.")


def open_query_for_school(page, school: School) -> None:
    """Switch the session to one school and land on the Query page.

    Raises if Aeries is not showing that school and year afterwards. A switch
    can fail quietly (no access to the school), which would otherwise file
    another school's numbers under this school's name.
    """
    page.goto(
        admin_url(
            f"ChangeUserSchool.aspx?sc={school.code}&ReturnURL={quote(QUERY_PATH, safe='')}"
        ),
        wait_until="domcontentloaded",
    )
    try:
        page.wait_for_url(
            lambda url: "ChangeUserSchool.aspx" not in url,
            wait_until="domcontentloaded",
            timeout=5_000,
        )
    except Exception:
        pass
    if LOGIN_PATH in page.url:
        raise SessionExpired("Aeries asked for a login while switching schools.")
    if QUERY_PATH not in page.url:
        page.goto(admin_url(QUERY_PATH), wait_until="domcontentloaded")
    if LOGIN_PATH in page.url:
        raise SessionExpired("Aeries asked for a login while opening the Query page.")

    year = label_text(page, YEAR_LABEL)
    if year != SCHOOL_YEAR:
        raise RuntimeError(f"Aeries is showing year {year!r}, expected {SCHOOL_YEAR}")
    shown = label_text(page, SCHOOL_LABEL)
    if not shown or is_ignored_school(shown):
        raise RuntimeError(
            f"Aeries is showing {shown or 'no school'!r} after switching to school {school.code}"
        )
