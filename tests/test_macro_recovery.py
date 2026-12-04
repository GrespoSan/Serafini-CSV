import unittest
from datetime import date, datetime, timedelta, timezone
from fred_release_calendar import parse_fred_calendar, verified_snapshot
from trend_daily_section import continuous_week_allowed, continuous_week_agrees


class MacroRecoveryTests(unittest.TestCase):
    def test_fred_time_conversion(self):
        html = "<div>Friday December 04, 2026</div><div>7:30 am</div><a>Employment Situation</a><p>All times are US Central Time.</p>"
        rows = parse_fred_calendar(html, "NFP", date(2026, 11, 30), date(2026, 12, 4), "https://fred.stlouisfed.org/")
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["clock"], "14:30")
        self.assertEqual(rows[0]["kind"], "NFP")

    def test_unrecognized_fred_rejected(self):
        with self.assertRaises(ValueError):
            parse_fred_calendar("<html>Access denied</html>", "NFP", date(2026, 11, 30), date(2026, 12, 4), "")

    def test_dated_snapshot_not_recurrent(self):
        self.assertTrue(any(x["kind"] == "NFP" for x in verified_snapshot(date(2026, 11, 30), date(2026, 12, 4))))
        self.assertEqual(verified_snapshot(date(2027, 1, 1), date(2027, 1, 7)), [])

    def test_continuous_roll_guard(self):
        self.assertTrue(continuous_week_allowed("ESZ6", date(2026, 12, 4)))
        self.assertFalse(continuous_week_allowed("ESZ6", date(2026, 12, 11)))
        self.assertFalse(continuous_week_allowed("ESH7", date(2026, 12, 14)))

    def test_continuous_needs_primary_and_history_agreement(self):
        now = datetime(2026, 12, 4, 1, 0, tzinfo=timezone.utc)
        prices = {now - timedelta(minutes=5*i): 7400. for i in range(1, 30)}
        p = dict(open=7318., high=7438.25, low=7309.25, asof=now, closed_prices=prices)
        a = dict(p, closed_prices=dict(prices), asof=now+timedelta(hours=7))
        self.assertTrue(continuous_week_agrees(p, a))
        self.assertFalse(continuous_week_agrees(None, a))
        a["closed_prices"][min(prices)] += 5
        self.assertFalse(continuous_week_agrees(p, a))


if __name__ == "__main__":
    unittest.main()
