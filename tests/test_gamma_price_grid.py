import unittest
from gamma_price_grid import build_gamma_price_grid
from pine_gamma_grid import append_gamma_grid


class GammaPriceGridTests(unittest.TestCase):
    def test_common_grid_and_negative_dominant_peak(self):
        groups = {"0DTE": {"rows": [
            {"strike_spx": 7250, "net_gamma": -5},
            {"strike_spx": 7375, "net_gamma": -100}]},
            "Weekly": {"rows": [{"strike_spx": 7425, "net_gamma": 90}]}}
        grid = build_gamma_price_grid(groups, 7300, 12, 50)
        self.assertEqual(grid, [
            {"price": 7287., "percent": -50},
            {"price": 7337., "percent": 0},
            {"price": 7387., "percent": 50},
            {"price": 7437., "percent": 100}])

    def test_tie_uses_lower_strike_and_empty(self):
        groups = {"0DTE": {"rows": [{"strike_spx": 7300, "net_gamma": -10},
                                     {"strike_spx": 7310, "net_gamma": 10},
                                     {"strike_spx": 7400, "net_gamma": 0}]}}
        self.assertEqual(build_gamma_price_grid(groups, 7325)[0],
                         {"price": 7300., "percent": -50})
        self.assertEqual(build_gamma_price_grid({}, 7300), [])

    def test_export_uses_selected_step_and_off_defaults(self):
        code = append_gamma_grid("indicator(max_labels_count=20)", 7312, step=25)
        self.assertIn("ngGridStep = input.float(25.00000000,", code)
        self.assertIn("ngGridShow = input.bool(false", code)
        self.assertIn("ngGridShowLabels = input.bool(false", code)


if __name__ == "__main__":
    unittest.main()
