"""Regression tests: the Gold/Dow focus changes display only."""
import copy
from datetime import date
import unittest
from unittest.mock import patch, MagicMock

from mercati.gamma_visual_focus import (DEFAULT_FOCUS_PCT, focus_range, visible_count,
                                         FOCUS_EXPORT_MARKER, verify_focus_export)
from mercati.v2_universal_cboe import _pine


class GammaVisualFocusTests(unittest.TestCase):
    def setUp(self):
        self.groups = {
            "0DTE": {"expiry": date(2026, 12, 18), "rows": [
                {"strike": 95, "net": -12}, {"strike": 98, "net": -2},
                {"strike": 100, "net": 0}, {"strike": 102, "net": 3},
                {"strike": 105, "net": 20}]},
            "Weekly": {"expiry": date(2026, 12, 24), "rows": [
                {"strike": 100, "net": 7}, {"strike": 110, "net": -15}]}
        }

    def test_bounds_and_counts(self):
        self.assertEqual(DEFAULT_FOCUS_PCT, {"GLD": 2.0, "DJX": 2.5})
        rows = self.groups["0DTE"]["rows"]
        self.assertEqual(focus_range(100, 2), [98, 102])
        self.assertEqual(visible_count(rows, [98, 102]), 3)
        self.assertEqual(visible_count(rows, None), 5)
        limits = focus_range(100, 2.5, factor=100, shift=400)
        self.assertEqual(limits, [10140, 10660])
        self.assertEqual(visible_count(rows, limits, factor=100, shift=400), 3)
        self.assertIsNone(focus_range(None, 2))
        self.assertIsNone(focus_range(float("nan"), 2))
        self.assertIsNone(focus_range(100, 2, factor=-1))
        with self.assertRaises(ValueError):
            focus_range(100, 0)
        with self.assertRaises(ValueError):
            focus_range(100, float("inf"))

    def test_pine_preserves_all_original_arrays_and_conversion(self):
        original = copy.deepcopy(self.groups)
        for ticker, options in [
            ("GLD", {}),
            ("GLD", {"future_mode": True, "future_ratio": 10.5}),
            ("DJX", {"future_mode": True, "future_basis": 400.0}),
        ]:
            with self.subTest(ticker=ticker, options=options):
                full = _pine(ticker, self.groups, **options)
                focused = _pine(ticker, self.groups, **options,
                                visual_focus_pct=DEFAULT_FOCUS_PCT[ticker])
                disabled = _pine(ticker, self.groups, **options,
                                 visual_focus_pct=DEFAULT_FOCUS_PCT[ticker],
                                 visual_focus_enabled=False)
                arrays = lambda s: [ln for ln in s.splitlines() if
                                    ln.startswith("var array<float>")]
                self.assertEqual(arrays(full), arrays(focused))
                self.assertEqual(arrays(full), arrays(disabled))
                self.assertEqual(self.groups, original)
                self.assertIn(FOCUS_EXPORT_MARKER, focused)
                self.assertIn("· FOCUS v2", focused.splitlines()[1])
                verify_focus_export(focused)
                verify_focus_export(disabled)
                with self.assertRaises(ValueError):
                    verify_focus_export(full)
                self.assertIn("gammaFocusEnabled = input.bool(true", focused)
                self.assertIn("gammaFocusEnabled = input.bool(false", disabled)
                self.assertIn("renderProfile(focusMainLevels, focusMainValues,", focused)
                self.assertIn("renderProfile(focusWeeklyLevels, focusWeeklyValues,", focused)
                self.assertIn("drawOdteTopProjections(focusTopCalls, focusTopPuts)", focused)
                self.assertIn("not gammaFocusEnabled or na(close)", focused)
                self.assertNotIn("gammaFocusEnabled", full)
                if options.get("future_mode"):
                    self.assertLess(focused.index("array.push(plotMainLevels, level *"),
                                    focused.index("gammaFocusProfile(plotMainLevels, mainValues"))

    def test_download_and_copy_are_identical_and_old_exports_blocked(self):
        from mercati.pine_ui import render_pine_controls
        full = _pine("DJX", self.groups, future_mode=True, future_basis=400)
        focused = _pine("DJX", self.groups, future_mode=True, future_basis=400,
                        visual_focus_pct=2.5)
        with patch("mercati.pine_ui.st") as st, patch(
                "mercati.pine_ui.prepare_pine_with_csv_gex", side_effect=lambda code, *a, **k: code + "\n// GEX append"):
            st.columns.return_value = (MagicMock(), MagicMock())
            render_pine_controls("YM", focused, "DJX_YM_NET_GAMMA_FOCUS_v2.pine",
                                 "djx_focus_v2", source_ticker="DJX", expect_focus=True)
            sent = st.download_button.call_args.kwargs["data"]
            copied = st.code.call_args.args[0]
            self.assertEqual(sent, copied)
            self.assertIn(FOCUS_EXPORT_MARKER, sent)
            self.assertIn("gammaFocusPct = input.float(2.5", sent)
            self.assertTrue(sent.endswith("// GEX append"))
            self.assertIn("FOCUS v2", st.download_button.call_args.args[0])
            st.download_button.reset_mock()
            st.code.reset_mock()
            with self.assertRaises(ValueError):
                render_pine_controls("YM", full, "old.pine", "djx_focus_v2",
                                     source_ticker="DJX", expect_focus=True)
            st.download_button.assert_not_called()
            st.code.assert_not_called()

    def test_other_markets_unaffected_and_main_only(self):
        for ticker in ("RUT", "USO", "AAPL"):
            self.assertNotIn("gammaFocus", _pine(ticker, self.groups))
            with self.assertRaises(ValueError):
                _pine(ticker, self.groups, visual_focus_pct=2)
        main = {"Principale": self.groups["0DTE"]}
        pine = _pine("GLD", main, visual_focus_pct=2)
        self.assertIn("showTop3Odte = false", pine)
        self.assertIn("gammaFocusProfile(mainLevels, mainValues", pine)


if __name__ == "__main__":
    unittest.main()
