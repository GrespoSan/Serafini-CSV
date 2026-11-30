import unittest
from option_volume_profile import build_volume_profiles, append_volume_pine


class RawVolumeTests(unittest.TestCase):
    def setUp(self):
        self.snapshot = {"data": {"options": [
            {"option": "SPXW261130C07300000", "volume": 12, "gamma": 0.0},
            {"option": "SPXW261130P07300000", "volume": 9, "open_interest": 99999},
            {"option": "SPXW261130C07305000", "volume": 3},
            {"option": "SPXW261204C07300000", "volume": 50},
        ]}}
        self.groups = {"0DTE": {"expiry": "2026-11-30", "rows": [
            {"strike_spx": 7300}, {"strike_spx": 7305}]},
            "Weekly": {"expiry": "2026-12-04", "rows": [{"strike_spx": 7300}]}}
        self.code = 'indicator("SPX", max_lines_count=500, max_labels_count=90)'

    def test_raw_counts_and_expiry(self):
        groups = build_volume_profiles(self.snapshot, self.groups)
        self.assertEqual(groups["0DTE"]["rows"], [
            {"strike_spx": 7300., "call_volume": 12., "put_volume": 9.},
            {"strike_spx": 7305., "call_volume": 3., "put_volume": 0.}])
        self.assertEqual(groups["Weekly"]["rows"][0]["call_volume"], 50.)

    def test_pine_off_and_separate_budget(self):
        out = append_volume_pine(self.code, build_volume_profiles(self.snapshot, self.groups), 12)
        self.assertIn("volProfileShow = input.bool(false", out)
        self.assertIn("max_boxes_count=400", out)
        self.assertIn("max_lines_count=500", out)
        self.assertIn("7312.0", out)
        self.assertIn('options=["0DTE", "Weekly"]', out)

    def test_weekly_only(self):
        out = append_volume_pine(self.code, build_volume_profiles(self.snapshot, self.groups), 12, weekly_only=True)
        self.assertNotIn("odteCoreLow", out)
        self.assertNotIn("offsetOdte", out)
        self.assertIn('options=["Weekly"]', out)

    def test_invalid_volume(self):
        self.snapshot["data"]["options"][0]["volume"] = -1
        with self.assertRaises(ValueError):
            build_volume_profiles(self.snapshot, self.groups)


if __name__ == "__main__":
    unittest.main()
