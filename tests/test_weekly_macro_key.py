import tempfile
import unittest
from datetime import date, datetime
from pathlib import Path
from weekly_macro_key import (ROME, select_candidates, make_record, freeze_record, week_bounds)


def event(day, clock, kind):
    return dict(day=date.fromisoformat(day), clock=clock, kind=kind,
                source="https://www.federalreserve.gov", provider="test",
                priority="ALTA", status="scheduled")


class WeeklyMacroTests(unittest.TestCase):
    def setUp(self):
        self.events = [
            event("2026-12-07", "16:00", "ISM Services PMI"),
            event("2026-12-09", "20:00", "FOMC — decisione tassi"),
            event("2026-12-09", "20:30", "Conferenza stampa Fed"),
            event("2026-12-11", "14:30", "CPI"),
            event("2026-12-14", "14:30", "NFP"),
        ]
        self.health = dict(healthy=["Fed", "BLS", "BEA", "ISM", "Census", "Jobless Claims"], failed={})
        self.monday = datetime(2026, 12, 7, 8, 0, tzinfo=ROME)

    def test_week_stable_and_fed_grouped(self):
        monday = select_candidates(self.events, self.monday.date())
        friday = select_candidates(self.events, date(2026, 12, 11))
        self.assertEqual(monday, friday)
        self.assertEqual([x["kind"] for x in monday], ["FOMC — decisione tassi", "CPI"])
        self.assertEqual(monday[0]["related"][0]["clock"], "20:30")

    def test_no_forced_event(self):
        self.assertEqual(select_candidates(self.events[:1], self.monday.date()), [])

    def test_partial_or_late_cannot_freeze(self):
        partial = dict(self.health, failed={"BEA": "timeout"})
        self.assertFalse(make_record(self.events, partial, self.monday)["ex_ante"])
        friday = datetime(2026, 12, 11, 8, 0, tzinfo=ROME)
        self.assertFalse(make_record(self.events, self.health, friday)["ex_ante"])
        monday_after_event = [event("2026-12-07", "07:00", "CPI")]
        self.assertFalse(make_record(monday_after_event, self.health, self.monday)["ex_ante"])

    def test_frozen_archive_is_immutable(self):
        record = make_record(self.events, self.health, self.monday)
        self.assertTrue(record["ex_ante"])
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "week.json"
            self.assertTrue(freeze_record(record, path))
            original = path.read_text()
            self.assertFalse(freeze_record(dict(record, candidates=[]), path))
            self.assertEqual(original, path.read_text())

    def test_year_coverage(self):
        next_year = datetime(2027, 1, 4, 8, 0, tzinfo=ROME)
        self.assertFalse(make_record([], self.health, next_year)["ex_ante"])


if __name__ == "__main__":
    unittest.main()
