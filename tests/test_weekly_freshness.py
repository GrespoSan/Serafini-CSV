"""Regression tests for the Weekly ES widget; no external API or secrets."""
import unittest
from datetime import date, datetime, timedelta, timezone

from trend_daily_section import (
    parse_weekly_intraday, select_weekly_source, weekly_price_fresh,
    weekly_overlap_pct, weekly_exploration_html, yahoo_weekly_symbol,
)


class WeeklyFreshnessTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 12, 4, 8, 14, tzinfo=timezone.utc)
        self.old = datetime(2026, 12, 4, 0, 10, tzinfo=timezone.utc)
        self.times = [self.old - timedelta(minutes=m) for m in (15, 10, 5)]
        self.primary = dict(open=7318., high=7438.25, low=7309.25,
                            current_price=7400., asof=self.old,
                            closed_prices=dict.fromkeys(self.times, 7400.))
        self.alternative = dict(self.primary, current_price=7329.,
                                asof=self.now - timedelta(minutes=19))

    def test_exact_contract(self):
        self.assertEqual(yahoo_weekly_symbol("ESZ6", date(2026, 12, 4)), "ESZ26.CME")
        self.assertEqual(yahoo_weekly_symbol("ESH7", date(2026, 12, 31)), "ESH27.CME")
        self.assertEqual(yahoo_weekly_symbol("ESH0", date(2029, 12, 31)), "ESH30.CME")

    def test_stale_primary_fresh_alternative(self):
        self.assertFalse(weekly_price_fresh(self.primary, self.now))
        self.assertIs(select_weekly_source(self.primary, self.alternative, self.now),
                      self.alternative)

    def test_primary_priority(self):
        primary = dict(self.primary, asof=self.now - timedelta(minutes=5))
        self.assertIs(select_weekly_source(primary, self.alternative, self.now), primary)

    def test_reject_inconsistent_alternative(self):
        alternative = dict(self.alternative, open=7330.)
        self.assertIs(select_weekly_source(self.primary, alternative, self.now), self.primary)
        alternative = dict(self.alternative, closed_prices=dict.fromkeys(self.times, 7410.))
        self.assertIs(select_weekly_source(self.primary, alternative, self.now), self.primary)

    def test_freshness_boundary_and_future(self):
        self.assertTrue(weekly_price_fresh(dict(asof=self.now-timedelta(minutes=30)), self.now))
        self.assertFalse(weekly_price_fresh(dict(asof=self.now-timedelta(minutes=31)), self.now))
        self.assertFalse(weekly_price_fresh(dict(asof=self.now+timedelta(minutes=1)), self.now))

    def test_stale_widget_hides_current_marker_and_direction(self):
        values = dict(self.primary, previous_high=7343., previous_low=6982.5,
                      upper_touched=True, lower_touched=False, price_fresh=False,
                      source="Massive ESZ6 · 5m chiusi")
        self.assertAlmostEqual(weekly_overlap_pct(values), 9.361997226, places=6)
        html = weekly_exploration_html(values)
        self.assertIn("DATI NON AGGIORNATI", html)
        self.assertIn("9,4%", html)
        self.assertNotIn("Sopra massimo precedente", html)
        self.assertNotIn('class="spx-weekly-current"', html)
        self.assertNotIn("7.400,00", html)

    def test_fresh_widget(self):
        values = dict(self.alternative, previous_high=7343., previous_low=6982.5,
                      upper_touched=True, lower_touched=False, price_fresh=True,
                      source="Yahoo ESZ26.CME · 5m ritardati")
        html = weekly_exploration_html(values)
        self.assertIn("7.329,00", html)
        self.assertIn('class="spx-weekly-current"', html)
        self.assertNotIn("DATI NON AGGIORNATI", html)
        self.assertNotIn("Sopra massimo precedente", html)


if __name__ == "__main__":
    unittest.main()
