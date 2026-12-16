import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import attendance_monitor
from attendance_monitor import (
    format_change_alert,
    parse_attendance_rows,
    state_fingerprint,
)


class AttendanceParserTests(unittest.TestCase):
    def test_parses_all_subjects_and_finds_missed_classes(self):
        rows = [
            [
                "S.No.",
                "Subject",
                "Classes Held",
                "Classes Present",
                "Attendance Percentage",
            ],
            ["1", "Sample Subject A", "6", "4", "66.7%"],
            ["2", "Sample Subject B", "4", "2", "50.0%"],
            ["3", "Sample Subject C", "6", "5", "83.3%"],
            ["4", "Sample Subject D", "2", "0", ""],
            ["5", "Sample Subject E", "3", "2", "66.7%"],
            ["6", "Sample Subject F", "5", "3", "60.0%"],
            ["7", "Sample Subject G Lab", "6", "6", "100.0%"],
            ["8", "Sample Subject H Lab", "6", "0", ""],
            ["9", "Sample Subject I", "6", "3", "50.0%"],
            ["10", "Sample Subject J", "2", "2", "100.0%"],
        ]

        parsed = parse_attendance_rows(rows)

        self.assertIsNotNone(parsed)
        _, table_text, absent_rows = parsed
        self.assertEqual(len(table_text.splitlines()), 11)
        self.assertIn("Sample Subject J", table_text)
        self.assertEqual(len(absent_rows), 8)
        self.assertTrue(
            any("Sample Subject H Lab" in row for row in absent_rows)
        )
        self.assertFalse(any("Sample Subject G Lab" in row for row in absent_rows))

    def test_ignores_tables_without_attendance_headers(self):
        self.assertIsNone(
            parse_attendance_rows(
                [["Month", "Total Class(s)", "Present Class(s)"], ["December", "46", "27"]]
            )
        )

    def test_change_alert_sends_table_and_new_missed_rows(self):
        message = format_change_alert(
            "Subject | Classes Held | Classes Present\nSample Subject | 2 | 0",
            ["Sample Subject | 2 | 0"],
            True,
        )

        self.assertIn("Current subject attendance:", message)
        self.assertIn("Sample Subject | 2 | 0", message)
        self.assertIn("New missed-class entry detected.", message)

    def test_action_state_persists_only_keyed_fingerprints(self):
        private_row = "Private Subject | 5 | 2"
        with tempfile.TemporaryDirectory() as directory:
            state_path = Path(directory) / "last_status.json"
            with patch.object(attendance_monitor, "STATE_FILE", state_path):
                with patch.dict(
                    os.environ,
                    {
                        "GITHUB_ACTIONS": "true",
                        "ATTENDANCE_STATE_HMAC_KEY": "test-key-not-a-secret",
                    },
                    clear=True,
                ):
                    attendance_monitor.write_state("table-hash", [private_row])

                    contents = state_path.read_text(encoding="utf-8")
                    state = json.loads(contents)
                    expected_fingerprint = state_fingerprint(private_row)

        self.assertNotIn("Private Subject", contents)
        self.assertEqual(state["state_version"], 2)
        self.assertEqual(
            state["absent_fingerprints"],
            [expected_fingerprint],
        )

    def test_actions_require_a_state_hmac_secret(self):
        with patch.dict(os.environ, {"GITHUB_ACTIONS": "true"}, clear=True):
            with self.assertRaisesRegex(
                ValueError,
                "ATTENDANCE_STATE_HMAC_KEY",
            ):
                state_fingerprint("sample attendance row")


if __name__ == "__main__":
    unittest.main()
