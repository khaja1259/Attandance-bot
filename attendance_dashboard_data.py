"""Attendance table parsing and derived summary values for the dashboard."""

import pandas as pd


def dataframe_from_table_text(table_text):
    rows = [
        [cell.strip() for cell in line.split("|")]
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


def enrich_attendance_frame(frame):
    held_column = next(
        (
            column
            for column in frame.columns
            if "class" in column.casefold() and "held" in column.casefold()
        ),
        None,
    )
    present_column = next(
        (
            column
            for column in frame.columns
            if "class" in column.casefold() and "present" in column.casefold()
        ),
        None,
    )
    if held_column is None or present_column is None:
        raise ValueError("Attendance table is missing class totals.")

    held = pd.to_numeric(frame[held_column], errors="coerce")
    present = pd.to_numeric(frame[present_column], errors="coerce")
    frame["Classes Missed"] = (held - present).clip(lower=0).fillna(0).astype(int)

    percentage_column = next(
        (
            column
            for column in frame.columns
            if "percentage" in column.casefold()
        ),
        None,
    )
    if percentage_column is None:
        percentage_column = "Attendance Percentage"
        frame[percentage_column] = ""

    calculated = present.div(held.where(held != 0)).mul(100)
    formatted = calculated.map(
        lambda value: f"{value:.1f}%" if pd.notna(value) else "—"
    )
    existing = frame[percentage_column].fillna("").astype(str).str.strip()
    frame[percentage_column] = [
        value if value else fallback
        for value, fallback in zip(existing, formatted)
    ]

    total_held = int(held.fillna(0).sum())
    total_present = int(present.fillna(0).sum())
    overall_percentage = (
        total_present / total_held * 100 if total_held else 0.0
    )
    return frame, total_held, total_present, overall_percentage
