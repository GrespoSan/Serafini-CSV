import unittest
from pine_gamma_grid import append_gamma_grid


class GammaGridExportTests(unittest.TestCase):
    def test_full_export(self):
        code = 'indicator("SPX", max_lines_count=500, max_labels_count=20)\n'
        out = append_gamma_grid(code, 7344.49)
        self.assertIn('ngGridShow = input.bool(false', out)
        self.assertIn('ngGridStep = input.float(50.0', out)
        self.assertIn('ngGridReference = 7344.49000000', out)
        self.assertIn('ngGridPeak(weeklyLevels, weeklyValues', out)
        self.assertIn('ngGridPeak(odteLevels, odteValues', out)
        self.assertIn('max_labels_count=90', out)
        self.assertIn('max_lines_count=500', out)
        self.assertIn('startIndex + 59', out)

    def test_weekly_only(self):
        out = append_gamma_grid('indicator("SPX", max_labels_count=20)\n',
                                7344.49, weekly_only=True)
        self.assertIn('ngGridPeak(weeklyLevels, weeklyValues', out)
        self.assertNotIn('odteLevels', out)
        self.assertNotIn('showCurrentOdte', out)

    def test_no_duplicate_or_invalid_reference(self):
        code = 'indicator("SPX", max_labels_count=20)\n'
        with self.assertRaises(ValueError):
            append_gamma_grid(code, float('nan'))
        with self.assertRaises(ValueError):
            append_gamma_grid(append_gamma_grid(code, 7344.49), 7344.49)


if __name__ == "__main__":
    unittest.main()
