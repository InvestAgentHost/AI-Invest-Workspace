"""tools/audit_match.py: the false matches seen in the first real run (MLM, Dec 2026) stay fixed,
and the ordinary cases still work."""
import csv
import json
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import audit_match as am  # noqa: E402


def grid_rows(*cells):
    """cells: (sheet, row, label, section, row_type, period, value)"""
    out = []
    for c in cells:
        g = dict(zip(("sheet", "row", "label", "section", "row_type", "period", "value"), map(str, c)))
        v = g["value"]
        g["num"] = float(v) if v not in ("",) else None
        g["text"] = g["label"] + " " + g["section"]
        out.append(g)
    return out


def rec(caption, value, printed, period="3Q26", unit="USD millions", kind="actual", **kw):
    r = {"doc_id": "d", "locator": "p1", "caption": caption, "scope": "company", "period": period,
         "value": value, "value_printed": printed, "unit": unit, "kind": kind}
    r.update(kw)
    return r


def one(record, grid):
    out = am.classify([record], grid)
    return next(c for c in am.CLASSES if out[c])


class LessonCases(unittest.TestCase):
    def test_printed_dash_is_nil(self):
        g = grid_rows(("IS", 50, "Net earnings attributable to noncontrolling interests", "", "input", "3Q26", 0))
        self.assertEqual(one(rec("Consolidated net earnings", 0, "—"), g), "NIL")

    def test_word_number_is_nil(self):
        g = grid_rows(("Seg", 5, "Reportable segments", "", "input", "3Q26", 2))
        self.assertEqual(one(rec("Building Materials includes two reportable segments", 2, "two"), g), "NIL")

    def test_round_number_without_label_support_is_weak(self):
        g = grid_rows(("PL", 9, "Ready mixed concrete revenues", "", "input", "3Q26", 500))
        self.assertEqual(one(rec("approximately 500 quarries", 500, "approximately 500", unit="count"), g), "WEAK")

    def test_percentage_does_not_match_eps(self):
        g = grid_rows(("IS", 60, "Basic EPS - continuing operations", "", "input", "3Q26", 6.0))
        self.assertNotIn(one(rec("Organic aggregates volume growth", 6.0, "6.0%", unit="%"), g), ("MATCHED", "WEAK"))

    def test_per_share_figure_not_rescaled(self):
        g = grid_rows(("IS", 70, "Interest expense", "", "input", "3Q26", 70))
        self.assertNotIn(one(rec("Adjustment per diluted share", 0.07, "0.07", unit="USD per share"), g),
                         ("MATCHED", "WEAK"))

    def test_small_value_needs_label_support(self):
        g = grid_rows(("BS", 30, "Accrued interest", "", "input", "3Q26", 9))
        self.assertEqual(one(rec("Restructuring charges", 9, "$9 million"), g), "WEAK")

    def test_no_character_level_similarity(self):
        self.assertEqual(am.sim("charge", "change"), 0.0)

    def test_one_word_label_does_not_take_every_caption(self):
        g = grid_rows(("BS", 26, "Total assets", "", "input", "3Q26", 20000))
        self.assertNotEqual(one(rec("Intangible assets, net", 14912, "14,912"), g), "MISMATCH")

    def test_total_dividends_with_per_share_words_in_caption_keep_scales(self):
        g = grid_rows(("CF", 90, "Dividends paid", "", "input", "3Q26", 60000))
        self.assertIn(one(rec("Dividends declared ($0.84 per common share)", 60, "(60)", unit="USD millions"), g),
                      ("MATCHED", "WEAK"))


class OrdinaryCases(unittest.TestCase):
    def test_exact_value_with_label_matches(self):
        g = grid_rows(("BS", 43, "Current maturities of long-term debt", "", "input", "4Q25", 30))
        self.assertEqual(one(rec("Current maturities of long-term debt | December 31, 2025", 30, "30",
                                 period="2025-12-31"), g), "MATCHED")

    def test_scale_thousands_to_millions(self):
        g = grid_rows(("IS", 17, "Products and services revenues", "", "input", "3Q26", 1849.2))
        self.assertEqual(one(rec("Products and services revenues", 1849200, "1,849,200", unit="USD thousands"), g),
                         "MATCHED")

    def test_fillable_and_mismatch(self):
        g = grid_rows(("PL", 300, "Aggregates quarries mines and yards", "", "input", "3Q26", ""))
        self.assertEqual(one(rec("Aggregates quarries, mines and yards", 412, "412", unit="count"), g), "FILLABLE")
        g = grid_rows(("BS", 45, "Other current liabilities", "", "input", "4Q25", 212))
        self.assertEqual(one(rec("Other current liabilities", 179, "179", period="2025-12-31"), g), "MISMATCH")

    def test_out_of_grid_and_not_actual(self):
        g = grid_rows(("IS", 17, "Revenues", "", "input", "3Q26", 100))
        self.assertEqual(one(rec("Revenues", 300, "300", period="9M26"), g), "OUT_OF_GRID")
        self.assertEqual(one(rec("Revenues", 300, "300", period="2026-09-30", period_length="9M"), g), "OUT_OF_GRID")
        self.assertEqual(one(rec("Revenues guidance", 7000, "7,000", period="FY2026", kind="guidance"), g),
                         "NOT_ACTUAL")


class Periods(unittest.TestCase):
    def test_calendar_year(self):
        self.assertEqual(am.period_cols({"period": "2026-09-30"}), ["3Q26"])
        self.assertEqual(am.period_cols({"period": "2025-12-31"}), ["4Q25", "FY2025"])
        self.assertEqual(am.period_cols({"period": "Dec-2025"}), ["4Q25", "FY2025"])
        self.assertEqual(am.period_cols({"period": "Q3 2026"}), ["3Q26"])
        self.assertEqual(am.period_cols({"period": "FY25"}), ["FY2025"])

    def test_lengths(self):
        self.assertEqual(am.period_cols({"period": "2025-12-31", "period_length": "12M"}), ["FY2025"])
        self.assertEqual(am.period_cols({"period": "2025-12-31", "period_length": "3M"}), ["4Q25"])
        self.assertEqual(am.period_cols({"period": "2026-06-30", "period_length": "6M"}), [])

    def test_september_fiscal_year(self):
        self.assertEqual(am.period_cols({"period": "2026-09-30"}, fy_end=9), ["4Q26", "FY2026"])
        self.assertEqual(am.period_cols({"period": "2026-12-31"}, fy_end=9), ["1Q27"])


class EndToEnd(unittest.TestCase):
    def test_run_writes_files_and_short_summary(self):
        with tempfile.TemporaryDirectory() as t:
            aud = Path(t)
            (aud / "extract").mkdir()
            with open(aud / "grid.csv", "w", newline="") as f:
                w = csv.writer(f)
                w.writerow(["sheet", "row", "label", "section", "row_type", "period", "value", "comment"])
                w.writerow(["IS", 17, "Revenues", "1. INCOME STATEMENT", "input", "3Q26", 1849.2, ""])
                # section words lower the label similarity (MLM found 0 FILLABLE for this reason); a row
                # without them must still come out FILLABLE
                w.writerow(["IS", 18, "Freight revenues", "", "input", "3Q26", "", ""])
            recs = [rec("Revenues", 1849.2, "1,849.2"), rec("Freight revenues", 120, "120")]
            (aud / "extract" / "x1.jsonl").write_text("".join(json.dumps(r) + "\n" for r in recs))
            out, text = am.run(str(aud), new_periods=["3Q26"])
            self.assertEqual(len(out["MATCHED"]), 1)
            self.assertEqual(len(out["FILLABLE"]), 1)
            self.assertIn("FILLABLE: 1", text)
            self.assertLessEqual(text.count("\n"), 16)
            self.assertTrue((aud / "sample_check.md").exists())
            self.assertEqual((aud / "blank_no_source.jsonl").read_text(), "")


class SeriesCases(unittest.TestCase):
    """A caption with several periods settles its own weak matches."""
    PS = ("FY2021", "FY2022", "FY2023", "FY2024")

    def settle(self, grid, values, caption="Quarries in Ohio"):
        recs = [rec(caption, v, str(v), period=p, unit="count") for p, v in zip(self.PS, values)]
        return am.by_series(am.classify(recs, grid))

    def test_same_row_in_every_period_is_matched(self):
        g = grid_rows(*[("Ops", 5, "Sites, Midwest", "", "input", p, v) for p, v in zip(self.PS, (12, 14, 17, 19))])
        self.assertEqual(len(self.settle(g, (12, 14, 17, 19))["MATCHED"]), 4)

    def test_another_row_each_time_is_chance(self):
        g = grid_rows(*[("Ops", 5 + i, "Row %d" % i, "", "input", p, v) for i, (p, v) in enumerate(zip(self.PS, (12, 14, 17, 19)))])
        out = self.settle(g, (12, 14, 17, 19))
        self.assertEqual((len(out["UNMODELED"]), len(out["WEAK"])), (4, 0))
        self.assertIn("by chance", out["UNMODELED"][0]["_nearest"])

    def test_one_repeated_small_number_stays_with_the_agent(self):
        g = grid_rows(*[("Ops", 5, "Row", "", "input", p, 2) for p in self.PS])
        self.assertEqual(len(self.settle(g, (2, 2, 2, 2))["WEAK"]), 4)

    def test_records_leave_no_helper_field(self):
        g = grid_rows(*[("Ops", 5, "Row", "", "input", p, 2) for p in self.PS])
        self.assertFalse(any("_hits" in r for rs in self.settle(g, (2, 2, 2, 2)).values() for r in rs))


class LiveRunCases(unittest.TestCase):
    """Rows the first live audit lost (MLM, Dec 2026)."""

    def test_every_number_of_a_sentence_reaches_triage(self):
        with tempfile.TemporaryDirectory() as d:
            words = "shipments were 76% by truck, 20% by rail and 4% by water"
            am.triage_parts(d, {"k": [rec(words, v, "%d%%" % v, period="FY2016", unit="%") for v in (76, 20, 4)]}, {}, 100)
            self.assertIn("FY2016: 76% / 20% / 4%", (Path(d) / "triage/part_01.md").read_text())
            self.assertEqual(len(json.loads((Path(d) / "triage_items.json").read_text())["u0001"]["found"]), 3)

    def test_a_figure_for_several_years_reaches_the_agent(self):
        """MLM: "2015-2019" infrastructure share, a five-year average, was set aside as a period without a column."""
        grid = grid_rows(("Ops", 5, "Infrastructure share of shipments", "END USE", "input", "FY2019", 41), ("Ops", 6, "Fourth quarter share of revenues", "", "input", "FY2019", ""))
        r = rec("Infrastructure share of shipments", 41.0, "41%", period="2015-2019", unit="%")
        self.assertEqual(one(r, grid), "UNMODELED")                 # the one-year row that happens to hold 41 is another measure
        self.assertIn("5 years together, 2015-2019", r["caption"])
        grid += grid_rows(("Ops", 7, "Infrastructure share of shipments, five-year average", "END USE", "input", "FY2019", 41))
        self.assertEqual(one(rec("Infrastructure share of shipments", 41.0, "41%", period="FY2015-FY2019", unit="%"), grid), "MATCHED")
        self.assertEqual(am.period_cols({"period": "2025-09"}), [])
        self.assertEqual(am.period_cols({"period": "2024-2025"}), ["FY2025"])

    def test_a_bound_is_a_figure(self):
        g = grid_rows(("PL", 9, "Ready mixed concrete revenues", "", "input", "FY2016", 500))
        self.assertEqual(one(rec("Net sales by state, New York", None, "<1%", period="FY2016", unit="%"), g), "UNMODELED")


if __name__ == "__main__":
    unittest.main()
