"""Pine GEX CSV: link fonte, controlli qualità e isolamento matematico."""
import copy
import unittest

from csv_gex_pine import (
    MODE_BY_LABEL, validate_result, append_csv_gex,
)

SHA = "ab" * 32
BASE = (
    '//@version=6\n'
    'indicator("Serafini NET GAMMA", overlay=true, max_lines_count=500)\n'
    'validTicker = syminfo.type == "futures" and syminfo.root == "ES"\n'
    'var array<float> netGammaOriginal = array.from(10.0, -20.0)\n'
)


def fixture(*, only="both", flip=True):
    a = {
        "mode": "0DTE", "expiry": "2026-11-20", "status": "DIAGNOSTICO",
        "quality_certified": False, "call_wall": 102.25,
        "put_wall": 97.5, "flip": 100.5 if flip else None,
        "regime": "positive",
    }
    b = {
        "mode": "Weekly", "expiry": "2026-11-27", "status": "DIAGNOSTICO",
        "quality_certified": False, "call_wall": 110.0,
        "put_wall": 90.0, "flip": 99.0, "regime": "negative",
    }
    if only == "0DTE":
        b.update(status="INSUFFICIENTE", call_wall=None, put_wall=None, flip=None)
    if only == "none":
        a.update(status="INSUFFICIENTE", call_wall=None, put_wall=None, flip=None)
        b.update(status="INSUFFICIENTE", call_wall=None, put_wall=None, flip=None)
    report = {
        "sha256": SHA, "symbol": "SPX", "source": "CBOE_CSV_MANUAL_USER_EXPORT",
        "quality_certified": False, "timestamp_rome": "20/11/2026 16:45:00",
        "reports": {"0DTE": a, "Weekly": b},
    }
    saved = ((SHA, "SPX", "decimal"), report)
    return saved, {"sha256": SHA, "symbol": "SPX"}


class GexCSVExportTests(unittest.TestCase):
    def test_match_and_both_expiries(self):
        saved, source = fixture()
        report, allowed = validate_result(saved, source, "decimal")
        self.assertEqual(set(allowed), {"0DTE", "Weekly"})
        result = append_csv_gex(BASE, report, allowed)
        self.assertTrue(result.startswith(BASE))
        self.assertIn("var array<float> netGammaOriginal = array.from(10.0, -20.0)", result)
        self.assertIn("float _csvGex0Call = 102.25", result)
        self.assertIn("float _csvGexWPut = 90.00", result)
        self.assertIn('input.bool(false, "Mostra GEX 0DTE"', result)
        self.assertIn('input.bool(false, "Mostra GEX Weekly"', result)
        self.assertIn('if validTicker', result)
        self.assertIn(SHA[:16], result)
        self.assertIn("non livelli operativi certificati", result)

    def test_coincident_walls_both_expiries_single_combined_label(self):
        saved, source = fixture()
        report, allowed = validate_result(saved, source, "decimal")
        for group in allowed.values():
            group["put_wall"] = group["call_wall"]
        output = append_csv_gex(BASE, report, allowed, price_shift=12.0)
        self.assertIn('"0DTE GEX Call + Put Wall "', output)
        self.assertIn('"Weekly GEX Call + Put Wall "', output)
        self.assertNotIn('"0DTE GEX Put Wall "', output)
        self.assertNotIn('"Weekly GEX Call Wall "', output)
        self.assertEqual(output.count("label.new(chart.left_visible_bar_time"), 4)
        self.assertEqual(output.count("line gl = line.new("), 4)
        self.assertIn("color.rgb(56,189,248)", output)
        self.assertIn("float _csvGex0Call = 114.25", output)
        self.assertIn("float _csvGex0Put = 114.25", output)

    def test_coincident_projected_prices_and_missing_wall(self):
        saved, source = fixture(only="0DTE")
        report, allowed = validate_result(saved, source, "decimal")
        group = allowed["0DTE"]
        group.update(call_wall=102.251, put_wall=102.252)
        output = append_csv_gex(BASE, report, allowed)
        self.assertIn('"0DTE GEX Call + Put Wall "', output)
        self.assertEqual(output.count("line gl = line.new("), 2)
        group["put_wall"] = None
        output = append_csv_gex(BASE, report, allowed)
        self.assertIn('"0DTE GEX Call Wall "', output)
        self.assertNotIn("Call + Put Wall", output)

    def test_basis_es_nq_rty_and_djx(self):
        saved, source = fixture(only="0DTE")
        report, allowed = validate_result(saved, source, "decimal")
        projected = append_csv_gex(BASE, report, allowed, price_factor=100.0, price_shift=40.0)
        self.assertIn("float _csvGex0Call = 10265.00", projected)
        self.assertIn("float _csvGex0Put = 9790.00", projected)
        self.assertNotIn("float _csvGexWCall", projected)
        self.assertIn("Weekly: qualità insufficiente", projected)

    def test_ratio_gld_uso(self):
        saved, source = fixture(only="0DTE")
        report, allowed = validate_result(saved, source, "decimal")
        projected = append_csv_gex(BASE, report, allowed, price_factor=10.0)
        self.assertIn("float _csvGex0Call = 1022.50", projected)

    def test_no_gamma_flip_means_no_line(self):
        saved, source = fixture(only="0DTE", flip=False)
        report, allowed = validate_result(saved, source, "decimal")
        output = append_csv_gex(BASE, report, allowed)
        self.assertIn("float _csvGex0Flip = na", output)
        self.assertNotIn('label lb = label.new(chart.left_visible_bar_time, _csvGex0Flip', output)

    def test_mismatched_source_mode_symbol_all_rejected(self):
        saved, source = fixture()
        for modified in (
            {"sha256": "cd" * 32, "symbol": "SPX"},
            {"sha256": SHA, "symbol": "NDX"},
        ):
            with self.assertRaises(ValueError):
                validate_result(saved, modified, "decimal")
        with self.assertRaises(ValueError):
            validate_result(saved, source, "percent")
        with self.assertRaises(ValueError):
            validate_result(None, source, "decimal")
        self.assertEqual(MODE_BY_LABEL["IV decimale · 0,20 = 20%"], "decimal")

    def test_no_levels_when_all_insufficient(self):
        saved, source = fixture(only="none")
        with self.assertRaisesRegex(ValueError, "qualità diagnostica"):
            validate_result(saved, source, "decimal")

    def test_wrong_quality_or_source_rejected(self):
        saved, source = fixture()
        for key, value in (("quality_certified", True), ("source", "ALPACA"),
                           ("symbol", "NDX")):
            changed = copy.deepcopy(saved)
            changed[1][key] = value
            with self.assertRaises(ValueError):
                validate_result(changed, source, "decimal")
        report, allowed = validate_result(saved, source, "decimal")
        allowed["0DTE"]["quality_certified"] = True
        with self.assertRaisesRegex(ValueError, "Qualità"):
            append_csv_gex(BASE, report, allowed)

    def test_reject_duplicate_or_forged_price_and_no_guard(self):
        saved, source = fixture()
        report, allowed = validate_result(saved, source, "decimal")
        result = append_csv_gex(BASE, report, allowed)
        with self.assertRaisesRegex(ValueError, "già"):
            append_csv_gex(result, report, allowed)
        with self.assertRaises(ValueError):
            append_csv_gex(BASE, report, allowed, price_factor=0)
        with self.assertRaises(ValueError):
            append_csv_gex(BASE, report, allowed, price_shift=float("nan"))
        with self.assertRaises(ValueError):
            append_csv_gex('//@version=6\nindicator("Bad")', report, allowed)

    def test_gex_labels_left_and_exact_es_price_no_tick_rounding(self):
        saved, source = fixture()
        report, allowed = validate_result(saved, source, "decimal")
        allowed["0DTE"]["flip"] = 7092.46
        output = append_csv_gex(BASE, report, allowed, price_shift=17.0)
        # 7092.46 + 17 = 7109.46; TradingView format.mintick
        # would incorrectly display 7109.50 on ES/MES.
        self.assertIn("float _csvGex0Flip = 7109.46", output)
        self.assertIn('str.tostring(_csvGex0Flip, "#.00")', output)
        self.assertNotIn("format.mintick", output)
        self.assertEqual(output.count("label.new(chart.left_visible_bar_time"), 6)
        self.assertIn("xloc=xloc.bar_time, yloc=yloc.price", output)
        self.assertIn("style=label.style_label_left", output)
        self.assertIn("extend=extend.both", output)
        self.assertIn("size=size.normal", output)
        self.assertIn("color=color.new(color.black, 25)", output)
        self.assertNotIn('input.bool(true, "Mostra GEX', output)

    def test_legacy_edge_group_omitted_when_no_edge_data(self):
        from pine_gex_overlay import append_gex_overlays
        self.assertEqual(append_gex_overlays(BASE, None, 17.0), BASE)
        self.assertEqual(append_gex_overlays(BASE, {}, 17.0), BASE)
        self.assertEqual(
            append_gex_overlays(BASE, {
                "call_wall_spx": None, "put_wall_spx": None, "gamma_flip_spx": None,
            }, 17.0), BASE,
        )
        legacy = append_gex_overlays(BASE, {"call_wall_spx": 7000}, 17.0)
        self.assertIn("GEX Edge 0DTE", legacy)
        self.assertIn('showGexLevels = input.bool(false,', legacy)
        self.assertIn("float gexCallES = 7017.00000000", legacy)

    def test_source_cannot_insert_pine(self):
        saved, source = fixture()
        report, allowed = validate_result(saved, source, "decimal")
        report["timestamp_rome"] = '20/11/2026 16:45:00"\nplot(close)'
        with self.assertRaisesRegex(ValueError, "Timestamp"):
            append_csv_gex(BASE, report, allowed)


if __name__ == "__main__":
    unittest.main()
