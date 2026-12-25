#!/usr/bin/env python3
"""Formula-only analysis sheets: Revenue Model, Cost Structure, Unit Economics, Algorithm (v1.2)."""
import copy
import json
import math
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "scripts"))

from openpyxl import load_workbook  # noqa: E402

import analysis_sheets as an  # noqa: E402
import build_workbook as bw  # noqa: E402
import verify_model  # noqa: E402
import workbook_check as wc  # noqa: E402
from verify_model import Evaluator  # noqa: E402

MODEL = json.loads((HERE / "fixtures" / "analysis_model.json").read_text())
SPEC = json.loads((HERE / "fixtures" / "analysis_spec.json").read_text())
SOFFICE = shutil.which("soffice")


class AnalysisSheets(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.model, self.res = an.apply(copy.deepcopy(MODEL), copy.deepcopy(SPEC))

    def test_sheets_added_in_order_before_sources(self):
        names = [s["name"] for s in self.model["sheets"]]
        self.assertEqual(self.res["added"], ["Revenue Model", "Cost Structure", "Unit Economics", "Algorithm"])
        self.assertEqual(names[-5:], ["Revenue Model", "Cost Structure", "Unit Economics", "Algorithm", "Sources"])
        for s in self.model["sheets"]:
            if s.get("short") in ("RM", "CS", "UE", "ALG"):
                for b in s["blocks"]:
                    self.assertEqual(b["role"], "analysis")
                    self.assertFalse([r for r in b["rows"] if r.get("type", "input") == "input"],
                                     "analysis sheets hold no inputs")

    def test_values_match_hand_calculation(self):
        ev = Evaluator(self.model)
        exp = {("RM", "rm_is_cogs_product", "FY2025"): -2050 / 7700,
               ("RM", "rm_rec_share", "FY2025"): 6200 / 7700,
               ("RM", "rm_fcf", "FY2025"): 1900 / 7700,
               ("RM", "rm_nwc", "FY2025"): (1150 + 1000 - 280) / 7700,
               ("UE", "ue_rev", "FY2025"): 7700e6 / 2650e3,
               ("UE", "ue_is_cogs_product", "FY2025"): 2050e6 / 2650e3,
               ("UE", "ue_cash", "FY2025"): 1900e6 / 2650e3,
               ("UE", "ue_rev", "1Q25"): 1850e6 / 630e3,
               ("CS", "cs_is_sga_pct", "FY2025"): 1800 / 7700,
               ("CS", "cs_is_cogs_product_g", "FY2024"): 1800 / 1600 - 1,
               ("ALG", "alg_c_vol", "FY2025"): math.log(2650 / 2300),
               ("ALG", "alg_c_price", "FY2025"): math.log((7700 / 2650) / (6900 / 2300)),
               ("ALG", "alg_c_shares", "FY2025"): -math.log(354 / 355),
               ("ALG", "alg_c_eps", "FY2025"): math.log((2200 / 354) / (1950 / 355))}
        for (sh, rid, lbl), e in exp.items():
            self.assertAlmostEqual(ev.value(sh, rid, lbl), e, places=9, msg=f"{sh}:{rid} {lbl}")
        parts = sum(ev.value("ALG", p, "FY2025") for p in
                    ("alg_c_vol", "alg_c_price", "alg_c_margin", "alg_c_nonop", "alg_c_tax", "alg_c_shares"))
        self.assertAlmostEqual(parts, ev.value("ALG", "alg_c_eps", "FY2025"), places=12)

    def test_definition_change_flows_into_analysis_rows(self):
        ev = Evaluator(self.model)
        self.assertIsNone(ev.value("CS", "cs_is_cogs_product_g", "FY2023"))     # crosses the change: n.m.
        out = Path(self.tmp) / "m.xlsx"
        bw.Builder(self.model).run(str(out))
        ws = load_workbook(out)["Cost Structure"]
        reg, L = bw.build_registry(self.model)[0], bw.Layout(self.model["periods"])
        r = reg["CS"]["cs_is_cogs_product_pct"]
        self.assertTrue(ws.cell(r, L.col_of["FY2022"]).fill.fgColor.rgb.endswith(bw.OLD_BASIS))
        self.assertFalse(ws.cell(r, L.col_of["FY2023"]).fill.fgColor.rgb.endswith(bw.OLD_BASIS))

    def test_build_fidelity_and_verify(self):
        out = Path(self.tmp) / "m.xlsx"
        mpath = Path(self.tmp) / "model.json"
        mpath.write_text(json.dumps(self.model))
        bw.Builder(self.model).run(str(out))
        self.assertEqual(wc.check_workbook(str(mpath), str(out), None), 0)
        verify_model.failures.clear()
        verify_model.numeric_checks(self.model)
        self.assertEqual(verify_model.failures, [])

    def test_no_unit_kpi(self):
        spec = copy.deepcopy(SPEC)
        spec["unit"] = None
        model, res = an.apply(copy.deepcopy(MODEL), spec)
        self.assertNotIn("Unit Economics", res["added"])
        alg = next(s for s in model["sheets"] if s.get("short") == "ALG")
        ids = {r.get("id") for b in alg["blocks"] for r in b["rows"]}
        self.assertIn("alg_c_rev", ids)
        self.assertNotIn("alg_c_vol", ids)
        ev = Evaluator(model)
        self.assertAlmostEqual(ev.value("ALG", "alg_c_rev", "FY2025"), math.log(7700 / 6900))

    def test_spec_refusals(self):
        cases = []
        s = copy.deepcopy(SPEC); s["cost_lines"][0]["sign"] = 1
        cases.append((s, "has the wrong sign"))
        s = copy.deepcopy(SPEC); s["revenue"] = "IS:nope"
        cases.append((s, "is not a row of the model"))
        s = copy.deepcopy(SPEC); s["recurring_basis"] = ""
        cases.append((s, "recurring_basis"))
        s = copy.deepcopy(SPEC); s["unit"]["scale"] = 0
        cases.append((s, "unit.scale"))
        s = copy.deepcopy(SPEC); del s["money_scale"]
        cases.append((s, "money_scale"))
        for spec, msg in cases:
            with self.assertRaises(an.SpecError) as e:
                an.validate(copy.deepcopy(MODEL), spec)
            self.assertIn(msg, str(e.exception))

    def test_incomplete_cost_lines_fail_the_check(self):
        spec = copy.deepcopy(SPEC)
        spec["cost_lines"] = spec["cost_lines"][:3]            # SG&A left out but declared complete
        model, _ = an.apply(copy.deepcopy(MODEL), spec)
        verify_model.failures.clear()
        verify_model.numeric_checks(model)
        self.assertTrue(any("revenue less the listed costs" in f for f in verify_model.failures))
        verify_model.failures.clear()

    def test_checkpoint_scope_defers(self):
        model = copy.deepcopy(MODEL)
        model["sheets"] = [s for s in model["sheets"] if s.get("short") != "CF"]
        out, res = an.apply(model, copy.deepcopy(SPEC), skip_missing=True)
        self.assertEqual(res["added"], [])
        self.assertIn("deferred", res["notes"][0])

    @unittest.skipUnless(SOFFICE, "LibreOffice not available")
    def test_recalculated_workbook_has_no_errors(self):
        out = Path(self.tmp) / "m.xlsx"
        bw.Builder(self.model).run(str(out))
        subprocess.run([SOFFICE, "--headless", "--calc", "--convert-to", "xlsx", "--outdir",
                        str(Path(self.tmp) / "rc"), str(out)], capture_output=True, timeout=180)
        wb = load_workbook(Path(self.tmp) / "rc" / "m.xlsx", data_only=True)
        errs = [(ws.title, c.coordinate) for ws in wb.worksheets for row in ws.iter_rows() for c in row
                if isinstance(c.value, str) and c.value.startswith("#")]
        self.assertEqual(errs, [])
        self.assertTrue(wb["Algorithm"]["A5"].value.startswith("Checks: all"))



class RealDataFindings(unittest.TestCase):
    """Defects found on real Intuitive Surgical data (agent D, 18 Nov 2026)."""

    def model_with(self, edit=None):
        m = copy.deepcopy(MODEL)
        if edit:
            edit(m)
        return m

    def row(self, m, short, rid):
        for sh in m["sheets"]:
            if sh.get("short") == short:
                for b in sh["blocks"]:
                    for r in b["rows"]:
                        if r.get("id") == rid:
                            return r

    def add_one_off(self, m):
        is_rows = next(sh for sh in m["sheets"] if sh.get("short") == "IS")["blocks"][0]["rows"]
        at = [r.get("id") for r in is_rows].index("ebit")
        is_rows.insert(at, {"id": "settle", "label": "Litigation settlement", "type": "input", "indent": 1,
                            "applicable_periods": ["4Q25"], "values": {"4Q25": -100}})
        self.row(m, "IS", "ebit")["values"]["4Q25"] -= 100

    def test_one_period_cost_line_leaves_totals_and_check_working(self):
        m = self.model_with(self.add_one_off)
        spec = copy.deepcopy(SPEC)
        spec["cost_lines"].append({"row": "IS:settle", "sign": -1})
        out, _ = an.apply(m, spec)
        ev = Evaluator(out)
        fy = sum(-self.row(MODEL, "IS", k)["values"]["FY2025"] for k in ("cogs_product", "cogs_service", "rnd", "sga"))
        self.assertAlmostEqual(ev.value("UE", "ue_cost", "FY2025"), fy * 1e6 / 2650e3)
        self.assertAlmostEqual(ev.value("CS", "cs_cost_pct", "1Q25"), (490 + 110 + 215 + 440) / 1850)
        q4 = sum(-self.row(m, "IS", k)["values"]["4Q25"] for k in ("cogs_product", "cogs_service", "rnd", "sga", "settle"))
        self.assertAlmostEqual(ev.value("CS", "cs_cost_pct", "4Q25"), q4 / self.row(m, "IS", "rev")["values"]["4Q25"])
        for p in ("FY2025", "1Q25", "4Q25"):
            self.assertIsNotNone(ev.value("RM", "rm_chk_costs", p), p)
        verify_model.failures.clear()
        verify_model.numeric_checks(out)
        self.assertEqual(verify_model.failures, [])

    def test_blank_inside_span_fails_the_completeness_check(self):
        m = self.model_with(lambda m: self.row(m, "IS", "rnd")["values"].pop("1Q25"))
        out, _ = an.apply(m, copy.deepcopy(SPEC))
        verify_model.failures.clear()
        verify_model.numeric_checks(out)
        msg = [f for f in verify_model.failures if "must run wherever IS:ebit" in f]
        verify_model.failures.clear()
        self.assertTrue(msg and "1Q25" in msg[0], msg)

    def test_unit_scale_must_match_the_unit_row_label(self):
        spec = copy.deepcopy(SPEC)
        spec["unit"]["scale"] = 1
        with self.assertRaisesRegex(an.SpecError, "says thousands"):
            an.validate(MODEL, spec)
        out, _ = an.apply(copy.deepcopy(MODEL), copy.deepcopy(SPEC))
        self.assertEqual(self.row(out, "UE", "ue_units")["label"], "da Vinci procedures (thousands)")

    def test_share_jump_needs_restatement_or_reason(self):
        m = self.model_with(lambda m: self.row(m, "IS", "sh_dil")["values"].update({"FY2022": 358 * 3}))
        with self.assertRaisesRegex(an.SpecError, "stock split"):
            an.validate(m, copy.deepcopy(SPEC))
        spec = copy.deepcopy(SPEC)
        spec["shares_jump_reason"] = "merger with Example Corp closed in 2022 (share issue)"
        an.validate(m, spec)

    def test_recurring_share_checked_against_the_company_figure(self):
        def add(m):
            seg = next(sh for sh in m["sheets"] if sh.get("short") == "SEG")["blocks"][0]["rows"]
            seg.append({"id": "rec_pct", "label": "Recurring revenue (% of total)", "type": "input", "fmt": "pct",
                        "values": {"FY2025": 0.81, "FY2024": 0.70}})
        m = self.model_with(add)
        spec = copy.deepcopy(SPEC)
        spec["recurring_reported"] = {"row": "SEG:rec_pct", "kind": "pct"}
        out, _ = an.apply(m, spec)
        ev = Evaluator(out)
        self.assertLess(abs(ev.value("RM", "rm_chk_rec", "FY2025")), 0.0051)   # 6200/7700 = 80.5% vs 81%
        self.assertGreater(abs(ev.value("RM", "rm_chk_rec", "FY2024")), 0.0051)

    def test_labels_keep_their_caption_or_take_the_spec_label(self):
        def caption(m):
            rows = next(sh for sh in m["sheets"] if sh.get("short") == "IS")["blocks"][0]["rows"]
            at = [r.get("id") for r in rows].index("cogs_product")
            rows.insert(at, {"type": "label", "label": "Cost of revenue:"})
            self.row(m, "IS", "cogs_product")["label"] = "Product"
        spec = copy.deepcopy(SPEC)
        spec["labels"] = {"IS:sga": "SG&A"}
        out, _ = an.apply(self.model_with(caption), spec)
        self.assertEqual(self.row(out, "RM", "rm_is_cogs_product")["label"], "Cost of revenue - Product")
        self.assertEqual(self.row(out, "CS", "cs_is_sga_pct")["label"], "SG&A")

    def test_eps_bridge_adds_up_where_the_unit_count_is_missing(self):
        m = self.model_with(lambda m: self.row(m, "SEG", "procedures")["values"].pop("FY2025"))
        out, _ = an.apply(m, copy.deepcopy(SPEC))
        ev = Evaluator(out)
        self.assertIsNone(ev.value("ALG", "alg_c_vol", "FY2025"))
        self.assertAlmostEqual(ev.value("ALG", "alg_c_sum", "FY2025"), ev.value("ALG", "alg_c_eps", "FY2025"))
        note = [r["label"] for b in next(sh for sh in out["sheets"] if sh.get("short") == "UE")["blocks"]
                for r in b["rows"] if r.get("type") == "label" and "No da Vinci procedures count" in r["label"]]
        self.assertTrue(note and "FY2025" in note[0], note)


class AuditFindingsF(unittest.TestCase):
    """Logic audit of v1.2 (agent F, 18 Nov 2026)."""

    def row(self, m, short, rid):
        return RealDataFindings.row(self, m, short, rid)

    def apply(self, edit=None, spec_edit=None):
        m = copy.deepcopy(MODEL)
        if edit:
            edit(m)
        spec = copy.deepcopy(SPEC)
        if spec_edit:
            spec_edit(spec)
        out, res = an.apply(m, spec)
        return out, res, Evaluator(out)

    def change(self, m, short, rid):
        self.row(m, short, rid)["definition_changes"] = [{
            "old_basis_through": "FY2022", "old": "old definition", "new": "new definition", "source": "test"}]

    def test_unit_definition_change_reaches_per_unit_rows(self):
        out, _, ev = self.apply(lambda m: self.change(m, "SEG", "procedures"))
        self.assertIsNone(ev.value("UE", "ue_rev_g", "FY2023"))
        self.assertIsNone(ev.value("ALG", "alg_c_price", "FY2023"))
        self.assertIsNotNone(ev.value("UE", "ue_rev_g", "FY2024"))
        sba = self.row(out, "UE", "ue_rev")["same_basis_as"]
        self.assertIn("SEG:procedures", sba)

    def test_revenue_definition_change_reaches_ratio_rows(self):
        out, _, ev = self.apply(lambda m: self.change(m, "IS", "rev"))
        self.assertIsNone(ev.value("ALG", "alg_c_margin", "FY2023"))
        for short, rid in (("RM", "rm_is_sga"), ("CS", "cs_margin"), ("RM", "rm_rec_share")):
            self.assertIn("IS:rev", self.row(out, short, rid)["same_basis_as"])

    def test_loss_year_shows_no_partial_bridge(self):
        def loss(m):
            for k, v in (("ebit", -200), ("pti", -150), ("ni", -120)):
                self.row(m, "IS", k)["values"]["FY2022"] = v
        out, _, ev = self.apply(loss)
        for rid in ("alg_c_rev", "alg_c_margin", "alg_c_nonop", "alg_c_tax", "alg_c_shares"):
            for p in ("FY2022", "FY2023"):
                self.assertIsNone(ev.value("ALG", rid, p), (rid, p))
        self.assertIsNone(ev.value("ALG", "alg_nonop", "FY2022"))        # ratio of two negatives: n.m.
        self.assertIsNotNone(ev.value("ALG", "alg_c_rev", "FY2025"))

    def test_zero_units_give_nm_not_errors(self):
        out, _, ev = self.apply(lambda m: self.row(m, "SEG", "procedures")["values"].update({"2Q24": 0}))
        self.assertIsNone(ev.value("UE", "ue_rev", "2Q24"))
        verify_model.failures.clear()
        verify_model.numeric_checks(out)
        self.assertEqual([f for f in verify_model.failures if "ZeroDivision" in f], [])
        verify_model.failures.clear()

    def test_income_line_keeps_the_completeness_check(self):
        def gain(m):
            rows = next(sh for sh in m["sheets"] if sh.get("short") == "IS")["blocks"][0]["rows"]
            at = [r.get("id") for r in rows].index("ebit")
            rows.insert(at, {"id": "gain", "label": "Gain on sale", "type": "input", "indent": 1,
                             "values": {"FY2025": 100, "4Q25": 100}, "applicable_periods": ["FY2025", "4Q25"]})
            self.row(m, "IS", "ebit")["values"]["FY2025"] += 100
            self.row(m, "IS", "ebit")["values"]["4Q25"] += 100
        out, _, ev = self.apply(gain, lambda s: s["cost_lines"].append({"row": "IS:gain", "sign": -1, "kind": "income"}))
        self.assertAlmostEqual(ev.value("RM", "rm_chk_costs", "FY2025"), 0)
        with self.assertRaisesRegex(an.SpecError, "wrong sign"):
            self.apply(gain, lambda s: s["cost_lines"].append({"row": "IS:gain", "sign": -1}))

    def test_overlapping_cost_lines_are_refused(self):
        def total(m):
            rows = next(sh for sh in m["sheets"] if sh.get("short") == "IS")["blocks"][0]["rows"]
            at = [r.get("id") for r in rows].index("rnd")
            rows.insert(at, {"id": "cogs", "label": "Total cost of revenue", "type": "subtotal",
                             "children": ["cogs_product", "cogs_service"]})
        with self.assertRaisesRegex(an.SpecError, "counted twice"):
            self.apply(total, lambda s: s["cost_lines"].append({"row": "IS:cogs", "sign": -1}))

    def test_caption_stops_at_a_subtotal(self):
        def captions(m):
            rows = next(sh for sh in m["sheets"] if sh.get("short") == "IS")["blocks"][0]["rows"]
            at = [r.get("id") for r in rows].index("cogs_product")
            rows.insert(at, {"type": "label", "label": "Cost of revenue:"})
            at = [r.get("id") for r in rows].index("rnd")
            rows.insert(at, {"id": "cogs", "label": "Total cost of revenue", "type": "subtotal", "indent": 1,
                             "children": ["cogs_product", "cogs_service"]})
        out, _, _ = self.apply(captions)
        self.assertEqual(self.row(out, "RM", "rm_is_cogs_product")["label"], "Cost of revenue - Cost of product revenue")
        self.assertEqual(self.row(out, "RM", "rm_is_rnd")["label"], "Research and development")

    def test_unknown_keys_refused_and_guide_only_spec_allowed(self):
        with self.assertRaisesRegex(an.SpecError, "cost_lines_completed"):
            self.apply(spec_edit=lambda s: s.update({"cost_lines_completed": True}))
        out, res = an.apply(copy.deepcopy(MODEL), {"guide_actuals": {"revenue": "IS:rev"},
                                                   "guide_coverage": {"reason": "not_researched", "note": "x"}})
        self.assertEqual(res["added"], [])

    def test_positive_capex_refused_and_negative_income_conversion_nm(self):
        with self.assertRaisesRegex(an.SpecError, "capex"):
            self.apply(lambda m: self.row(m, "CF", "capex")["values"].update(
                {k: -v for k, v in self.row(m, "CF", "capex")["values"].items()}))
        out, _, ev = self.apply(lambda m: self.row(m, "IS", "ni")["values"].update({"FY2022": -120}))
        self.assertIsNone(ev.value("RM", "rm_conv", "FY2022"))

if __name__ == "__main__":
    unittest.main()
