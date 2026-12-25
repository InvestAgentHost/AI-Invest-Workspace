"""Bounded-checkpoint integration tests; synthetic sources, no issuer audit."""
import copy
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import test_pipeline as fixture
import model_pipeline as pipeline
import stage_workbook
from openpyxl import load_workbook


class StageTests(unittest.TestCase):
    setUp = fixture.PipelineTests.setUp
    record = fixture.PipelineTests.record
    persist = fixture.PipelineTests.persist

    def checkpoint(self):
        return stage_workbook.checkpoint(self.root, self.root / "layout.json", "core", "Statements first")

    def hashes(self):
        return {str(p.relative_to(self.root)): pipeline.digest(p)
                for p in self.root.rglob("*") if p.is_file() and "outputs" not in p.parts}

    def last_manifest(self):
        paths = sorted((self.root / "outputs" / "checkpoints").glob("*/phase_manifest.json"))
        self.assertTrue(paths)
        return pipeline.read(paths[-1])

    def test_unlaid_conflicting_kpi_does_not_block_and_master_untouched(self):
        metric = copy.deepcopy(self.metric)
        metric.update(metric_id="unlaid.kpi", scope="kpi")
        self.reg["metrics"].append(metric)
        self.observations += [self.record("FY2025", n, metric_id="unlaid.kpi", observation_id=f"kpi-{n}") for n in (4, 5)]
        self.persist()
        before = self.hashes()
        result = self.checkpoint()
        self.assertIn(result["status"], {"working_checked", "working_limited"}, result)
        self.assertEqual(self.hashes(), before)
        self.assertFalse(result["final"])
        self.assertEqual(result["deferred"][0]["metric_id"], "unlaid.kpi")
        self.assertEqual(set(result["deferred_observation_ids"]), {"kpi-4", "kpi-5"})
        self.assertEqual([c["script"] for c in result["checks"]],
                         ["build_workbook.py", "verify_model.py", "workbook_check.py", "cell_mapping_check.py"])
        wb = load_workbook(result["workbook"])
        self.assertTrue(any("NOT FINAL" in str(wb["Cover"].cell(r, 2).value) for r in range(8, 14)), "said at the top of the Cover")
        text = " ".join(str(c.value) for row in wb["Cover"] for c in row if c.value is not None)
        detail = " ".join(str(c.value) for row in wb["Checkpoint Scope"] for c in row if c.value is not None)
        self.assertIn("unlaid.kpi", detail)
        self.assertIn("FY2024", text)
        self.assertIn("independent source", text)
        wb.close()

    def test_in_scope_conflict_fails_with_manifest_and_preserves_previous(self):
        first = self.checkpoint()
        workbook = Path(first["workbook"])
        sha = pipeline.digest(workbook)
        self.observations.append(self.record("FY2025", 119, observation_id="conflict"))
        self.persist()
        with self.assertRaisesRegex(ValueError, "source conflicts.*failure manifest"):
            self.checkpoint()
        self.assertEqual(self.last_manifest()["status"], "working_issues")
        self.assertEqual(pipeline.digest(workbook), sha)

    def test_bad_financial_check_is_issues(self):
        self.layout["sheets"][0]["blocks"][0]["rows"][-1]["expr"] = "{revenue}-1"
        self.persist()
        result = self.checkpoint()
        self.assertEqual(result["status"], "working_issues")
        self.assertEqual(next(c for c in result["checks"] if c["script"] == "verify_model.py")["exit_code"], 2)

    def test_selected_pending_input_is_limited_not_checked(self):
        self.observations = self.observations[:1]
        self.persist()
        result = self.checkpoint()
        self.assertEqual(result["status"], "working_limited", result)
        self.assertEqual(result["scope"]["unresolved_selected_cells"][0]["period"], "FY2025")

    def test_required_missing_operand_limits_but_never_waives_numeric_error(self):
        metric = copy.deepcopy(self.metric)
        metric.update(metric_id="required.expense", name="Expense")
        self.reg["metrics"].append(metric)
        rows = self.layout["sheets"][0]["blocks"][0]["rows"]
        rows.insert(1, {"id": "expense", "label": "Expense", "type": "input", "metric_id": metric["metric_id"]})
        rows[-1]["expr"] = "{revenue}-{expense}"
        self.persist()
        result = self.checkpoint()
        self.assertEqual(result["status"], "working_limited", result)
        unavailable = next(c for c in result["checks"] if c["script"] == "verify_model.py")
        self.assertIn("limitation", unavailable)
        rows.append({"id": "real_error", "type": "check", "label": "Real numeric error", "expr": "{revenue}-1"})
        self.persist()
        result = self.checkpoint()
        self.assertEqual(result["status"], "working_issues", result)

    def test_empty_shell_rejected(self):
        self.observations = []
        self.persist()
        with self.assertRaisesRegex(ValueError, "empty shell rejected"):
            self.checkpoint()
        self.assertIsNone(self.last_manifest()["workbook"])

    def test_period_exclusion_kept_and_outside_conflict_deferred(self):
        self.layout["periods"]["annual"] = self.layout["periods"]["annual"][:1]
        self.observations.append(self.record("FY2025", 119, observation_id="outside-conflict"))
        self.persist()
        result = self.checkpoint()
        self.assertIn(result["status"], {"working_checked", "working_limited"})
        self.assertEqual(result["deferred"][0]["periods"], ["FY2025"])
        self.assertEqual(result["scope"]["original_requested_annual_years"], 2)
        self.assertEqual(pipeline.read(self.raw / "metric_register.json")["metrics"][0]["applicable_periods"], ["FY2024", "FY2025"])
        self.assertEqual(pipeline.read(Path(result["run"]) / "model.json")["company"]["requested_annual_years"], 1)

    def test_unknown_input_reference_and_sheet_kind_rejected(self):
        self.layout["sheets"][0]["kind"] = "typo"
        self.persist()
        with self.assertRaisesRegex(ValueError, "invalid sheet kind"):
            self.checkpoint()
        self.layout["sheets"][0]["kind"] = "statement"
        self.layout["sheets"][0]["blocks"][0]["rows"][-1]["expr"] = "{unknown}-{revenue}"
        self.persist()
        with self.assertRaisesRegex(ValueError, "unknown input/formula reference"):
            self.checkpoint()

    def test_malformed_jsonl_never_silently_skipped(self):
        with (self.raw / "observations" / "batch.jsonl").open("a") as f:
            f.write('{"unfinished":')
        with self.assertRaisesRegex(ValueError, "malformed JSONL"):
            self.checkpoint()
        self.assertEqual(self.last_manifest()["status"], "working_issues")

    def test_cached_paths_resolve_from_snapshot_and_hashes_checked(self):
        source = self.root / "original.txt"
        source.write_text("Synthetic immutable source")
        pipeline.cache(self.root, "filing", source)
        result = self.checkpoint()
        doc = pipeline.read(Path(result["run"]) / "raw" / "document_plan.json")["documents"][0]
        self.assertTrue(Path(doc["cached_path"]).is_absolute())
        self.assertEqual(pipeline.digest(doc["cached_path"]), doc["sha256"])
        Path(doc["cached_path"]).write_text("corrupted")
        with self.assertRaisesRegex(ValueError, "Source cache changed"):
            self.checkpoint()

    def test_selected_basis_and_unit_remain_strict(self):
        self.observations[0]["basis_id"] = "unreviewed-basis"
        self.persist()
        with self.assertRaisesRegex(ValueError, "incompatible basis_id"):
            self.checkpoint()
        self.observations[0]["basis_id"] = self.metric["basis_id"]
        self.observations[0]["unit"] = "USD thousands"
        self.persist()
        with self.assertRaisesRegex(ValueError, "no reviewed conversion"):
            self.checkpoint()

    def test_unstarted_schedules_explicitly_deferred_without_fake_na(self):
        self.reg.pop("kpi_na", None)
        self.reg.pop("note_detail_na", None)
        self.persist()
        result = self.checkpoint()
        self.assertEqual({s["scope"] for s in result["deferred_scopes"]}, {"kpi", "balance_sheet_notes"})
        self.assertTrue(all(s["status"] == "pending" for s in result["deferred_scopes"]))
        self.assertEqual(result["deferred"], [])
        wb = load_workbook(result["workbook"])
        cover = " ".join(str(c.value) for row in wb["Cover"] for c in row if c.value is not None)
        self.assertIn("balance_sheet_notes", cover)
        wb.close()
        subset = pipeline.read(Path(result["run"]) / "raw" / "metric_register.json")
        self.assertNotIn("kpi_na", subset)
        self.assertNotIn("note_detail_na", subset)

    def test_later_master_observations_do_not_invalidate_captured_workbook(self):
        original_call = pipeline.call
        def grow_after_capture(script, *args, **kwargs):
            result = original_call(script, *args, **kwargs)
            if script == "build_workbook.py":
                later = self.record("FY2025", 999, observation_id="later-research")
                (self.raw / "observations" / "later.jsonl").write_text(json.dumps(later) + "\n")
                pipeline.write(self.raw / "execution_state.json", {"progress": "another worker advanced"})
            return result
        with patch.object(pipeline, "call", side_effect=grow_after_capture):
            result = self.checkpoint()
        expected = "working_checked" if pipeline.preflight()["soffice"] else "working_limited"
        self.assertEqual(result["status"], expected, result)
        self.assertIn(str((self.raw / "observations" / "later.jsonl").resolve()), result["later_master_input_drift"])
        self.assertNotIn(str((self.raw / "execution_state.json").resolve()), result["master_input_hashes"])
        cells = pipeline.read(Path(result["run"]) / "raw" / "selected_observations.json")["cells"]
        self.assertEqual(next(c["value"] for c in cells if c["period"] == "FY2025"), 120)

    def test_retained_source_change_after_capture_fails(self):
        source = self.root / "original.txt"
        source.write_text("Synthetic immutable source")
        pipeline.cache(self.root, "filing", source)
        doc = pipeline.read(self.raw / "document_plan.json")["documents"][0]
        cached = self.root / doc["cached_path"]
        original_call = pipeline.call
        def corrupt_after_capture(script, *args, **kwargs):
            result = original_call(script, *args, **kwargs)
            if script == "build_workbook.py":
                cached.write_text("changed after capture")
            return result
        with patch.object(pipeline, "call", side_effect=corrupt_after_capture):
            result = self.checkpoint()
        self.assertEqual(result["status"], "working_issues")
        self.assertIn("Retained source bytes changed", result["error"])

    def test_master_drift_during_capture_is_rejected(self):
        original_write = pipeline.write
        def grow_during_capture(path, value):
            original_write(path, value)
            if Path(path).name == "document_plan.json" and Path(path).parent != self.raw:
                later = self.record("FY2025", 999, observation_id="during-capture")
                (self.raw / "observations" / "during.jsonl").write_text(json.dumps(later) + "\n")
        with patch.object(pipeline, "write", side_effect=grow_during_capture):
            with self.assertRaisesRegex(ValueError, "changed during snapshot capture"):
                self.checkpoint()
        self.assertEqual(self.last_manifest()["checks"], [])

    def test_build_timeout_never_returns_partial_file_as_workbook(self):
        def timeout(script, arguments, log, env, **kwargs):
            self.assertEqual(script, "build_workbook.py")
            Path(arguments[1]).write_bytes(b"partial workbook bytes")
            Path(log).write_text("TIMEOUT: build did not finish")
            return {"script": script, "exit_code": 3, "seconds": 60, "log": Path(log).name}
        with patch.object(pipeline, "call", side_effect=timeout):
            result = self.checkpoint()
        self.assertEqual(result["status"], "working_issues")
        self.assertIsNone(result["workbook"])
        self.assertNotIn("workbook_sha256", result)
        self.assertEqual(len(result["checks"]), 1)
        self.assertIn("generation failed or timed out", result["error"])

    def test_generated_metadata_wraps_without_losing_text_styles_or_numbers(self):
        text = "Long scope explanation with many periods and source boundaries. " * 5 + "历史财务口径说明" * 10
        styled = {"text": text, "bold": True, "fill": "FFF2CC"}
        rows = stage_workbook._wrap_metadata([[styled, 1234567890]], [30, 70])
        self.assertGreater(len(rows), 1)
        self.assertEqual("".join(row[0]["text"] for row in rows), text)
        self.assertTrue(all(row[0]["bold"] and row[0]["fill"] == "FFF2CC" for row in rows))
        self.assertEqual(rows[0][1], 1234567890)
        self.assertTrue(all(row[1] == "" for row in rows[1:]))

    @unittest.skipUnless(pipeline.preflight()["soffice"], "LibreOffice unavailable; mechanical limitation already covered")
    def test_real_engine_smoke(self):
        result = self.checkpoint()
        self.assertEqual(result["status"], "working_checked", result)
        self.assertTrue(all(c["exit_code"] == 0 for c in result["checks"]))
        self.assertTrue((Path(result["run"]) / "verification.json").is_file())


if __name__ == "__main__":
    unittest.main()
