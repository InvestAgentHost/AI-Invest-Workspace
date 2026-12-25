#!/usr/bin/env python3
"""Continuous rows with definition changes, and collapsed check rows."""
import copy
import json
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "scripts"))

from openpyxl import load_workbook  # noqa: E402

import build_workbook as bw  # noqa: E402
import workbook_check as wc  # noqa: E402
from verify_model import Evaluator  # noqa: E402

FIXTURE = json.loads((HERE / "fixtures" / "definition_changes.json").read_text())


def rows_of(model):
    return {r.get("id"): r for r in model["sheets"][1]["blocks"][0]["rows"]}


def build(model):
    tmp = tempfile.mkdtemp()
    out = Path(tmp) / "m.xlsx"
    bw.Builder(model).run(str(out))
    return out


def row_no(model, rid):
    return bw.build_registry(model)[0]["IS"][rid]


class DefinitionChanges(unittest.TestCase):
    def setUp(self):
        self.model = copy.deepcopy(FIXTURE)
        self.out = build(self.model)
        self.ws = load_workbook(self.out)["Income Statement"]
        self.L = bw.Layout(self.model["periods"])

    def cell(self, rid, label):
        return self.ws.cell(row_no(self.model, rid), self.L.col_of[label])

    def test_old_basis_periods_shaded_only(self):
        self.assertTrue(self.cell("cogs", "FY2022").fill.fgColor.rgb.endswith(bw.OLD_BASIS))
        self.assertFalse(self.cell("cogs", "FY2023").fill.fgColor.rgb.endswith(bw.OLD_BASIS))
        self.assertFalse(self.cell("cogs", "1Q24").fill.fgColor.rgb.endswith(bw.OLD_BASIS))
        # same_basis_as and inherited growth rows are shaded too
        self.assertTrue(self.cell("gm", "FY2021").fill.fgColor.rgb.endswith(bw.OLD_BASIS))
        self.assertTrue(self.cell("cogs_yoy", "FY2022").fill.fgColor.rgb.endswith(bw.OLD_BASIS))
        # unchanged rows are not
        self.assertFalse(self.cell("ebit_rep", "FY2020").fill.fgColor.rgb.endswith(bw.OLD_BASIS))

    def test_comments(self):
        lab = self.ws.cell(row_no(self.model, "cogs"), 1)
        self.assertIn("Includes amortization", lab.comment.text)
        self.assertIn("Definition change from FY2023", self.cell("cogs", "FY2023").comment.text)

    def test_break_growth_uses_first_reported_value(self):
        memo = f"{self.ws.cell(1, self.L.col_of['FY2023']).column_letter}{row_no(self.model, 'cogs_fr')}"
        f = self.cell("cogs_yoy", "FY2023").value
        self.assertIn(memo, f)
        ev = Evaluator(self.model)
        self.assertAlmostEqual(ev.value("IS", "cogs_yoy", "FY2023"), -740 / -700 - 1)
        self.assertAlmostEqual(ev.value("IS", "cogs_yoy", "FY2024"), -840 / -790 - 1)

    def test_nm_without_first_reported_value(self):
        m = copy.deepcopy(self.model)
        R = rows_of(m)
        del R["cogs"]["definition_changes"][0]["old_basis_row"]
        m["sheets"][1]["blocks"][0]["rows"] = [r for r in m["sheets"][1]["blocks"][0]["rows"]
                                               if r.get("id") != "cogs_fr"]
        ws = load_workbook(build(m))["Income Statement"]
        c = ws.cell(row_no(m, "cogs_yoy"), self.L.col_of["FY2023"])
        self.assertIn(f'"{bw.NM_TEXT}"', c.value)
        self.assertIsNone(Evaluator(m).value("IS", "cogs_yoy", "FY2023"))

    def test_checks_and_memo_rows_collapsed_with_summary(self):
        for rid in ("chk_ebit", "cogs_fr", "old_other"):
            self.assertTrue(self.ws.row_dimensions[row_no(self.model, rid)].hidden, rid)
        self.assertFalse(self.ws.row_dimensions[row_no(self.model, "cogs")].hidden)
        a5 = self.ws.cell(bw.SUMMARY_ROW, 1).value
        self.assertTrue(a5.startswith("=IF(") and "FAIL" in a5)

    def test_cover_tables_and_fidelity_check(self):
        wb = load_workbook(self.out)
        flat = [x for r in wb["Cover"].iter_rows(values_only=True) for x in r if x]
        self.assertIn("Checks", flat)                               # the list of sheets shows each sheet's check result
        self.assertIn("Definition Changes", flat)
        flat = [x for r in wb["Definition Changes"].iter_rows(values_only=True) for x in r if x]
        self.assertIn("Includes amortization of acquired intangibles", flat)
        rc = wc.check_workbook(str(HERE / "fixtures" / "definition_changes.json"),
                               str(self.out), None)
        self.assertEqual(rc, 0)

    def test_validation_refuses_bad_entries(self):
        cases = []
        m = copy.deepcopy(self.model); rows_of(m)["cogs_fr"]["values"]["FY2022"] = -700
        cases.append((m, "already on the earlier definition"))
        m = copy.deepcopy(self.model); del rows_of(m)["cogs"]["definition_changes"][0]["source"]
        cases.append((m, "'source' must be nonempty"))
        m = copy.deepcopy(self.model); rows_of(m)["cogs"]["definition_changes"][0]["old_basis_through"] = "FY1999"
        cases.append((m, "not an annual label"))
        m = copy.deepcopy(self.model); del rows_of(m)["cogs"]["definition_changes"][0]["old_basis_row"]
        cases.append((m, "not named by any definition change"))
        for model, msg in cases:
            with self.assertRaises(ValueError) as e:
                bw.Builder(model)
            self.assertIn(msg, str(e.exception))


if __name__ == "__main__":
    unittest.main()
