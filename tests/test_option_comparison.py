import unittest
from option_comparison import build_comparison, top_overlap


class ComparisonTests(unittest.TestCase):
    def setUp(self):
        self.snap = {"data": {"options": [
            {"option": "SPXW261130C07300000", "volume": 80, "open_interest": 20, "gamma": .001},
            {"option": "SPXW261130P07300000", "volume": 0, "open_interest": 0, "gamma": .002},
            {"option": "SPXW261130C07350000", "volume": 40, "open_interest": 10, "gamma": .004},
            {"option": "SPXW261204C07350000", "volume": 999, "open_interest": 999, "gamma": .9},
        ]}}
        self.group = {"expiry": "2026-11-30", "rows": [
            {"strike_spx": 7300, "net_gamma": .1},
            {"strike_spx": 7350, "net_gamma": .2},
        ]}

    def test_raw_gamma_and_weight(self):
        result = build_comparison(self.snap, self.group)
        a, b = result["rows"]
        self.assertEqual(a["call_combined"], 100)
        self.assertEqual(a["call_gamma"], .001)
        self.assertIsNone(b["put_gamma"])
        self.assertAlmostEqual(a["effect"], -100/3)
        self.assertAlmostEqual(b["effect"], 100/3)
        self.assertAlmostEqual(a["effect"] + b["effect"], 0)

    def test_constant_gamma_no_effect(self):
        self.group["rows"][1]["net_gamma"] = .05
        self.snap["data"]["options"][2]["gamma"] = .001
        rows = build_comparison(self.snap, self.group)["rows"]
        self.assertTrue(all(abs(r["effect"]) < 1e-9 for r in rows))
        self.assertEqual(top_overlap(rows), (2, 2))

    def test_unweighted_mean_across_roots(self):
        self.snap["data"]["options"].append(
            {"option": "SPX261130C07300000", "volume": 10, "open_interest": 0, "gamma": .003})
        a = build_comparison(self.snap, self.group)["rows"][0]
        self.assertAlmostEqual(a["call_gamma"], .002)

    def test_zero_net_and_missing_gamma(self):
        self.group["rows"][0]["net_gamma"] = 0
        self.group["rows"][1]["net_gamma"] = 0
        result = build_comparison(self.snap, self.group)
        self.assertFalse(result["effect_available"])
        self.assertIsNone(result["rows"][0]["effect"])
        del self.snap["data"]["options"][0]["gamma"]
        with self.assertRaises(ValueError):
            build_comparison(self.snap, self.group)


if __name__ == "__main__":
    unittest.main()
