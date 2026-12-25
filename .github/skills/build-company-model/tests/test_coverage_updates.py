#!/usr/bin/env python3
"""Bounded regression tests for evidence completion and saved-cell preservation."""
import contextlib
import copy
import importlib.util
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import coverage_check
import cell_mapping_check
import build_workbook
from openpyxl import load_workbook


def write(root, name, obj):
    (root / name).write_text(json.dumps(obj), encoding="utf-8")


def invoke(module, *args):
    output = io.StringIO()
    with patch.object(sys, "argv", [module.__file__, *map(str, args)]), contextlib.redirect_stdout(output):
        code = module.main()
    return code, output.getvalue()


class EvidenceCoverageTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.plan = {"documents": [
            {"id": "annual", "status": "reviewed", "category": "filing"},
            {"id": "supplement", "status": "reviewed", "category": "supplement"}]}
        self.metrics = [{"metric_id": "fleet", "kind": "actual", "applicable_periods": ["FY2025"]}]
        self.cells = [{"metric_id": "fleet", "period": "FY2025", "status": "sourced", "value": 12,
                       "source": {"doc_id": "annual", "locator": "p12"}}]

    def run_check(self, *args):
        write(self.root, "document_plan.json", self.plan)
        write(self.root, "kpi_register.json", {"metrics": self.metrics})
        write(self.root, "kpi_coverage.json", {"cells": self.cells})
        return invoke(coverage_check, self.root, *args)

    def make_nd(self):
        self.cells[0].pop("value")
        self.cells[0]["status"] = "ndisclosed"
        self.cells[0]["checks"] = [{"doc_id": "annual", "by": "filing review"},
                                    {"doc_id": "supplement", "by": "cross-check"}]

    def test_confirmed_nd_passes_evidence_not_numeric(self):
        self.make_nd()
        code, text = self.run_check("--policy", "evidence_complete")
        self.assertEqual(code, 0, text)
        self.assertIn('"pct": 0.0', text)
        self.assertIn('"evidence_pct": 100.0', text)
        self.assertEqual(self.run_check()[0], 1)

    def test_duplicate_nd_check_rejected(self):
        self.make_nd()
        self.cells[0]["checks"][1] = self.cells[0]["checks"][0].copy()
        self.assertEqual(self.run_check("--policy", "evidence_complete")[0], 1)

    def test_pending_and_missing_block(self):
        self.cells[0]["status"] = "pending"
        self.cells[0].pop("value")
        self.assertEqual(self.run_check("--policy", "evidence_complete")[0], 3)
        self.cells = []
        self.assertEqual(self.run_check("--policy", "evidence_complete")[0], 3)

    def test_inaccessible_is_limited(self):
        self.plan["documents"][0].update(status="inaccessible", reason="404")
        self.cells[0].update(status="inaccessible")
        self.cells[0].pop("value")
        code, text = self.run_check("--policy", "evidence_complete")
        self.assertEqual(code, 3, text)
        self.assertIn('"overall": "limited"', text)

    def test_sourced_zero_passes(self):
        self.cells[0]["value"] = 0
        self.assertEqual(self.run_check("--policy", "evidence_complete")[0], 0)

    def test_nonfinite_and_bool_fail(self):
        for v in (float("nan"), float("inf"), True):
            with self.subTest(value=v):
                self.cells[0]["value"] = v
                self.assertEqual(self.run_check("--policy", "evidence_complete")[0], 1)

    def test_range_and_bound_preserved(self):
        self.cells[0].pop("value")
        self.cells[0].update(value_kind="range", range={"lower": 10, "upper": 20}, reported_text="10–20")
        code, text = self.run_check("--policy", "evidence_complete")
        self.assertEqual(code, 0, text)
        self.assertIn('"nonpoint_disclosed": 1', text)
        self.assertIn('"pct": 0.0', text)
        self.cells[0].pop("range")
        self.cells[0].update(value_kind="bound", bound={"operator": ">", "value": 10}, reported_text=">10")
        self.assertEqual(self.run_check("--policy", "evidence_complete")[0], 0)

    def test_range_midpoint_rejected(self):
        self.cells[0].update(value_kind="range", range={"lower": 10, "upper": 20}, reported_text="10–20")
        self.assertEqual(self.run_check("--policy", "evidence_complete")[0], 1)

    def test_unavailable_must_not_have_value(self):
        for status in ("ndisclosed", "pending", "inaccessible"):
            self.cells[0]["status"] = status
            self.assertEqual(self.run_check("--policy", "evidence_complete")[0], 1)

    def test_malformed_nested_value_returns_input_error(self):
        self.cells[0]["source"] = ["bad"]
        self.assertIn(self.run_check("--policy", "evidence_complete")[0], (1, 2))
        self.metrics[0]["applicable_periods"] = [["FY2025"]]
        self.assertIn(self.run_check("--policy", "evidence_complete")[0], (1, 2))

    def test_approx_needs_qualifier(self):
        self.cells[0]["value_kind"] = "approx"
        self.assertEqual(self.run_check("--policy", "evidence_complete")[0], 1)
        self.cells[0]["reported_text"] = "approximately 12"
        self.assertEqual(self.run_check("--policy", "evidence_complete")[0], 0)

    def test_note_metadata(self):
        self.assertEqual(self.run_check("--policy", "evidence_complete", "--scope", "notes")[0], 1)
        self.metrics[0].update(face_row_ref="BS:inventory", schedule_id="inventory_components",
                               reconciliation_kind="component")
        self.assertEqual(self.run_check("--policy", "evidence_complete", "--scope", "notes")[0], 0)

    def test_note_na_has_evidence(self):
        write(self.root, "document_plan.json", self.plan)
        write(self.root, "kpi_register.json", {"metrics": [], "register_na": {"basis": "no note disaggregation",
              "evidence": [{"doc_id": "annual", "locator": "notes reviewed"}]}})
        write(self.root, "kpi_coverage.json", {"cells": []})
        code, text = invoke(coverage_check, self.root, "--policy", "evidence_complete", "--scope", "notes")
        self.assertEqual(code, 0, text)
        self.assertIn('"expected": 0', text)
        self.assertNotIn('"pct": 100', text)


class SavedCellMappingTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.model = {"company": {"name": "Example", "ticker": "X", "currency": "USD", "units": "$M"},
                      "periods": {"annual": [{"label": "FY2025", "end": "Dec-25"}], "scrap_cols": 1},
                      "sheets": [{"short": "KPI", "name": "Operating KPIs", "kind": "statement", "blocks": [
                          {"title": "Metrics", "role": "analysis", "rows": [
                              {"id": "fleet", "label": "Fleet", "type": "input", "values": {"FY2025": 12}}]}]}]}
        self.reg = {"metrics": [{"metric_id": "fleet", "kind": "actual", "applicable_periods": ["FY2025"]}]}
        self.obs = {"cells": [{"metric_id": "fleet", "period": "FY2025", "status": "sourced", "value": 12,
                              "source": {"doc_id": "annual", "locator": "p12"}}]}
        self.mapping = {"cells": [{"metric_id": "fleet", "period": "FY2025", "sheet": "KPI", "row_id": "fleet",
                                   "expected_value": 12, "status": "sourced"}]}

    @property
    def row(self):
        return self.model["sheets"][0]["blocks"][0]["rows"][0]

    def build(self):
        write(self.root, "model.json", self.model)
        write(self.root, "metric_register.json", self.reg)
        write(self.root, "selected_observations.json", self.obs)
        write(self.root, "workbook_cell_map.json", self.mapping)
        build_workbook.Builder(self.model).run(self.root / "model.xlsx")

    def check(self, *args):
        return invoke(cell_mapping_check, self.root, self.root / "model.xlsx", "--model", self.root / "model.json", *args)

    def edit_cell(self, value, *, column=3):
        wb = load_workbook(self.root / "model.xlsx")
        row = build_workbook.build_registry(self.model)[0]["KPI"]["fleet"]
        wb["Operating KPIs"].cell(row, column).value = value
        wb.save(self.root / "model.xlsx")
        wb.close()

    def test_saved_value_and_mapping(self):
        self.build()
        self.assertEqual(self.check()[0], 0)
        self.edit_cell(13)
        self.assertEqual(self.check()[0], 1)

    def test_missing_mapping_fails(self):
        self.mapping["cells"] = []
        self.build()
        self.assertEqual(self.check()[0], 1)

    def test_map_cannot_rewrite_evidence(self):
        self.mapping["cells"][0]["expected_value"] = 13
        self.row["values"]["FY2025"] = 13
        self.build()
        self.assertEqual(self.check()[0], 1)

    def test_nd_is_blank_not_zero_or_formula(self):
        self.obs["cells"][0].update(status="ndisclosed", value=None)
        self.mapping["cells"][0].update(status="ndisclosed", expected_value=None)
        self.row["values"] = {}
        self.build()
        self.assertEqual(self.check()[0], 0)
        for value in (0, "N/D", '=IF(1=1,"",0)'):
            self.edit_cell(value)
            self.assertEqual(self.check()[0], 1)

    def test_range_is_text_never_midpoint(self):
        self.obs["cells"][0].update(value=None, value_kind="range", range={"lower": 10, "upper": 20}, reported_text="10–20")
        self.mapping["cells"][0].update(value_kind="range", expected_value="10–20")
        self.row["values"]["FY2025"] = "10–20"
        self.build()
        self.assertEqual(self.check()[0], 0)
        self.edit_cell(15)
        self.assertEqual(self.check()[0], 1)

    def test_approx_qualifier_survives(self):
        self.obs["cells"][0].update(value_kind="approx", reported_text="approximately 12")
        self.mapping["cells"][0]["value_kind"] = "approx"
        self.row["note"] = "FY2025: approximately 12"
        self.build()
        self.assertEqual(self.check()[0], 0)
        self.edit_cell(None, column=2)
        self.assertEqual(self.check()[0], 1)

    def test_formula_without_cache_blocks(self):
        self.row.update(type="calc", expr="12")
        self.row.pop("values")
        self.build()
        self.assertEqual(self.check()[0], 3)

    def test_wrong_period_header_fails(self):
        self.build()
        wb = load_workbook(self.root / "model.xlsx")
        wb["Operating KPIs"].cell(build_workbook.HDR_LABEL_ROW, 3).value = "FY2024"
        wb.save(self.root / "model.xlsx")
        wb.close()
        self.assertEqual(self.check()[0], 1)

    def test_unified_pending_guidance_is_mapped_and_blocked(self):
        self.reg["metrics"][0]["kind"] = "guidance"
        self.obs["cells"][0].update(status="pending", value=None)
        self.mapping["cells"][0].update(status="pending", expected_value=None)
        self.row["values"] = {}
        self.build()
        code, text = self.check()
        self.assertEqual(code, 3, text)
        self.assertNotIn("out-of-scope", text)

    def test_evaluated_copy_cannot_change_other_inputs(self):
        self.build()
        wb = load_workbook(self.root / "model.xlsx")
        wb["Operating KPIs"]["Z100"] = 999
        wb.save(self.root / "recalc.xlsx")
        wb.close()
        # Additive data outside the source's dimension is a stale/changed copy too.
        code, text = self.check("--evaluated", self.root / "recalc.xlsx")
        self.assertEqual(code, 1, text)

    def test_note_only_missing_mapping_fails(self):
        self.reg["metrics"][0]["scope"] = "note"
        self.mapping["cells"] = []
        self.build()
        self.assertEqual(self.check()[0], 1)


if __name__ == "__main__":
    unittest.main()
