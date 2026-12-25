#!/usr/bin/env python3
"""Regression tests for defects found by the Nov 2026 audit (each reproduced before the fix)."""
import copy
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
SCRIPTS = HERE.parent / "scripts"
sys.path.insert(0, str(SCRIPTS))

from openpyxl import load_workbook  # noqa: E402

import build_workbook as bw  # noqa: E402
import workbook_check as wc  # noqa: E402
import verify_model  # noqa: E402
from verify_model import Evaluator  # noqa: E402

FIXTURE = json.loads((HERE / "fixtures" / "definition_changes.json").read_text())
SOFFICE = shutil.which("soffice")


def rows_of(model):
    return {r.get("id"): r for r in model["sheets"][1]["blocks"][0]["rows"]}


def build(model, tmp):
    out = Path(tmp) / "m.xlsx"
    bw.Builder(model).run(str(out))
    return out


def recalc(path, tmp):
    outdir = Path(tmp) / "rc"
    subprocess.run([SOFFICE, "--headless", "--calc", "--convert-to", "xlsx", "--outdir",
                    str(outdir), str(path)], capture_output=True, timeout=180)
    return load_workbook(outdir / path.name, data_only=True)


class BuilderFixes(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.m = copy.deepcopy(FIXTURE)
        self.L = bw.Layout(self.m["periods"])

    def test_dependent_row_growth_never_uses_another_rows_memo(self):
        R = rows_of(self.m)
        R["gp"]["definition_changes"][0]["old_basis_row"] = "gp_fr"
        blk = self.m["sheets"][1]["blocks"][0]["rows"]
        blk.insert(blk.index(R["gp"]) + 1, {"id": "gp_fr", "label": "GP first reported", "type": "input",
                                           "memo": True, "basis_memo_of": "gp", "values": {"FY2023": 560}})
        blk.insert(blk.index(R["gm"]) + 1, {"id": "gm_yoy", "label": "growth", "type": "growth_yoy",
                                           "of": "gm", "fmt": "pct"})
        ev = Evaluator(self.m)
        self.assertIsNone(ev.value("IS", "gm_yoy", "FY2023"))          # n.m., not +148,573%
        self.assertAlmostEqual(ev.value("IS", "cogs_yoy", "FY2023"), -740 / -700 - 1)

    def test_lookback_formula_across_a_change_is_nm(self):
        R = rows_of(self.m)
        blk = self.m["sheets"][1]["blocks"][0]["rows"]
        blk.append({"id": "d_cogs", "label": "Change in cost of sales", "type": "calc",
                    "expr": "{cogs}-{cogs@-1}"})
        out = build(self.m, self.tmp)
        ws = load_workbook(out)["Income Statement"]
        r = bw.build_registry(self.m)[0]["IS"]["d_cogs"]
        self.assertIn('"n.m."', ws.cell(r, self.L.col_of["FY2023"]).value)    # FY2023 vs FY2022 crosses
        self.assertNotIn("n.m.", ws.cell(r, self.L.col_of["FY2024"]).value)   # both on the new definition
        ev = Evaluator(self.m)
        self.assertIsNone(ev.value("IS", "d_cogs", "FY2023"))
        self.assertEqual(ev.value("IS", "d_cogs", "FY2024"), -840 - -790)

    def test_explicit_period_formula_across_a_change_is_nm(self):
        blk = self.m["sheets"][1]["blocks"][0]["rows"]
        blk.append({"id": "q_cogs", "label": "cogs change", "type": "calc", "missing_policy": "strict",
                    "applicable_periods": ["FY2023"], "period_expr": {"FY2023": "{cogs}-{cogs@-1}"}})
        self.assertIsNone(Evaluator(self.m).value("IS", "q_cogs", "FY2023"))
        blk[-1]["basis_override"] = {"FY2023": "Company recast FY2022 on the new basis in its 10-K note"}
        self.assertEqual(Evaluator(self.m).value("IS", "q_cogs", "FY2023"), -790 - -700)

    def test_derived_cell_inside_an_input_row(self):
        R = rows_of(self.m)
        R["sga"]["values"].pop("4Q25")
        R["sga"]["period_expr"] = {"4Q25": "{sga_ytd}-{sga_ytd@-1}"}
        blk = self.m["sheets"][1]["blocks"][0]["rows"]
        blk.append({"id": "sga_ytd", "label": "SG&A YTD as filed", "type": "input", "period_basis": "ytd",
                    "collapsed": True, "values": {"1Q25": -62, "2Q25": -124, "3Q25": -187, "4Q25": -250}})
        ev = Evaluator(self.m)
        self.assertEqual(ev.value("IS", "sga", "4Q25"), -63)
        out = build(self.m, self.tmp)
        ws = load_workbook(out)["Income Statement"]
        c = ws.cell(bw.build_registry(self.m)[0]["IS"]["sga"], self.L.col_of["4Q25"])
        self.assertTrue(str(c.value).startswith("=IF(COUNT("))
        self.assertIn("Calculated", c.comment.text)

    def test_growth_sign_rule(self):
        self.assertIsNone(bw.growth_value(50, -100))     # loss to profit: n.m.
        self.assertIsNone(bw.growth_value(5, 0))         # zero prior: n.m.
        self.assertAlmostEqual(bw.growth_value(-50, -100), -0.5)   # both negative: change in size
        self.assertEqual(bw.growth_value(0, 100), -1)    # genuine zero current still -100%
        self.assertIsNone(bw.growth_value(None, 100))

    def test_tolerance_follows_number_format(self):
        self.assertEqual(bw.check_tolerance({"fmt": "ps"}), 0.005)
        self.assertEqual(bw.check_tolerance({"fmt": "pct"}), 0.0005)
        self.assertEqual(bw.check_tolerance({}), 0.5)
        self.assertEqual(bw.check_tolerance({"fmt": "ps", "tolerance": 0.01}), 0.01)

    def test_eps_check_off_by_45_cents_fails_verify(self):
        blk = self.m["sheets"][1]["blocks"][0]["rows"]
        blk.append({"id": "eps", "label": "EPS", "type": "input", "fmt": "ps", "values": {"FY2025": 2.0}})
        blk.append({"id": "eps_c", "label": "EPS calc", "type": "input", "fmt": "ps", "values": {"FY2025": 2.45}})
        blk.append({"id": "chk_eps", "label": "check: EPS", "type": "check", "fmt": "ps", "expr": "{eps}-{eps_c}"})
        verify_model.failures.clear()
        verify_model.numeric_checks(self.m)
        self.assertTrue(any("check: EPS" in f for f in verify_model.failures))
        verify_model.failures.clear()

    def test_checks_sheet_and_tamper_detection(self):
        out = build(self.m, self.tmp)
        wb = load_workbook(out)
        self.assertIn(bw.CHECKS_SHEET, wb.sheetnames)
        self.assertEqual(wb[bw.CHECKS_SHEET].sheet_state, "veryHidden")
        ws = wb["Income Statement"]
        hidden_cols = [k for k, d in ws.column_dimensions.items() if d.hidden and k != "B"]
        self.assertEqual(hidden_cols, [])                  # no hidden helper columns on the sheet
        ws["A5"] = '="Checks: all pass"'
        ws.row_dimensions[bw.build_registry(self.m)[0]["IS"]["chk_ebit"]].hidden = False
        bad = Path(self.tmp) / "tampered.xlsx"
        wb.save(bad)
        path = Path(self.tmp) / "model.json"
        path.write_text(json.dumps(self.m))
        self.assertEqual(wc.check_workbook(str(path), str(bad), None), 1)
        self.assertEqual(wc.check_workbook(str(path), str(out), None), 0)

    def test_quarters_to_year_check(self):
        R = rows_of(self.m)
        R["sga"]["measurement_type"] = "flow"            # 4 x 60 = 240 = FY2024; 250 = FY2025
        verify_model.failures.clear()
        verify_model.quarter_annual_checks(self.m, Evaluator(self.m))
        self.assertEqual(verify_model.failures, [])
        R["sga"]["values"]["FY2024"] = -250              # quarters say 240
        verify_model.quarter_annual_checks(self.m, Evaluator(self.m))
        self.assertTrue(any("quarters-to-year" in f for f in verify_model.failures))
        verify_model.failures.clear()
        R["sga"]["q_to_fy_exempt"] = {"FY2024": "FY2024 10-K reclassified a 3Q24 item; quarters not recast"}
        verify_model.quarter_annual_checks(self.m, Evaluator(self.m))
        self.assertEqual(verify_model.failures, [])

    def test_one_memo_row_per_change(self):
        R = rows_of(self.m)
        R["gp"]["definition_changes"][0]["old_basis_row"] = "cogs_fr"
        with self.assertRaises(ValueError) as e:
            bw.Builder(self.m)
        self.assertIn("basis_memo_of", str(e.exception))

    def test_definition_changes_refused_on_growth_rows(self):
        rows_of(self.m)["cogs_yoy"]["same_basis_as"] = "cogs"
        with self.assertRaises(ValueError) as e:
            bw.Builder(self.m)
        self.assertIn("growth rows inherit", str(e.exception))

    @unittest.skipUnless(SOFFICE, "LibreOffice not available")
    def test_error_check_counts_as_failure_and_cover_passes_cleanly(self):
        out = build(self.m, self.tmp)
        wb = recalc(out, self.tmp)
        self.assertTrue(wb["Income Statement"]["A5"].value.startswith("Checks: all "))
        cover = [c for r in wb["Cover"].iter_rows(values_only=True) for c in r if c]
        self.assertIn("all pass", cover)
        m = copy.deepcopy(self.m)
        blk = m["sheets"][1]["blocks"][0]["rows"]
        blk.append({"id": "zero", "label": "zero", "type": "input", "values": {"FY2025": 0}})
        blk.append({"id": "chk_div", "label": "check: ratio", "type": "check", "missing_policy": "strict",
                    "expr": "{rev}/{zero}", "min_label": "FY2025", "max_label": "FY2025"})
        tmp2 = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp2, True)
        wb2 = recalc(build(m, tmp2), tmp2)
        self.assertIn("ERROR", wb2["Income Statement"]["A5"].value)


class ScriptFixes(unittest.TestCase):
    def test_interim_labels_with_fiscal_years(self):
        import grid_audit as g
        for label, n in (("FY24 Q1", 1), ("FY24 Q3", 3), ("2024 H1", 1), ("1Q24", 1),
                         ("3Q FY24", 3), ("FY2024Q1", 1), ("Q4-24", 4), ("2H24", 2)):
            self.assertEqual(g.interim_no(label), n, label)

    def test_html_text_after_hidden_block_with_unclosed_tag(self):
        import fetch_free
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        src, out = Path(d) / "a.htm", Path(d) / "a.txt"
        src.write_text('<div style="display:none"><p>hidden</div><p>Backlog was $12.4 billion</p>')
        fetch_free.text(str(src), str(out))
        self.assertIn("Backlog was $12.4 billion", out.read_text())

    def test_inventory_rules(self):
        import disclosure_inventory as di
        self.assertFalse(di.FILING_RE.search("earnings-1Q25"))
        self.assertTrue(di.FILING_RE.search("10q125"))
        self.assertTrue(di.FILING_RE.search("10-K"))
        hist = "Backlog of $12.4 billion was higher than expected."
        self.assertFalse(di.FORWARD_RE.search(di.sentence_of(hist, 11, 24)))
        self.assertTrue(di.FORWARD_RE.search("We expect backlog of $13 billion next year."))
        intro = "Operator: Good morning. " + "x " * 300 + "There will be a question-and-answer session. " \
                "CEO: Backlog rose to $12.4 billion. Operator: Our first question comes from Jane."
        m = di.QA_RE.search(intro)
        self.assertGreater(m.start(), intro.index("Backlog rose"))

    def test_timeout_is_a_failure_and_blocked_is_not_limited(self):
        import model_pipeline as mp
        self.assertEqual(mp.result_state(3, 'GATES: {"gates": {}, "overall": "blocked"}'), "blocked")
        self.assertEqual(mp.result_state(3, 'GATES: {"gates": {}, "overall": "limited"}'), "limited")
        self.assertEqual(mp.result_state(3, "RECALC LIMITATION: no engine"), "limited")
        self.assertEqual(mp.result_state(3, "something else"), "blocked")
        self.assertEqual(mp.classify([{"exit_code": 3, "state": "blocked"}]), "draft_blocked")
        self.assertEqual(mp.classify([{"exit_code": 3, "state": "limited"}]), "draft_limited")


if __name__ == "__main__":
    unittest.main()
