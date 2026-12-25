#!/usr/bin/env python3
"""Focused synthetic tests for reviewed continuity, basis guards, and bounded QA.

Run: python3 tests/test_presentation_updates.py
These tests do not establish financial source truth or actual mapping review.
"""
import copy
import io
import json
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import build_workbook as bw
import presentation_check as pc
import verify_model as vm
import workbook_check as wc
from openpyxl import load_workbook


def fixture():
    return {
        "company": {"name": "Continuity Co", "ticker": "CNT", "currency": "USD",
                    "units": "$ in millions", "model_date": "2026-09-12"},
        "periods": {"annual": [{"label": "FY2024", "end": "Dec-24"},
                                {"label": "FY2025", "end": "Dec-25"}],
                    "quarterly": [], "scrap_cols": 1},
        "sheets": [{"name": "Income Statement", "short": "IS", "kind": "statement",
                    "blocks": [{"title": "Income statement", "rows": [
                        {"id": "revenue", "label": "Revenue", "values": {"FY2024": 100, "FY2025": 120}},
                        {"id": "old_cost", "label": "Historical operating costs", "values": {"FY2024": -60},
                         "applicable_periods": ["FY2024"]},
                        {"id": "new_cost", "label": "Operating costs", "values": {"FY2025": -70},
                         "applicable_periods": ["FY2025"]},
                    ]}]},
                   {"name": "Sources", "kind": "table", "table": [
                       ["Source", {"text": "Annual report", "url": "https://example.com/annual"}],
                       ["Limitation", "Illustrative fixture"]]}]}


def manifest(period="FY2024"):
    captions = ["Net sales", "Costs"] if period == "FY2024" else ["Revenues", "Operating costs"]
    ids = ["revenue", "old_cost"] if period == "FY2024" else ["revenue", "new_cost"]
    display = ["Revenue", "Historical operating costs"] if period == "FY2024" else ["Revenue", "Operating costs"]
    return {"mode": "mapped_continuous", "statement": "Income Statement", "period": period,
            "blocks": [{"name": "face", "captions": captions}],
            "mappings": [{"source_block": "face", "source_index": i, "source_caption": cap,
                          "row_id": rid, "display_caption": label, "reviewed": True,
                          "evidence": "Annual report p. 2; same definition and reporting perimeter"}
                         for i, (cap, rid, label) in enumerate(zip(captions, ids, display))],
            "display_order": ids}


class Updates(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.model = fixture()
        self.mj = self.root / "model.json"
        self.xlsx = self.root / "model.xlsx"

    def build(self):
        self.mj.write_text(json.dumps(self.model))
        builder = bw.Builder(self.model)
        builder.run(self.xlsx)
        return builder

    def actual(self, period="FY2024"):
        target = self.root / (period + ".json")
        with redirect_stdout(io.StringIO()):
            self.assertEqual(wc.dump_rows(self.mj, self.xlsx, "Income Statement", period,
                                          None, target, mapped=True), 0)
        return json.loads(target.read_text())

    def check_mapping(self, actual, expected):
        with redirect_stdout(io.StringIO()):
            return pc.mapped_check(actual, expected)

    def rows(self):
        return self.model["sheets"][0]["blocks"][0]["rows"]

    def test_renamed_identity_and_added_historical_rows_remain_continuous(self):
        self.build()
        for period in ("FY2024", "FY2025"):
            actual = self.actual(period)
            self.assertEqual(self.check_mapping(actual, manifest(period)), 0)
            self.assertEqual(len(actual["rows"]), 2)  # inactive historical row omitted
        self.assertEqual(load_workbook(self.xlsx)[bw.ROW_MAP_SHEET].sheet_state, "veryHidden")

    def test_deleted_saved_numeric_cell_is_an_omission(self):
        b = self.build()
        wb = load_workbook(self.xlsx)
        wb["Income Statement"].cell(b.registry["IS"]["old_cost"], b.layout.col_of["FY2024"]).value = None
        wb.save(self.xlsx)
        self.assertEqual(self.check_mapping(self.actual(), manifest()), 1)

    def test_changed_saved_caption_is_detected(self):
        b = self.build()
        wb = load_workbook(self.xlsx)
        wb["Income Statement"].cell(b.registry["IS"]["revenue"], 1).value = "Unreviewed caption"
        wb.save(self.xlsx)
        self.assertEqual(self.check_mapping(self.actual(), manifest()), 1)

    def test_unreviewed_mapping_is_rejected(self):
        self.build()
        expected = manifest()
        expected["mappings"][0]["reviewed"] = False
        self.assertEqual(self.check_mapping(self.actual(), expected), 2)

    def test_repeated_source_occurrence_is_not_an_invented_second_source(self):
        self.build()
        expected = manifest()
        expected["mappings"][1]["source_index"] = 0
        expected["mappings"][1]["source_caption"] = "Net sales"
        self.assertEqual(self.check_mapping(self.actual(), expected), 1)

    def test_multiple_disclosed_rows_cannot_collapse_to_one_row(self):
        self.build()
        expected = manifest()
        expected.pop("display_order")
        expected["mappings"][1]["row_id"] = "revenue"
        self.assertEqual(self.check_mapping(self.actual(), expected), 1)

    def test_empty_filed_caption_slot_remains_a_real_occurrence(self):
        self.rows()[1]["label"] = ""
        self.build()
        expected = manifest()
        expected["blocks"][0]["captions"][1] = ""
        expected["mappings"][1].update(source_caption="", display_caption="")
        self.assertEqual(self.check_mapping(self.actual(), expected), 0)

    def test_saved_row_id_tampering_is_detected(self):
        self.build()
        wb = load_workbook(self.xlsx)
        wb[bw.ROW_MAP_SHEET]["B2"] = "replacement"
        wb.save(self.xlsx)
        with self.assertRaisesRegex(ValueError, "bindings differ"):
            self.actual()

    def test_noncomparable_source_suppresses_growth_and_records_reason(self):
        self.rows()[0].update(comparable_prev={"FY2025": False},
                              comparability_reasons={"FY2025": "Carve-out replaced parent-segment scope; no recast"})
        self.rows().append({"id": "growth", "label": "Revenue growth", "type": "growth_yoy", "of": "revenue"})
        b = self.build()
        cell = load_workbook(self.xlsx)["Income Statement"].cell(b.registry["IS"]["growth"], b.layout.col_of["FY2025"])
        self.assertIsNone(cell.value)
        self.assertIn("Carve-out", cell.comment.text)
        self.assertIsNone(vm.Evaluator(self.model).value("IS", "growth", "FY2025"))

    def test_noncomparable_without_reason_fails_before_build(self):
        self.rows()[0]["comparable_prev"] = {"FY2025": False}
        with self.assertRaisesRegex(ValueError, "comparability_reasons"):
            self.build()

    def test_period_formula_and_link_overrides_keep_totals_continuous(self):
        self.rows().extend([
            {"id": "cost", "label": "Selected costs", "type": "link", "ref": "new_cost",
             "period_ref": {"FY2024": "old_cost"}},
            {"id": "profit", "label": "Profit", "type": "calc", "expr": "{revenue}+{new_cost}",
             "period_expr": {"FY2024": "{revenue}+{old_cost}"}, "missing_policy": "strict"}])
        self.build()
        ev = vm.Evaluator(self.model)
        self.assertEqual([ev.value("IS", "profit", p) for p in ev.annual], [40, 50])
        self.assertEqual([ev.value("IS", "cost", p) for p in ev.annual], [-60, -70])

    def test_null_period_override_is_unavailable_and_off_grid_override_rejected(self):
        self.rows().append({"id": "profit", "label": "Profit", "type": "calc", "expr": "{revenue}",
                            "period_expr": {"FY2024": None}})
        b = self.build()
        self.assertIsNone(vm.Evaluator(self.model).value("IS", "profit", "FY2024"))
        self.assertIsNone(load_workbook(self.xlsx)["Income Statement"].cell(b.registry["IS"]["profit"], b.layout.col_of["FY2024"]).value)
        self.rows()[-1]["period_expr"]["FY1999"] = "{revenue}"
        with self.assertRaisesRegex(ValueError, "period labels"):
            self.build()

    def test_strict_missing_guard_matches_evaluator_and_text_is_not_numeric(self):
        self.rows().extend([
            {"id": "range", "label": "Reported range", "values": {"FY2024": "100–120"}},
            {"id": "calc", "label": "Ratio", "type": "calc", "expr": "{revenue}/{range}", "missing_policy": "strict"}])
        b = self.build()
        ev = vm.Evaluator(self.model)
        self.assertIsNone(ev.value("IS", "range", "FY2024"))
        self.assertIsNone(ev.value("IS", "calc", "FY2024"))
        formula = load_workbook(self.xlsx)["Income Statement"].cell(b.registry["IS"]["calc"], b.layout.col_of["FY2024"]).value
        self.assertIn(')<2,"",', formula)

    def test_ordinary_divide_by_zero_fails_early(self):
        self.rows().append({"id": "bad", "label": "Ordinary bad formula", "type": "calc", "expr": "{revenue}/0"})
        vm.failures.clear()
        with redirect_stdout(io.StringIO()):
            vm.numeric_checks(self.model)
        self.assertTrue(any("ZeroDivisionError" in f for f in vm.failures))

    def test_all_unavailable_check_never_claims_a_tie(self):
        self.rows().extend([{"id": "missing", "label": "Undisclosed", "values": {}},
                            {"id": "tie", "label": "Unavailable tie", "type": "check", "expr": "{missing}-{missing}"}])
        vm.failures.clear()
        output = io.StringIO()
        with redirect_stdout(output):
            vm.numeric_checks(self.model)
        self.assertTrue(any("no numeric result" in f for f in vm.failures))
        self.assertNotIn("all periods tie", output.getvalue())

    def test_table_rows_typo_cannot_silently_emit_an_empty_sheet(self):
        sheet = self.model["sheets"][1]
        sheet["rows"] = sheet.pop("table")
        with self.assertRaisesRegex(ValueError, "table sheets use 'table', not 'rows'"):
            self.build()

    def test_table_requires_an_explicit_list(self):
        sheet = self.model["sheets"][1]
        for malformed in (None, {}, "Source and limitation"):
            with self.subTest(table=malformed):
                sheet["table"] = malformed
                with self.assertRaisesRegex(ValueError, "requires a 'table' list"):
                    self.build()
        sheet.pop("table")
        with self.assertRaisesRegex(ValueError, "requires a 'table' list"):
            self.build()

    def test_table_source_link_and_limitations_survive_saved_fidelity(self):
        self.build()
        with redirect_stdout(io.StringIO()):
            self.assertEqual(wc.check_workbook(self.mj, self.xlsx, None), 0)
        wb = load_workbook(self.xlsx)
        wb["Sources"]["B5"] = "Deleted limitation"
        wb["Sources"]["B4"].hyperlink = "https://example.com/wrong"
        wb.save(self.xlsx)
        with redirect_stdout(io.StringIO()):
            self.assertEqual(wc.check_workbook(self.mj, self.xlsx, None), 1)

    def test_recalc_timeout_is_bounded_isolated_and_recorded_as_limited(self):
        self.build()
        record = self.root / "verification.json"
        record.write_text(json.dumps({"xlsx_sha256": wc.sha256(self.xlsx)}))
        with patch.dict("os.environ", {"WORKBOOK_CHECK_SOFFICE": sys.executable}), \
             patch.object(wc.subprocess, "run", side_effect=subprocess.TimeoutExpired("soffice", 7)) as run, \
             redirect_stdout(io.StringIO()):
            self.assertEqual(wc.recalc_scan(self.xlsx, record, timeout_seconds=7), 3)
        self.assertEqual(run.call_args.kwargs["timeout"], 7)
        self.assertTrue(any(a.startswith("-env:UserInstallation=file:") for a in run.call_args.args[0]))
        self.assertEqual(json.loads(record.read_text())["recalc_scan"]["result"], "limited")

    def test_no_engine_cannot_preserve_stale_pass_record(self):
        self.build()
        record = self.root / "verification.json"
        record.write_text(json.dumps({"xlsx_sha256": wc.sha256(self.xlsx), "recalc_scan": {"result": "pass"}}))
        with patch.dict("os.environ", {"WORKBOOK_CHECK_SOFFICE": "/not/installed/soffice"}), redirect_stdout(io.StringIO()):
            self.assertEqual(wc.recalc_scan(self.xlsx, record), 3)
        self.assertEqual(json.loads(record.read_text())["recalc_scan"]["result"], "limited")


if __name__ == "__main__":
    unittest.main(verbosity=2)
