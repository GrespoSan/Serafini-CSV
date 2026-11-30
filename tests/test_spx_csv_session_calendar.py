"""Regression: Thanksgiving 2026, UTC midnight, and incomplete short session."""
import unittest
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import pandas as pd

from spx_csv_session import spx_csv_session
from es_spx_basis import calculate_basis


class SessionCalendarTests(unittest.TestCase):
    def test_friday_night_utc_saturday(self):
        captured = datetime.fromisoformat("2026-11-28T02:04:00+01:00")
        self.assertEqual(spx_csv_session(captured),
                         (date(2026, 11, 27), date(2026, 11, 30), date(2026, 12, 4)))

    def test_monday_premarket(self):
        captured = datetime.fromisoformat("2026-11-30T08:00:00+01:00")
        self.assertEqual(spx_csv_session(captured),
                         (date(2026, 11, 30), date(2026, 11, 30), date(2026, 12, 4)))

    def test_reduced_session_complete_and_incomplete(self):
        idx = pd.date_range("2026-11-27 09:30", periods=14, freq="15min",
                            tz=ZoneInfo("America/New_York"))
        spx = pd.Series(7300., index=idx)
        es = spx + 47.
        out = calculate_basis(es, spx, date(2026, 11, 30))
        self.assertEqual(out["reference_date"], date(2026, 11, 27))
        self.assertEqual(out["bar_count"], 14)
        self.assertEqual(out["expected_bar_count"], 14)
        self.assertEqual(out["basis"], 47.)
        with self.assertRaisesRegex(ValueError, "13/14"):
            calculate_basis(es.iloc[:-1], spx, date(2026, 11, 30))

    def test_no_fallback_to_older_session(self):
        idx = pd.date_range("2026-11-25 09:30", periods=26, freq="15min",
                            tz=ZoneInfo("America/New_York"))
        spx = pd.Series(7300., index=idx)
        with self.assertRaisesRegex(ValueError, "0/14"):
            calculate_basis(spx + 47., spx, date(2026, 11, 30))


if __name__ == "__main__":
    unittest.main()
