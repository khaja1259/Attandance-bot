import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import attendance_monitor
from attendance_monitor import (
    format_change_alert,
    format_subject_update_alerts,
    parse_attendance_rows,
    parse_overall_percentage,
    parse_subject_attendance,
    state_fingerprint,
    subject_state_key,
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

    def test_parses_subject_counts_and_blank_percentages(self):
        rows = [
            [
                "S.No.",
                "Subject",
                "Classes Held",
                "Classes Present",
                "Attendance Percentage",
            ],
            ["1", "Mathematics", "6", "0", ""],
            ["2", "Physics", "5", "4", "80.0%"],
        ]

        self.assertEqual(
            parse_subject_attendance(rows),
            [
                {
                    "subject": "Mathematics",
                    "held": 6,
                    "present": 0,
                    "percentage": "",
                },
                {
                    "subject": "Physics",
                    "held": 5,
                    "present": 4,
                    "percentage": "80.0%",
                },
            ],
        )

    def test_parses_overall_percentage_and_empty_value(self):
        self.assertEqual(parse_overall_percentage("Overall(%)\n81.25%"), "81.25%")
        self.assertIsNone(parse_overall_percentage("Overall(%)"))

    def test_present_alert_when_held_and_present_increase_equally(self):
        previous = {
            subject_state_key("Mathematics"): {"held": 6, "present": 5}
        }
        current = [
            {
                "subject": "Mathematics",
                "held": 7,
                "present": 6,
                "percentage": "85.7%",
            }
        ]

        self.assertEqual(
            format_subject_update_alerts(current, previous),
            ["✅ PRESENT in Mathematics (Present: 6/7, 85.7%)"],
        )

    def test_absent_alert_when_held_increases_and_present_does_not(self):
        previous = {
            subject_state_key("Physics"): {"held": 5, "present": 4}
        }
        current = [
            {
                "subject": "Physics",
                "held": 6,
                "present": 4,
                "percentage": "",
            }
        ]

        self.assertEqual(
            format_subject_update_alerts(current, previous),
            ["❌ ABSENT in Physics (Present: 4/6, N/A)"],
        )

    def test_unchanged_or_ambiguous_counts_do_not_alert(self):
        previous = {
            subject_state_key("Chemistry"): {"held": 5, "present": 4}
        }
        unchanged = [
            {
                "subject": "Chemistry",
                "held": 5,
                "present": 4,
                "percentage": "80%",
            }
        ]
        mixed_change = [
            {
                "subject": "Chemistry",
                "held": 7,
                "present": 5,
                "percentage": "71.4%",
            }
        ]

        self.assertEqual(format_subject_update_alerts(unchanged, previous), [])
        self.assertEqual(format_subject_update_alerts(mixed_change, previous), [])

    def test_check_once_saves_baseline_and_does_not_repeat_subject_alert(self):
        before = [
            {
                "subject": "Mathematics",
                "held": 6,
                "present": 5,
                "percentage": "83.3%",
            }
        ]
        after = [
            {
                "subject": "Mathematics",
                "held": 7,
                "present": 6,
                "percentage": "85.7%",
            }
        ]

        with tempfile.TemporaryDirectory() as directory:
            state_path = Path(directory) / "last_status.json"
            with patch.object(attendance_monitor, "STATE_FILE", state_path):
                with patch.object(
                    attendance_monitor,
                    "collect_attendance",
                    return_value=("sample table", [], before, "81.2%"),
                ):
                    baseline = attendance_monitor.check_once(
                        notify=False,
                        alert_on_first_run=False,
                    )

                state = json.loads(state_path.read_text(encoding="utf-8"))
                self.assertEqual(state["state_version"], 3)
                self.assertEqual(state["overall_percentage"], "81.2%")
                self.assertEqual(len(state["subjects"]), 1)
                self.assertNotIn("Mathematics", state_path.read_text(encoding="utf-8"))
                self.assertTrue(baseline["is_baseline"])

                with patch.object(
                    attendance_monitor,
                    "collect_attendance",
                    return_value=("sample table updated", [], after, "82.0%"),
                ):
                    changed = attendance_monitor.check_once(notify=False)
                    unchanged = attendance_monitor.check_once(notify=False)

        self.assertEqual(
            changed["subject_alerts"],
            ["✅ PRESENT in Mathematics (Present: 6/7, 85.7%)"],
        )
        self.assertEqual(unchanged["subject_alerts"], [])
        self.assertIsNone(unchanged["alert_message"])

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
