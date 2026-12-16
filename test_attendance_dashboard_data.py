import unittest

from attendance_dashboard_data import (
    dataframe_from_table_text,
    enrich_attendance_frame,
)


class AttendanceDashboardDataTests(unittest.TestCase):
    def test_builds_all_subject_rows_and_calculates_totals(self):
        table_text = """S.No. | Subject | Classes Held | Classes Present | Attendance Percentage
1 | Sample Subject A | 4 | 3 | 75.0%
2 | Sample Subject B | 2 | 0 |
3 | Sample Subject C | 5 | 5 | 100.0%"""

        frame = dataframe_from_table_text(table_text)
        frame, total_held, total_present, overall_percentage = (
            enrich_attendance_frame(frame)
        )

        self.assertEqual(len(frame), 3)
        self.assertEqual(total_held, 11)
        self.assertEqual(total_present, 8)
        self.assertAlmostEqual(overall_percentage, 72.727272, places=5)
        self.assertEqual(frame.loc[1, "Attendance Percentage"], "0.0%")
        self.assertEqual(frame.loc[1, "Classes Missed"], 2)
        self.assertEqual(frame.loc[2, "Classes Missed"], 0)


if __name__ == "__main__":
    unittest.main()
