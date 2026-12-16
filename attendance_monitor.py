#!/usr/bin/env python3
"""Check an attendance table once and send Telegram alerts when it changes."""

import hashlib
import hmac
import json
import os
import re
import sys
import time
from collections import Counter
from pathlib import Path
from urllib.parse import urlsplit

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import TimeoutError as PlaywrightTimeoutError
from playwright.sync_api import sync_playwright

from telegram_api import TelegramAPIError, telegram_api_call


STATE_FILE = Path(
    os.getenv("ATTENDANCE_STATE_FILE", str(Path(__file__).with_name("last_status.json")))
)
TIMEOUT_MS = 30_000
NAVIGATION_TIMEOUT_MS = 60_000


def required_env(name):
    value = os.getenv(name)
    if not value:
        raise ValueError(f"Set the {name} environment variable.")
    return value


def normalize(text):
    return re.sub(r"\s+", " ", text or "").strip()


def parse_count(value):
    match = re.search(r"\d+", value or "")
    return int(match.group()) if match else None


def parse_attendance_rows(table_rows):
    header_index = next(
        (
            index
            for index, row in enumerate(table_rows)
            if any("subject" in cell.casefold() for cell in row)
            and any(
                "held" in cell.casefold() and "class" in cell.casefold()
                for cell in row
            )
            and any(
                "present" in cell.casefold() and "class" in cell.casefold()
                for cell in row
            )
        ),
        None,
    )
    if header_index is None:
        return None

    table_text = "\n".join(
        " | ".join(normalize(cell) for cell in row)
        for row in table_rows
        if any(normalize(cell) for cell in row)
    )
    header = [normalize(cell).casefold() for cell in table_rows[header_index]]
    subject_column = next(i for i, cell in enumerate(header) if "subject" in cell)
    held_column = next(
        i for i, cell in enumerate(header) if "class" in cell and "held" in cell
    )
    present_column = next(
        i for i, cell in enumerate(header) if "class" in cell and "present" in cell
    )
    status_column = next(
        (i for i, cell in enumerate(header) if "status" in cell),
        None,
    )

    absent_rows = []
    for row in table_rows[header_index + 1:]:
        if max(subject_column, held_column, present_column) >= len(row):
            continue
        held_count = parse_count(row[held_column])
        present_count = parse_count(row[present_column])
        status_is_absent = (
            status_column is not None
            and status_column < len(row)
            and re.search(r"\babsent\b", row[status_column], re.IGNORECASE)
        )
        if status_is_absent or (
            held_count is not None
            and present_count is not None
            and held_count > present_count
        ):
            absent_rows.append(normalize(" | ".join(row)))
    absent_rows.sort()
    return header_index, table_text, absent_rows


def format_change_alert(table_text, new_absent, table_changed):
    if not table_changed and not new_absent:
        return None

    details = []
    if table_changed:
        details.extend(
            [
                "Attendance table updated in the ERP.",
                "",
                "Current subject attendance:",
                table_text,
            ]
        )
    if new_absent:
        details.extend(
            [
                "",
                f"New missed-class entr{'y' if len(new_absent) == 1 else 'ies'} detected.",
            ]
        )
        details.extend(f"- {row}" for row in new_absent[:10])
    return "\n".join(details)


def click_visible_text(page, text):
    locator = page.get_by_text(text, exact=True)
    deadline = time.monotonic() + TIMEOUT_MS / 1000
    while time.monotonic() < deadline:
        for index in range(locator.count()):
            candidate = locator.nth(index)
            if candidate.is_visible():
                candidate.click()
                return
        page.wait_for_timeout(250)
    raise RuntimeError(f"Could not find a visible {text!r} menu item.")


def read_state():
    if not STATE_FILE.exists():
        return None
    with STATE_FILE.open("r", encoding="utf-8") as state_file:
        return json.load(state_file)


def require_state_hmac_key():
    key = os.getenv("ATTENDANCE_STATE_HMAC_KEY")
    if os.getenv("GITHUB_ACTIONS", "").lower() == "true" and not key:
        raise ValueError(
            "Set ATTENDANCE_STATE_HMAC_KEY in GitHub Actions secrets."
        )
    return key


def state_fingerprint(value):
    key = require_state_hmac_key()
    encoded = value.encode("utf-8")
    if key:
        digest = hmac.new(key.encode("utf-8"), encoded, hashlib.sha256).hexdigest()
        return f"hmac-sha256:{digest}"
    return f"sha256:{hashlib.sha256(encoded).hexdigest()}"


def write_state(table_hash, absent_rows):
    STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    state = {
        "state_version": 2,
        "table_hash": table_hash,
        "absent_fingerprints": [state_fingerprint(row) for row in absent_rows],
    }
    temporary_file = STATE_FILE.with_suffix(".json.tmp")
    with temporary_file.open("w", encoding="utf-8") as state_file:
        json.dump(state, state_file, ensure_ascii=False, indent=2)
        state_file.write("\n")
    os.replace(temporary_file, STATE_FILE)


def send_telegram_message(message):
    token = required_env("TELEGRAM_BOT_TOKEN")
    chat_id = required_env("TELEGRAM_CHAT_ID")
    telegram_api_call(
        token,
        "sendMessage",
        payload={"chat_id": chat_id, "text": message},
        timeout=20,
    )


def collect_attendance(username=None, password=None):
    username = username or os.getenv("PORTAL_USERNAME")
    password = password or os.getenv("PORTAL_PASSWORD")
    login_url = os.getenv("LOGIN_URL") or "https://erp.lbrce.ac.in/Login/Default.aspx"

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        try:
            page = browser.new_page()
            page.set_default_timeout(TIMEOUT_MS)
            page.set_default_navigation_timeout(NAVIGATION_TIMEOUT_MS)

            if login_url:
                if not username or not password:
                    raise ValueError(
                        "Set PORTAL_USERNAME and PORTAL_PASSWORD when LOGIN_URL is set."
                    )
                username_selector = os.getenv(
                    "LOGIN_USERNAME_SELECTOR", "#txtusername"
                )
                password_selector = os.getenv(
                    "LOGIN_PASSWORD_SELECTOR", "#txtpassword"
                )
                try:
                    page.goto(
                        login_url,
                        wait_until="commit",
                        timeout=NAVIGATION_TIMEOUT_MS,
                    )
                    page.locator(username_selector).wait_for(
                        state="visible",
                        timeout=TIMEOUT_MS,
                    )
                    page.locator(password_selector).wait_for(
                        state="visible",
                        timeout=TIMEOUT_MS,
                    )
                except PlaywrightTimeoutError as error:
                    raise RuntimeError(
                        "The ERP login page or its login fields did not load in time. "
                        "Try again; if it persists, verify the ERP is reachable from "
                        "the hosting service."
                    ) from error

                login_page_url = page.url
                page.locator(username_selector).fill(username)
                page.locator(password_selector).fill(password)
                page.locator(
                    os.getenv(
                        "LOGIN_SUBMIT_SELECTOR", 'button[onclick="return login()"]'
                    )
                ).click()
                try:
                    page.wait_for_function(
                        """url => window.location.href !== url ||
                            Boolean(document.querySelector(
                                "#alert_container #alert_div"
                            ))""",
                        arg=login_page_url,
                        timeout=TIMEOUT_MS,
                    )
                except PlaywrightTimeoutError as error:
                    raise RuntimeError(
                        "The ERP did not complete the login request. Verify the "
                        "credentials in your configured environment secrets."
                    ) from error
                login_alert = page.locator("#alert_container #alert_div")
                if login_alert.is_visible():
                    message = normalize(login_alert.inner_text())
                    raise RuntimeError(
                        f"The ERP rejected the login: {message[:240]}"
                    )
                if page.url == login_page_url:
                    raise RuntimeError(
                        "The ERP login request completed without signing in. "
                        "Check the ERP account and configured credentials."
                    )

            click_visible_text(page, "Discipline")
            click_visible_text(page, "Attendance")

            table = None
            table_text = ""
            table_rows = []
            visible_table_counts = []
            attendance_table_selector = os.getenv(
                "ATTENDANCE_TABLE_SELECTOR",
                "#ContentPlaceHolder1_gvStdHistory",
            )
            deadline = time.monotonic() + TIMEOUT_MS / 1000
            while time.monotonic() < deadline and table is None:
                frames = page.frames
                visible_table_counts = []
                matching_tables = []
                for frame in frames:
                    visible_tables = frame.locator("table:visible")
                    visible_table_counts.append(visible_tables.count())

                    preferred_tables = frame.locator(attendance_table_selector)
                    preferred_count = preferred_tables.count()
                    preferred_matches = 0
                    for table_index in range(preferred_count):
                        candidate = preferred_tables.nth(table_index)
                        if not candidate.is_visible():
                            continue
                        rows = candidate.evaluate(
                            """table => Array.from(table.rows, row =>
                                Array.from(row.cells, cell =>
                                    (cell.innerText || cell.textContent || '').trim()
                                )
                            )"""
                        )
                        parsed = parse_attendance_rows(rows)
                        if parsed is not None:
                            matching_tables.append((candidate, rows, parsed))
                            preferred_matches += 1

                    if preferred_matches:
                        continue

                    for table_index in range(visible_tables.count()):
                        candidate = visible_tables.nth(table_index)
                        rows = candidate.evaluate(
                            """table => Array.from(table.rows, row =>
                                Array.from(row.cells, cell =>
                                    (cell.innerText || cell.textContent || '').trim()
                                )
                            )"""
                        )
                        parsed = parse_attendance_rows(rows)
                        if parsed is not None:
                            matching_tables.append((candidate, rows, parsed))

                if matching_tables:
                    table, table_rows, parsed = max(
                        matching_tables,
                        key=lambda candidate: (
                            len(candidate[1]) - candidate[2][0] - 1
                        ),
                    )
                    _, table_text, absent_rows = parsed
                if table is None:
                    page.wait_for_timeout(500)

            if table is None:
                location = urlsplit(page.url)
                debug_note = ""
                if os.getenv("ATTENDANCE_DEBUG", "").strip().lower() in {
                    "1",
                    "true",
                    "yes",
                }:
                    debug_path = Path(__file__).with_name("attendance_debug.png")
                    page.screenshot(path=str(debug_path), full_page=True)
                    debug_note = f" Local diagnostic screenshot saved to {debug_path}."
                raise RuntimeError(
                    f"Could not find an Attendance Details table with Subject, "
                    f"Classes Held, and Classes Present columns at "
                    f"{location.netloc}{location.path}. Visible tables by frame: "
                    f"{visible_table_counts}. Confirm the attendance details loaded."
                    f"{debug_note}"
                )
            if not table_text:
                raise RuntimeError("The attendance table loaded but was empty.")

            return table_text, absent_rows
        finally:
            browser.close()


def check_once(notify=True, alert_on_first_run=True):
    require_state_hmac_key()
    table_text, absent_rows = collect_attendance()
    table_hash = state_fingerprint(table_text)
    previous = read_state()
    if previous is not None and previous.get("state_version") != 2:
        previous = None

    if previous is None:
        # A long-running monitor starts from a baseline; a one-shot run can alert
        # about absences already present if using the default.
        new_absent = absent_rows if alert_on_first_run else []
        table_changed = False
    else:
        current_fingerprints = [state_fingerprint(row) for row in absent_rows]
        new_fingerprint_counts = Counter(current_fingerprints) - Counter(
            previous.get("absent_fingerprints", [])
        )
        new_absent = []
        for row, fingerprint in zip(absent_rows, current_fingerprints):
            if new_fingerprint_counts[fingerprint]:
                new_absent.append(row)
                new_fingerprint_counts[fingerprint] -= 1
        table_changed = table_hash != previous.get("table_hash")

    alert_message = format_change_alert(table_text, new_absent, table_changed)
    if alert_message:
        if notify:
            send_telegram_message(alert_message)
            print("Telegram alert sent.")
    else:
        print("No attendance changes.")

    # Do not advance the saved state if Telegram delivery failed; the next run retries.
    write_state(table_hash, absent_rows)
    return {
        "table_text": table_text,
        "absent_rows": absent_rows,
        "new_absent": new_absent,
        "table_changed": table_changed,
        "alert_message": alert_message,
        "is_baseline": previous is None,
    }


def main():
    try:
        check_once()
    except (
        TelegramAPIError,
        PlaywrightError,
        OSError,
        ValueError,
        RuntimeError,
    ) as error:
        print(f"Attendance check failed: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
