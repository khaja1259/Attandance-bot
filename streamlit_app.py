#!/usr/bin/env python3
"""Private, manual Streamlit dashboard for the ERP attendance summary."""

import hashlib
import hmac
import json
import os
import re
import subprocess
import sys
from collections import Counter
from pathlib import Path

import pandas as pd
import streamlit as st
from playwright.sync_api import Error as PlaywrightError
from streamlit.errors import StreamlitSecretNotFoundError

from attendance_monitor import collect_attendance
from telegram_api import TelegramAPIError, telegram_api_call


st.set_page_config(page_title="LBRCE Attendance", page_icon="📘", layout="wide")

STATE_FILE = Path(
    os.getenv(
        "STREAMLIT_STATE_FILE",
        str(Path(__file__).with_name("last_status_streamlit.json")),
    )
)


@st.cache_resource(show_spinner="Preparing the Chromium browser on first run...")
def ensure_chromium_installed():
    from playwright.sync_api import sync_playwright

    with sync_playwright() as playwright:
        executable = Path(playwright.chromium.executable_path)

    if executable.is_file():
        return

    result = subprocess.run(
        [sys.executable, "-m", "playwright", "install", "chromium"],
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
    )
    if result.returncode != 0:
        raise RuntimeError(
            "Could not install Chromium. Check the Streamlit app logs and "
            "the system packages configured for Playwright."
        )


def setting(name):
    try:
        value = st.secrets.get(name)
    except StreamlitSecretNotFoundError:
        value = None
    if value is None:
        value = os.getenv(name)
    return str(value).strip() if value is not None else ""


def require_dashboard_login():
    expected_password = setting("DASHBOARD_PASSWORD")
    if not expected_password:
        st.error(
            "Dashboard access is locked. Configure a strong DASHBOARD_PASSWORD "
            "in Streamlit secrets before using this app."
        )
        st.stop()

    if st.session_state.get("dashboard_authenticated"):
        if st.sidebar.button("Lock dashboard"):
            st.session_state.pop("dashboard_authenticated", None)
            st.rerun()
        return

    st.title("LBRCE Attendance")
    with st.form("dashboard_login"):
        entered_password = st.text_input("Dashboard password", type="password")
        submitted = st.form_submit_button("Unlock")

    if submitted:
        if hmac.compare_digest(entered_password, expected_password):
            st.session_state["dashboard_authenticated"] = True
            st.rerun()
        st.error("Incorrect dashboard password.")
    st.stop()


def dataframe_from_table_text(table_text):
    rows = [
        [cell.strip() for cell in line.split(" | ")]
        for line in table_text.splitlines()
        if line.strip()
    ]
    header_index = next(
        (
            index
            for index, row in enumerate(rows)
            if any("subject" in cell.casefold() for cell in row)
            and any("held" in cell.casefold() for cell in row)
            and any("present" in cell.casefold() for cell in row)
        ),
        None,
    )
    if header_index is None:
        return pd.DataFrame()

    headers = rows[header_index]
    data = [
        row
        for row in rows[header_index + 1:]
        if len(row) == len(headers)
    ]
    return pd.DataFrame(data, columns=headers)


def send_change_alert(message):
    token = setting("TELEGRAM_BOT_TOKEN")
    chat_id = setting("TELEGRAM_CHAT_ID")
    if not token or not chat_id:
        return False
    telegram_api_call(
        token,
        "sendMessage",
        payload={"chat_id": chat_id, "text": message},
    )
    return True


def read_snapshot():
    if not STATE_FILE.exists():
        return None
    with STATE_FILE.open("r", encoding="utf-8") as state_file:
        return json.load(state_file)


def write_snapshot(table_hash, absent_rows):
    STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    temporary_file = STATE_FILE.with_suffix(".json.tmp")
    with temporary_file.open("w", encoding="utf-8") as state_file:
        json.dump(
            {"table_hash": table_hash, "absent_rows": absent_rows},
            state_file,
            ensure_ascii=False,
            indent=2,
        )
        state_file.write("\n")
    os.replace(temporary_file, STATE_FILE)


def run_manual_check():
    username = setting("PORTAL_USERNAME")
    password = setting("PORTAL_PASSWORD")
    if not username or not password:
        st.error(
            "Configure PORTAL_USERNAME and PORTAL_PASSWORD in Streamlit secrets."
        )
        return

    try:
        ensure_chromium_installed()
        with st.spinner("Logging in and reading Attendance Details..."):
            table_text, absent_rows = collect_attendance(username, password)
    except (
        PlaywrightError,
        TelegramAPIError,
        OSError,
        ValueError,
        RuntimeError,
        subprocess.SubprocessError,
    ) as error:
        st.error(f"Attendance check failed: {error}")
        return

    table_hash = hashlib.sha256(table_text.encode("utf-8")).hexdigest()
    try:
        previous = read_snapshot()
    except (OSError, json.JSONDecodeError) as error:
        st.error(f"Could not read the saved attendance baseline: {error}")
        return

    if previous is None:
        try:
            write_snapshot(table_hash, absent_rows)
        except OSError as error:
            st.error(f"Could not save the attendance baseline: {error}")
            return
        st.info("Initial comparison baseline saved for this browser session.")
    else:
        new_absent = list(
            (
                Counter(absent_rows)
                - Counter(previous.get("absent_rows", []))
            ).elements()
        )
        table_changed = table_hash != previous.get("table_hash")

        if new_absent or table_changed:
            alert_lines = []
            if table_changed:
                alert_lines.append("Attendance Details table updated in the ERP.")
            if new_absent:
                alert_lines.append("New missed-class entries detected.")
            try:
                sent = send_change_alert("\n".join(alert_lines))
            except TelegramAPIError as error:
                st.warning(f"Telegram alert failed: {error}")
                sent = False

            if sent:
                st.success("Attendance changed; Telegram alert sent.")
            elif not setting("TELEGRAM_BOT_TOKEN") or not setting("TELEGRAM_CHAT_ID"):
                st.warning(
                    "Attendance changed, but Telegram is not configured in secrets."
                )
            if sent:
                try:
                    write_snapshot(table_hash, absent_rows)
                except OSError as error:
                    st.error(f"Could not save the updated attendance baseline: {error}")
                    return
        else:
            st.success("Attendance details loaded; no changes detected.")

    st.session_state["latest_attendance"] = {
        "table_text": table_text,
        "absent_rows": absent_rows,
    }


require_dashboard_login()

st.title("LBRCE Attendance")
st.caption("Manual attendance summary from the ERP portal.")
st.warning(
    "This dashboard checks only when you press the button. It does not run "
    "automatically while the page is closed or the Streamlit app is asleep."
)
st.info(
    "The ERP page provides cumulative subject totals, not a day-by-day "
    "attendance log. Missed classes are inferred when Classes Held is greater "
    "than Classes Present."
)

if st.button("Check attendance now", type="primary"):
    run_manual_check()

latest = st.session_state.get("latest_attendance")
if latest:
    st.subheader("Attendance Details")
    st.metric("Subjects with missed classes", len(latest["absent_rows"]))
    frame = dataframe_from_table_text(latest["table_text"])
    if frame.empty:
        st.code(latest["table_text"])
    else:
        st.dataframe(frame, hide_index=True, use_container_width=True)

    if latest["absent_rows"]:
        st.subheader("Subjects with missed classes")
        for row in latest["absent_rows"]:
            st.write(f"- {row}")
