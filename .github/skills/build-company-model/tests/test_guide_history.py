#!/usr/bin/env python3
"""Tests for scripts/guide_history.py (run: python3 -m unittest tests/test_guide_history.py -v)."""
import copy
import io
import json
import re
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stdout

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "scripts"))
import guide_history as gh  # noqa: E402

FIXTURE = os.path.join(HERE, "fixtures", "guide_isrg")


def rec(gid="g1", kind="range", low=10.0, high=12.0, point=None, status="initial", date="2025-01-23",
        unit="% growth", metric="revenue_growth", basis="GAAP", fy="FY2025", quote="We expect growth of 10% to 12%.",
        **extra):
    r = {"guide_id": gid, "metric": metric, "metric_label": "revenue growth", "fiscal_year": fy, "unit": unit,
         "basis": basis, "kind": kind, "low": low, "high": high, "point": point, "quote": quote, "date": date,
         "event": "4Q24 release", "source": {"doc_id": "8-K 2025-01-23 EX-99.1", "locator": "Outlook, p. 2"}}
    if kind != "actual":
        r["status_as_filed"] = status
    r.update(extra)
    return r


def actual(value, gid="a1", date="2026-01-22", **kw):
    return rec(gid=gid, kind="actual", low=None, high=None, point=value, date=date, status=None, **kw)


def errors_of(records):
    return gh.validate(records)[0]


def labels(guides, **kw):
    return [c["label"] for c in gh.classify_series(sorted(guides, key=gh.sort_key), **kw)]


class SchemaRefusals(unittest.TestCase):
    def assertRefused(self, records, fragment):
        errs = errors_of(records)
        self.assertTrue(any(fragment in e for e in errs), f"expected '{fragment}' in {errs}")

    def test_valid_record_passes(self):
        self.assertEqual(errors_of([rec()]), [])

    def test_missing_source(self):
        r = rec()
        del r["source"]
        self.assertRefused([r], "missing required field(s) ['source']")

    def test_source_without_locator(self):
        self.assertRefused([rec(source={"doc_id": "8-K"})], "needs a non-empty locator")

    def test_source_unknown_key(self):
        self.assertRefused([rec(source={"doc_id": "8-K", "locator": "p1", "page": 2})], "unknown keys ['page']")

    def test_low_above_high(self):
        self.assertRefused([rec(low=12, high=10)], "low 12 is above high 10")

    def test_low_equals_high(self):
        self.assertRefused([rec(low=10, high=10)], "record it as a point guide")

    def test_range_written_as_text(self):
        self.assertRefused([rec(low="10%", high=12)], "low is written as text ('10%')")
        self.assertRefused([rec(kind="point", low=None, high=None, point="8,000", unit="USD m",
                                metric="revenue")], "point is written as text")

    def test_bool_is_not_a_number(self):
        self.assertRefused([rec(low=True)], "low must be a number or null")

    def test_kind_shapes(self):
        self.assertRefused([rec(high=None)], "a range guide needs ['high']")
        self.assertRefused([rec(kind="point", point=11)], "a point guide takes no ['high', 'low']")
        self.assertRefused([rec(kind="floor", low=10, high=12)], "a floor guide takes no ['high']")
        self.assertRefused([rec(kind="ceiling", low=None, high=None)], "a ceiling guide needs ['high']")
        self.assertRefused([rec(kind="qualitative", low=10, high=None)], "a qualitative guide takes no ['low']")

    def test_withdrawn_takes_no_numbers(self):
        self.assertRefused([rec(status="withdrawn")], "withdrawn guide is recorded as kind 'qualitative'")

    def test_actual_shape(self):
        self.assertRefused([rec(kind="actual", point=None, status=None)], "puts the reported value in point")
        a = actual(11)
        a["status_as_filed"] = "update"
        self.assertRefused([a], "takes no status_as_filed")

    def test_unit_basis_kind_status_values(self):
        self.assertRefused([rec(unit="percent")], "unit 'percent' is not allowed")
        self.assertRefused([rec(basis="adjusted")], "basis 'adjusted' must be one of")
        self.assertRefused([rec(kind="band")], "kind 'band' must be one of")
        self.assertRefused([rec(status="raised")], "status_as_filed must be one of")
        self.assertEqual(errors_of([rec(unit="EUR m", metric="revenue", low=900, high=950)]), [])
        self.assertEqual(errors_of([rec(unit="JPY per share", metric="eps_gaap", kind="point", low=None,
                                        high=None, point=120)]), [])

    def test_metric_and_fiscal_year_format(self):
        self.assertRefused([rec(metric="Gross Margin")], "must be lower_snake_case")
        self.assertRefused([rec(fy="2025")], "must be the model's annual label")

    def test_unknown_field(self):
        self.assertRefused([rec(Low=10)], "unknown field(s) ['Low']")

    def test_quote_too_long(self):
        self.assertRefused([rec(quote=" ".join(["word"] * 26))], "quote has 26 words")

    def test_bad_and_implausible_dates(self):
        self.assertRefused([rec(date="2025-02-30")], "must be a real date")
        self.assertRefused([rec(date="23/01/2025")], "must be a real date")
        self.assertRefused([rec(date="2029-01-01")], "implausible for FY2025")

    def test_duplicate_guide_id(self):
        self.assertRefused([rec(), rec(date="2025-04-22", status="update")], "duplicate guide_id")

    def test_unit_mismatch_within_series(self):
        self.assertRefused([rec(), rec(gid="g2", date="2025-04-22", status="update", unit="%")], "unit mismatch")

    def test_unit_mismatch_across_years_of_one_metric(self):
        self.assertRefused([rec(), rec(gid="g2", fy="FY2026", date="2026-01-22", unit="USD m", low=900,
                                       high=950)], "a level and a growth rate need two keys")

    def test_same_date_without_seq_is_ambiguous(self):
        self.assertRefused([rec(), rec(gid="g2", status="update", low=11, high=12)], "with no distinct seq")

    def test_same_date_with_distinct_seq_is_ordered(self):
        recs = [rec(seq=1), rec(gid="g2", status="update", low=11, high=12, seq=2)]
        self.assertEqual(errors_of(recs), [])
        self.assertEqual(labels(recs), ["initiated", "raise + narrowed"])

    def test_same_date_same_seq_refused(self):
        self.assertRefused([rec(seq=1), rec(gid="g2", status="update", seq=1)], "with no distinct seq")

    def test_guide_after_actual_refused(self):
        self.assertRefused([rec(date="2026-02-01"), actual(11)], "is after the actual")

    def test_two_actuals_refused(self):
        self.assertRefused([rec(), actual(11), actual(11.2, gid="a2")], "2 actual records")

    def test_also_in_sources_checked(self):
        self.assertRefused([rec(also_in=[{"doc_id": "call"}])], "also_in[0] needs a non-empty locator")
        self.assertEqual(errors_of([rec(also_in=[{"doc_id": "4Q24 call", "locator": "CFO remarks"}])]), [])

    def test_fraction_warning_for_percent_level(self):
        errs, warns = gh.validate([rec(unit="%", metric="gross_margin", low=0.67, high=0.68)])
        self.assertEqual(errs, [])
        self.assertTrue(any("looks like a fraction" in w for w in warns))

    def test_bad_json_line_and_empty_folder(self):
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, "guidance"))
            records, errs = gh.load_records(d)
            self.assertTrue(any("no .jsonl files" in e for e in errs))
            with open(os.path.join(d, "guidance", "a.jsonl"), "w") as f:
                f.write(json.dumps(rec()) + "\n{not json\n[1,2]\n")
            records, errs = gh.load_records(d)
            self.assertEqual(len(records), 1)
            self.assertTrue(any("a.jsonl:2: not valid JSON" in e for e in errs))
            self.assertTrue(any("a.jsonl:3: each line must be one JSON object" in e for e in errs))


class Classification(unittest.TestCase):
    def path(self, *ranges, unit="% growth", **kw):
        out = []
        for i, spec in enumerate(ranges):
            kind, a, b = spec if len(spec) == 3 else ("range",) + tuple(spec)
            r = rec(gid=f"g{i}", kind=kind, status="initial" if i == 0 else "update", unit=unit,
                    date=f"2025-{i + 1:02d}-15", low=None, high=None, point=None)
            if kind == "range":
                r["low"], r["high"] = a, b
            elif kind == "point":
                r["point"] = a
            elif kind == "floor":
                r["low"] = a
            elif kind == "ceiling":
                r["high"] = a
            out.append(r)
        return labels(out, **kw)

    def test_initiated_raise_cut_hold(self):
        self.assertEqual(self.path((10, 12), (11, 13), (11, 13), (10, 12)),
                         ["initiated", "raise", "hold", "cut"])

    def test_narrowed_and_widened(self):
        self.assertEqual(self.path((10, 14), (11, 13), (10, 14)), ["initiated", "narrowed", "widened"])

    def test_combined_moves(self):
        self.assertEqual(self.path((10, 14), (12, 14)), ["initiated", "raise + narrowed"])
        self.assertEqual(self.path((10, 12), (10, 16)), ["initiated", "raise + widened"])
        self.assertEqual(self.path((10, 14), (10, 12)), ["initiated", "cut + narrowed"])
        self.assertEqual(self.path((10, 12), (6, 12)), ["initiated", "cut + widened"])

    def test_isrg_fy2025_real_paths(self):
        # FocusAlpha get_guidance rows quoting ISRG's 2025 releases (SEC EX-99.1 / EX-99).
        self.assertEqual(self.path((13, 16), (15, 17), (15.5, 17), (17, 17.5)),
                         ["initiated", "raise + narrowed", "raise + narrowed", "raise + narrowed"])
        self.assertEqual(self.path((67, 68), (65, 66.5), (66, 67), (67, 67.5), unit="%"),
                         ["initiated", "cut + widened", "raise + narrowed", "raise + narrowed"])
        self.assertEqual(self.path((13, 15), (13.5, 15.5), (13.5, 15.5), (14, 15)),
                         ["initiated", "raise", "hold", "narrowed"])

    def test_point_and_range_transitions(self):
        self.assertEqual(self.path(("range", 10, 12), ("point", 11, None)), ["initiated", "narrowed"])
        self.assertEqual(self.path(("point", 11, None), ("range", 10, 12)), ["initiated", "widened"])
        self.assertEqual(self.path(("point", 11, None), ("point", 12, None)), ["initiated", "raise"])

    def test_percent_tolerance_edges(self):
        self.assertEqual(self.path((10, 12), (10.04, 12.04)), ["initiated", "hold"])
        self.assertEqual(self.path((10, 12), (10.06, 12.06)), ["initiated", "raise"])
        self.assertEqual(self.path((10, 12), (10.06, 12.06), pct_tol=0.1), ["initiated", "hold"])

    def test_relative_tolerance_for_currency(self):
        self.assertEqual(self.path((7900, 8100), (7907, 8107), unit="USD m"), ["initiated", "hold"])
        self.assertEqual(self.path((7900, 8100), (7909, 8109), unit="USD m"), ["initiated", "raise"])
        self.assertEqual(self.path((7900, 8100), (7909, 8109), unit="USD m", rel_tol=0.002),
                         ["initiated", "hold"])

    def test_billions_join_millions_series(self):
        a = rec(gid="a", metric="revenue", unit="USD bn", low=8.0, high=8.2, quote="Revenue of $8.0 to $8.2 billion.")
        b = rec(gid="b", metric="revenue", unit="USD m", low=8100, high=8300, status="update", date="2025-04-22")
        self.assertEqual(errors_of([a, b]), [])
        self.assertEqual(labels([gh.normalized(a), gh.normalized(b)]), ["initiated", "raise"])
        s = gh.build_series([a, b])["revenue|company|GAAP|FY2025"]
        self.assertEqual((s["unit"], s["guides"][0]["low"]), ("USD m", 8000.0))
        sheet = gh.guide_history_sheet([a, b], {}, "X")
        comments = [c.get("comment") for row in sheet["table"] for c in row if isinstance(c, dict)]
        self.assertIn("Company stated USD bn; shown x 1000 in USD m", comments)

    def test_bps_tolerance(self):
        self.assertEqual(self.path(("point", 50, None), ("point", 54, None), unit="bps"), ["initiated", "hold"])
        self.assertEqual(self.path(("point", 50, None), ("point", 60, None), unit="bps"), ["initiated", "raise"])

    def test_floor_and_ceiling_compare_bound(self):
        self.assertEqual(self.path(("floor", 10, None), ("floor", 11, None), ("floor", 11, None),
                                   ("floor", 9, None)),
                         ["initiated", "raise (lower bound +1 pts)", "hold", "cut (lower bound -2 pts)"])
        self.assertEqual(self.path(("ceiling", 500, None), ("ceiling", 520, None), unit="USD m"),
                         ["initiated", "raise (upper bound +20)"])

    def test_form_changes(self):
        self.assertEqual(self.path(("floor", 10, None), ("range", 10, 12)),
                         ["initiated", "hold (form: floor -> range)"])
        self.assertEqual(self.path(("floor", 10, None), ("range", 11, 13)),
                         ["initiated", "raise (lower bound +1 pts) (form: floor -> range)"])
        self.assertEqual(self.path(("range", 10, 12), ("ceiling", 12, None)),
                         ["initiated", "hold (form: range -> ceiling)"])
        self.assertEqual(self.path(("floor", 10, None), ("ceiling", 12, None)),
                         ["initiated", "form changed (floor -> ceiling)"])

    def test_withdrawn_and_reinstated(self):
        g = [rec(gid="a", date="2020-01-23", fy="FY2020", low=13, high=16),
             rec(gid="b", date="2020-04-21", fy="FY2020", kind="qualitative", low=None, high=None,
                 status="withdrawn", quote="We are withdrawing our 2020 guidance."),
             rec(gid="c", date="2020-10-20", fy="FY2020", low=10, high=12, status="update")]
        self.assertEqual(labels(g), ["initiated", "withdrawn", "reinstated (cut + narrowed vs last guide before "
                                                                "withdrawal)"])

    def test_qualitative_cases(self):
        q1 = rec(gid="q1", kind="qualitative", low=None, high=None, quote="We expect modest growth.")
        q2 = rec(gid="q2", kind="qualitative", low=None, high=None, status="update", date="2025-04-22",
                 quote="We expect  modest growth.")
        q3 = rec(gid="q3", kind="qualitative", low=None, high=None, status="update", date="2025-07-22",
                 quote="We now expect growth toward the high end.")
        n4 = rec(gid="n4", status="update", date="2025-10-21")
        self.assertEqual(labels([q1, q2, q3, n4]),
                         ["initiated (qualitative)", "hold (qualitative)", "wording only", "quantified"])

    def test_qualitative_after_numeric(self):
        n = rec(gid="n")
        r = rec(gid="r", kind="qualitative", low=None, high=None, status="reaffirmed", date="2025-04-22",
                quote="We reaffirm our full-year outlook.")
        w = rec(gid="w", kind="qualitative", low=None, high=None, status="update", date="2025-07-22",
                quote="We now expect to be closer to the midpoint.")
        n2 = rec(gid="n2", status="update", date="2025-10-21", low=11, high=12)
        cls = gh.classify_series([n, r, w, n2])
        self.assertEqual([c["label"] for c in cls],
                         ["initiated", "hold (reaffirmed, numbers not restated)",
                          "wording only", "raise + narrowed"])
        self.assertEqual(cls[3]["compared_to"], 0)   # compared with the last numeric guide

    def test_status_flags(self):
        cls = gh.classify_series([rec(gid="a"), rec(gid="b", date="2025-04-22", status="reaffirmed", low=11,
                                                     high=13)])
        self.assertIn("filed as reaffirmed", cls[1]["flags"][0])
        cls = gh.classify_series([rec(gid="a", status="update")])
        self.assertIn("an earlier statement may be missing", cls[0]["flags"][0])
        cls = gh.classify_series([rec(gid="a"), rec(gid="b", date="2025-04-22", status="initial")])
        self.assertIn("filed as initial", cls[1]["flags"][0])
        cls = gh.classify_series([rec(gid="a"), rec(gid="b", date="2025-04-22", status="reaffirmed")])
        self.assertEqual(cls[1]["flags"], [])


class BeatMiss(unittest.TestCase):
    def test_range(self):
        g = rec()
        self.assertTrue(gh.assess(12.5, g, "% growth").startswith("above range"))
        self.assertTrue(gh.assess(11.0, g, "% growth").startswith("within range"))
        self.assertTrue(gh.assess(12.04, g, "% growth").startswith("within range"))   # tolerance at the edge
        self.assertTrue(gh.assess(9.0, g, "% growth").startswith("below range"))

    def test_point(self):
        g = rec(kind="point", low=None, high=None, point=2.50, unit="USD per share", metric="eps_gaap")
        self.assertEqual(gh.assess(2.502, g, "USD per share"), "in line")
        self.assertTrue(gh.assess(2.60, g, "USD per share").startswith("above (+0.10"))
        self.assertTrue(gh.assess(2.40, g, "USD per share").startswith("below (-0.10"))

    def test_floor_and_ceiling(self):
        f = rec(kind="floor", high=None)
        self.assertTrue(gh.assess(10.5, f, "% growth").startswith("met floor"))
        self.assertTrue(gh.assess(9.0, f, "% growth").startswith("below floor"))
        c = rec(kind="ceiling", low=None, high=500, unit="USD m", metric="capex")
        self.assertTrue(gh.assess(480, c, "USD m").startswith("within ceiling"))
        self.assertTrue(gh.assess(520, c, "USD m").startswith("above ceiling"))

    def test_qualitative_and_withdrawn(self):
        q = rec(kind="qualitative", low=None, high=None)
        self.assertEqual(gh.assess(11, q, "% growth"), "not measurable (qualitative guide)")
        w = rec(kind="qualitative", low=None, high=None, status="withdrawn")
        self.assertEqual(gh.assess(11, w, "% growth"), "guide withdrawn")

    def test_isrg_fy2025_vs_initial_and_final(self):
        records, errs = gh.load_records(FIXTURE)
        self.assertEqual(errs, [])
        s = gh.build_series(records)["procedure_growth|company|company-defined|FY2025"]
        j = gh.judge(s, gh.actual_from_record(s["actual"]))
        self.assertEqual(j["vs_initial"], "above range (+2 pts vs high)")
        self.assertEqual(j["vs_final"], "above range (+0.5 pts vs high)")

    def test_final_guide_withdrawn(self):
        s = gh.build_series([rec(gid="a"), rec(gid="b", kind="qualitative", low=None, high=None,
                                               status="withdrawn", date="2025-04-22"), actual(9)])
        j = gh.judge(s["revenue_growth|company|GAAP|FY2025"], gh.actual_from_record(
            s["revenue_growth|company|GAAP|FY2025"]["actual"]))
        self.assertEqual(j["vs_final"], "guide withdrawn")
        self.assertTrue(j["vs_initial"].startswith("below range"))

    def test_not_comparable_basis_and_unit(self):
        s = gh.build_series([rec(basis="non-GAAP", metric="eps_adjusted", unit="USD per share", kind="point",
                                 low=None, high=None, point=2.5)])
        series = s["eps_adjusted|company|non-GAAP|FY2025"]
        j = gh.judge(series, {"value": 2.4, "basis": "GAAP", "unit": "USD per share"})
        self.assertFalse(j["comparable"])
        self.assertEqual(j["vs_final"], "not comparable: actual is GAAP, guide is non-GAAP")
        j = gh.judge(series, {"value": 2.4, "basis": "non-GAAP", "unit": "USD m"})
        self.assertIn("actual unit is USD m, guide unit is USD per share", j["vs_final"])

    def test_missing_actual(self):
        s = gh.build_series([rec()])["revenue_growth|company|GAAP|FY2025"]
        self.assertEqual(gh.judge(s, None)["vs_final"], "no actual on this basis in the documents used")


def small_model():
    return {
        "company": {"name": "Testco", "currency": "USD"},
        "periods": {"annual": [{"label": "FY2024", "end": "Dec-24"}, {"label": "FY2025", "end": "Dec-25"}],
                    "scrap_cols": 5, "quarterly": [{"label": "1Q25", "end": "Mar-25"}], "interim_per_year": 4},
        "sheets": [{"name": "Income Statement", "short": "IS", "kind": "statement", "blocks": [
            {"title": "INCOME STATEMENT", "rows": [
                {"id": "rev", "label": "Revenue", "type": "input", "values": {"FY2024": 1000, "FY2025": 1100}},
                {"id": "cogs", "label": "Cost of sales", "type": "input", "values": {"FY2024": -400, "FY2025": -430}},
                {"id": "gp", "label": "Gross profit", "type": "subtotal", "children": ["rev", "cogs"]},
                {"id": "rev_yoy", "label": "% growth y/y", "type": "growth_yoy", "of": "rev", "fmt": "pct"}]},
            {"title": "MARGINS", "role": "analysis", "rows": [
                {"id": "gm", "label": "Gross margin", "type": "calc", "expr": "{gp}/{rev}", "fmt": "pct"}]},
            {"title": "PER SHARE", "role": "analysis", "rows": [
                {"id": "eps", "label": "Diluted EPS", "type": "input", "fmt": "ps", "values": {"FY2025": 2.5}}]}]}]}


class ModelActuals(unittest.TestCase):
    def setUp(self):
        self.model = small_model()
        self.records = [
            rec(gid="rev", metric="revenue", unit="USD m", low=1050, high=1150),
            rec(gid="grw", metric="revenue_growth", unit="% growth", low=8, high=12),
            rec(gid="gm", metric="gross_margin", unit="%", low=60, high=62),
            rec(gid="eps", metric="eps_gaap", unit="USD per share", kind="point", low=None, high=None, point=2.5),
            rec(gid="epsa", metric="eps_adjusted", unit="USD per share", basis="non-GAAP", kind="point",
                low=None, high=None, point=2.7),
            rec(gid="old", metric="revenue", unit="USD m", fy="FY2016", date="2016-01-21", low=500, high=520),
            rec(gid="nxt", metric="revenue", unit="USD m", fy="FY2026", date="2026-01-22", low=1200, high=1250),
        ]
        self.assertEqual(errors_of(self.records), [])
        self.spec = {"guide_actuals": {"revenue": "IS:rev", "revenue_growth": "IS:rev_yoy", "gross_margin": "IS:gm",
                                       "eps_gaap": {"ref": "IS:eps", "basis": "GAAP"},
                                       "eps_adjusted": {"ref": "IS:eps", "basis": "GAAP"}}}

    def test_values_units_and_bases(self):
        acts = gh.resolve_model_actuals(self.model, self.spec, self.records)
        rev = acts["revenue|company|GAAP|FY2025"]
        self.assertEqual((rev["value"], rev["unit"], rev["basis"]), (1100, "USD m", "GAAP"))
        grw = acts["revenue_growth|company|GAAP|FY2025"]
        self.assertAlmostEqual(grw["value"], 10.0)          # growth_yoy fraction x 100
        self.assertEqual(grw["unit"], "% growth")
        gm = acts["gross_margin|company|GAAP|FY2025"]
        self.assertAlmostEqual(gm["value"], 670 / 1100 * 100)
        self.assertIsNone(gm["basis"])                      # analysis block: basis unknown in short form
        eps = acts["eps_gaap|company|GAAP|FY2025"]
        self.assertEqual((eps["unit"], eps["basis"]), ("USD per share", "GAAP"))
        self.assertIn("outside the model window", acts["revenue|company|GAAP|FY2016"]["reason"])

    def test_live_link_formula(self):
        bw, _vm = gh._import_skill()
        if bw is None:
            self.skipTest("build_workbook.py not importable")
        acts = gh.resolve_model_actuals(self.model, self.spec, self.records)
        ops = bw.sheet_plan(self.model["sheets"][0])[0]
        row = next(op[1] for op in ops if op[0] == "row" and op[3].get("id") == "rev")
        self.assertEqual(acts["revenue|company|GAAP|FY2025"]["formula"], f"='Income Statement'!D{row}")
        self.assertEqual(acts["revenue|company|GAAP|FY2025"]["formula"], "='Income Statement'!D7")
        self.assertIsNone(gh.resolve_model_actuals(self.model, self.spec, self.records, link=False)
                          ["revenue|company|GAAP|FY2025"]["formula"])

    def test_judgements_through_sheet(self):
        acts = gh.resolve_model_actuals(self.model, self.spec, self.records)
        sheet = gh.guide_history_sheet(self.records, acts, "Testco", latest_fy="FY2025")
        texts = [c.get("text") for row in sheet["table"] for c in row if isinstance(c, dict)]
        self.assertTrue(any(t and t.startswith("within range (at the midpoint)") for t in texts))   # growth 10%
        notes = [c.get("comment") for row in sheet["table"] for c in row if isinstance(c, dict)]
        self.assertIn("not comparable", texts)                                                        # the full sentence is the note
        self.assertIn("not comparable: actual is of unknown basis, guide is GAAP", notes)            # gm short form
        self.assertIn("not comparable: actual is GAAP, guide is non-GAAP", notes)                    # eps_adjusted
        self.assertIn("in line", texts)                                                               # eps_gaap
        self.assertTrue(any(t and t.startswith("FY2016 is outside the model window") for t in texts))
        self.assertIn("year not finished", texts)
        formulas = [c.get("value") for row in sheet["table"] for c in row
                    if isinstance(c, dict) and isinstance(c.get("value"), str)]
        self.assertIn("='Income Statement'!D7", formulas)

    def test_short_form_outside_face_has_unknown_basis(self):
        spec = {"guide_actuals": {"eps_adjusted": "IS:eps"}}
        acts = gh.resolve_model_actuals(self.model, spec, self.records)
        s = gh.build_series(self.records)["eps_adjusted|company|non-GAAP|FY2025"]
        j = gh.judge(s, acts["eps_adjusted|company|non-GAAP|FY2025"])
        self.assertEqual(j["vs_final"], "not comparable: actual is of unknown basis, guide is non-GAAP")

    def test_dict_mapping_overrides_basis(self):
        spec = copy.deepcopy(self.spec)
        spec["guide_actuals"]["gross_margin"] = {"ref": "IS:gm", "basis": "GAAP", "unit": "%"}
        acts = gh.resolve_model_actuals(self.model, spec, self.records)
        s = gh.build_series(self.records)["gross_margin|company|GAAP|FY2025"]
        j = gh.judge(s, acts["gross_margin|company|GAAP|FY2025"])
        self.assertTrue(j["vs_final"].startswith("within range"), j)

    def test_model_cell_wins_and_record_is_checked(self):
        recs = self.records + [actual(1120, gid="ra", metric="revenue", unit="USD m")]
        acts = gh.resolve_model_actuals(self.model, self.spec, recs)
        self.assertEqual(acts["revenue|company|GAAP|FY2025"]["value"], 1100)
        sheet = gh.guide_history_sheet(recs, acts, "Testco")
        cells = [c for row in sheet["table"] for c in row if isinstance(c, dict)]
        shaded = [c for c in cells if c.get("comment") and "states" in c["comment"]]
        self.assertEqual(len(shaded), 1)
        self.assertIn("states USD 1,120m; this workbook shows USD 1,100m", shaded[0]["comment"])
        self.assertEqual(shaded[0]["fill"], gh.FILL_PROBLEM)
        self.assertTrue(str(shaded[0]["value"]).startswith("='Income Statement'!") or shaded[0]["value"] == 1100)

    def test_record_used_when_model_not_comparable(self):
        recs = self.records + [actual(2.65, gid="rea", metric="eps_adjusted", unit="USD per share",
                                      basis="non-GAAP")]
        acts = gh.resolve_model_actuals(self.model, self.spec, recs)     # eps_adjusted -> GAAP EPS row
        sheet = gh.guide_history_sheet(recs, acts, "Testco")
        cells = [c for row in sheet["table"] for c in row if isinstance(c, dict)]
        used = [c for c in cells if c.get("value") == 2.65]
        self.assertEqual(len(used), 1)
        self.assertIn("not used: it is GAAP, USD per share", used[0]["comment"])
        self.assertTrue(any(c.get("text", "").startswith("below (-0.05 vs point)") for c in cells))

    def test_bad_mappings(self):
        spec = {"guide_actuals": {"revenue": "IS:nope", "revenue_growth": "XX:rev", "gross_margin": "gm"}}
        acts = gh.resolve_model_actuals(self.model, spec, self.records)
        self.assertIn("no row 'nope'", acts["revenue|company|GAAP|FY2025"]["reason"])
        self.assertIn("no statement sheet 'XX'", acts["revenue_growth|company|GAAP|FY2025"]["reason"])
        self.assertIn("must name 'SHEET:row_id'", acts["gross_margin|company|GAAP|FY2025"]["reason"])


class SheetStructure(unittest.TestCase):
    ALLOWED = {"text", "value", "fmt", "bold", "fill", "comment", "url", "row", "style", "indent", "num", "rule", "line", "fy"}

    def setUp(self):
        self.records, errs = gh.load_records(FIXTURE)
        self.assertEqual(errs, [])
        with open(os.path.join(FIXTURE, "analysis_spec.json")) as f:
            spec = json.load(f)
        self.sheet = gh.guide_history_sheet(self.records, {}, "Intuitive Surgical, Inc.",
                                            coverage=spec["guide_coverage"],
                                            metric_order=spec["guide_metric_order"])
        self.table = self.sheet["table"]

    def row_text(self, row):
        return [c.get("text", c.get("value")) if isinstance(c, dict) else c for c in row]

    def test_top_level(self):
        self.assertEqual(self.sheet["name"], "Guide History")
        self.assertEqual(self.sheet["kind"], "table")
        self.assertEqual(len(self.sheet["col_widths"]), len(gh.COLS))
        self.assertIsInstance(self.table, list)

    def test_cells_follow_the_cell_format(self):
        for row in self.table:
            self.assertIsInstance(row, list)
            for c in row:
                if isinstance(c, dict):
                    self.assertTrue(set(c) <= self.ALLOWED, c)
                    self.assertTrue(("text" in c) != ("value" in c), c)
                    if "value" in c:
                        self.assertIn(c["fmt"], ("num", "num1", "pct", "ps", "x", "txt"))
                        if isinstance(c["value"], str):
                            self.assertTrue(c["value"].startswith("="), c)
                    if "fill" in c:
                        self.assertRegex(c["fill"], r"^[0-9A-F]{6}$")
                else:
                    self.assertNotIsInstance(c, str, "free text must be a {'text': ...} cell")

    def test_header_block_and_coverage(self):
        self.assertEqual(self.row_text(self.table[0]), gh.COLS)          # one header, in the frozen row
        self.assertEqual((self.sheet["freeze"], self.sheet["head_row"]), ("B5", gh.TABLE_FIRST_ROW))
        self.assertIn("never used as actuals", self.sheet["units"])
        score = self.score()
        flat = [str(t) for row in score["table"] for t in self.row_text(row)]
        self.assertTrue(any(t.startswith("Guides for FY2025 to FY2026") and "Full-year outlook first appears in" in t
                            for t in flat))                               # the note replaces the standard phrase

    def score(self):
        with open(os.path.join(FIXTURE, "analysis_spec.json")) as f:
            spec = json.load(f)
        return gh.guide_sheets(self.records, {}, "Intuitive Surgical, Inc.", coverage=spec["guide_coverage"],
                               metric_order=spec["guide_metric_order"])[0]

    def test_scorecard_reads_guide_history(self):
        """Every figure of the scorecard is a formula on the line of the first guide and the line of the actual."""
        table = self.score()["table"]
        head = next(i for i, r in enumerate(table) if self.row_text(r)[:1] == ["Metric"])
        years = [t for t in self.row_text(table[head]) if str(t).startswith("FY")]
        seen = 0
        for row in table[head + 1:]:
            if not row or not row[0].get("url"):
                continue
            block = int(row[0]["url"].rsplit("!A", 1)[1])
            self.assertEqual(self.table[block - gh.TABLE_FIRST_ROW][0]["row"], "group")
            for y, cell in zip(years, row[gh.SCORE_FIXED:]):
                if "value" not in cell:
                    continue
                a, m = (int(x) for x in re.search(r"COUNT\('Guide History'!I(\d+),'Guide History'!F(\d+)\)", cell["value"]).groups())
                actual, first = self.table[a - gh.TABLE_FIRST_ROW], self.table[m - gh.TABLE_FIRST_ROW]
                self.assertEqual((actual[0]["fy"], actual[7]["text"]), (y, "Actual"))
                self.assertEqual((first[0]["fy"], first[0].get("text")), (y, y))         # the first line of that year
                self.assertEqual(cell["style"], actual[10]["style"])                      # the same colour as in Guide History
                seen += 1
        self.assertGreater(seen, 0)

    def test_importance_puts_tax_and_interest_last(self):
        order = ["revenue_growth", "adjusted_ebitda", "eps_gaap", "capex", "agg_shipments", "sag", "interest_expense", "tax_rate"]
        ranks = [gh.importance(m) for m in order]
        self.assertEqual(ranks, sorted(ranks))
        self.assertLess(gh.importance("cost_per_unit"), gh.importance("income_tax_expense"))

    def test_local_file_name_is_no_link(self):
        """Four Vulcan guides linked to a plain description: a click opened an error message."""
        r = rec()
        r["source"]["url"] = "FocusAlpha transcript of the call"
        cells = [c for row in gh.guide_history_sheet([r], {}, "X")["table"] for c in row if isinstance(c, dict)]
        self.assertFalse(any(c.get("url") for c in cells))

    def test_metric_blocks_have_own_header_and_order(self):
        rows = [self.row_text(r) for r in self.table]
        headers = [i for i, r in enumerate(self.table) if r and r[0].get("row") == "group"]
        self.assertEqual(len(headers), 2)
        titles = [r[0] for r in rows if r and str(r[0]).startswith(("1. ", "2. "))]
        self.assertEqual(titles, ["1. Worldwide da Vinci procedure growth", "2. Non-GAAP gross profit margin"])
        self.assertTrue(self.row_text(self.table[headers[0]])[7].startswith("company-defined, % growth   |   Guided FY2025 to FY2026"))
        block = [r for r in self.table[headers[0] + 1: headers[1]] if r]
        self.assertEqual(block[0][0]["text"], "FY2026")            # newest fiscal year first
        fy25 = [self.row_text(r) for r in block if r[0]["fy"] == "FY2025"]
        self.assertEqual([r[1] for r in fy25], ["2025-01-23", "2025-04-22", "2025-07-22", "2025-10-21",
                                                "2026-01-22"])      # chronological inside the year
        self.assertEqual([r[0] for r in fy25], ["FY2025", "", "", "", ""])       # the year stands once
        self.assertEqual(fy25[-1][7], "Actual")
        self.assertAlmostEqual(fy25[-1][8], 0.18)                   # 18% shown as a fraction
        self.assertEqual(fy25[-1][9], "above range (+0.5 pts vs high)")
        self.assertEqual(fy25[-1][10], "above range (+2 pts vs high)")

    def test_formulas_point_at_their_own_rows(self):
        for i, row in enumerate(self.table):
            r = gh.TABLE_FIRST_ROW + i
            if len(row) < 7 or not isinstance(row[5], dict):
                continue
            mid = row[5].get("value")
            if isinstance(mid, str):
                self.assertEqual(mid, f"=AVERAGE(D{r},E{r})")
                self.assertEqual(row[5]["fmt"], "pct")
            move = row[6].get("value") if isinstance(row[6], dict) else None
            if isinstance(move, str):
                prev_row = int(move.split("-F")[1])
                self.assertEqual(move, f"=F{r}-F{prev_row}")
                prev = self.table[prev_row - gh.TABLE_FIRST_ROW]
                self.assertEqual(prev[0]["fy"], row[0]["fy"])   # same fiscal year
                self.assertLess(prev_row, r)

    def test_values_and_labels(self):
        rows = [self.row_text(r) for r in self.table if r and r[0].get("fy") == "FY2025"]
        gm = [r for r in rows if r[1] == "2025-04-22" and r[3] == 0.65]
        self.assertEqual(gm[0][7], "cut + widened")
        self.assertEqual(gm[0][11], "update")
        src = [c for row in self.table for c in row if isinstance(c, dict) and c.get("url") and not c["url"].startswith("#")]
        self.assertTrue(all(c["url"].startswith("https://www.sec.gov/") for c in src))

    def test_quote_starting_with_equals_stays_text(self):
        r = rec(quote="=SUM(A1) is not a formula")
        sheet = gh.guide_history_sheet([r], {}, "X")
        cells = [c for row in sheet["table"] for c in row if isinstance(c, dict) and "text" in c
                 and c["text"].startswith("=SUM")]
        self.assertEqual(len(cells), 1)

    def test_flag_shown_in_sheet(self):
        sheet = gh.guide_history_sheet([rec(status="update")], {}, "X")
        flagged = [c for row in sheet["table"] for c in row if isinstance(c, dict) and c.get("style") == "flag"]
        self.assertEqual(len(flagged), 1)
        self.assertIn("earlier statement may be missing", flagged[0]["comment"])

    def test_segment_guide_never_uses_the_company_row(self):
        spec = {"revenue_growth": {"ref": "IS:rev_yoy", "basis": "GAAP", "unit": "% growth"}}
        self.assertEqual(gh._mapping_for(spec, "revenue_growth", "GAAP", "company")[0], "revenue_growth")
        self.assertEqual(gh._mapping_for(spec, "revenue_growth", "GAAP", "Europe"), (None, None))


class CommandLine(unittest.TestCase):
    def run_cli(self, *argv):
        buf = io.StringIO()
        with redirect_stdout(buf):
            code = gh.main(list(argv))
        return code, buf.getvalue()

    def test_validate_ok_and_invalid(self):
        code, out = self.run_cli("validate", FIXTURE)
        self.assertEqual(code, 0, out)
        self.assertIn("OK: 13 records (12 guides, 1 actual records)", out)
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, "guidance"))
            with open(os.path.join(d, "guidance", "bad.jsonl"), "w") as f:
                f.write(json.dumps(rec(low=12, high=10)) + "\n")
            code, out = self.run_cli("validate", d)
            self.assertEqual(code, 1)
            self.assertIn("INVALID", out)

    def test_sheet_writes_json(self):
        with tempfile.TemporaryDirectory() as d:
            model_path, out_path = os.path.join(d, "model.json"), os.path.join(d, "guide_sheet.json")
            with open(model_path, "w") as f:
                json.dump(small_model(), f)
            code, out = self.run_cli("sheet", FIXTURE, "--spec", os.path.join(FIXTURE, "analysis_spec.json"),
                                     "--model", model_path, "--out", out_path)
            self.assertEqual(code, 0, out)
            with open(out_path) as f:
                sheet = json.load(f)
            self.assertEqual(sheet["name"], "Guide History")
            texts = [c.get("text") for row in sheet["table"] for c in row if isinstance(c, dict)]
            self.assertIn("year not finished", texts)


if __name__ == "__main__":
    unittest.main()
