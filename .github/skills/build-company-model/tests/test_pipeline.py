"""Synthetic workflow tests: provenance, source selection, incremental safety.

No real issuer sources or real-source-completeness claims are involved.
"""
import copy
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import model_pipeline as pipeline
from openpyxl import load_workbook


class PipelineTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        pipeline.init(self.root)
        self.raw = self.root / "raw"
        self.plan = {"documents": [{"id": "filing", "status": "reviewed", "category": "filing", "url": "https://issuer.example/filing"},
                                    {"id": "deck", "status": "reviewed", "category": "deck", "url": "https://issuer.example/deck"}]}
        self.metric = {"metric_id": "spinco.revenue.actual.v1", "name": "Revenue", "scope": "statement",
                       "segment": "company-level", "kind": "actual", "measurement_type": "flow", "unit": "USD millions",
                       "basis_id": "spinco-carveout-v1", "definition": "Carve-out revenue", "scope_basis": "two disclosed annuals",
                       "applicable_periods": ["FY2024", "FY2025"]}
        self.reg = {"metrics": [self.metric],
                    "kpi_na": {"basis": "Synthetic company discloses no separate operating metrics", "evidence": [{"doc_id": "filing", "locator": "all sections"}]},
                    "note_detail_na": {"basis": "Synthetic fixture has no disaggregated balance-sheet line", "evidence": [{"doc_id": "filing", "locator": "all notes"}]}}
        self.observations = [self.record("FY2024", 100), self.record("FY2025", 120)]
        self.layout = {"company": {"name": "Synthetic Spinco", "ticker": "TEST", "currency": "USD", "units": "$ in millions", "requested_annual_years": 2},
                       "periods": {"annual": [{"label": "FY2024", "end": "Dec-24"}, {"label": "FY2025", "end": "Dec-25"}], "quarterly": [], "scrap_cols": 5},
                       "sheets": [{"name": "Income Statement", "short": "IS", "kind": "statement", "blocks": [{"title": "INCOME STATEMENT", "rows": [
                           {"id": "revenue", "label": "Revenue", "type": "input", "metric_id": self.metric["metric_id"]},
                           {"id": "growth", "label": "Revenue growth", "type": "growth_yoy", "of": "revenue", "fmt": "pct"},
                           {"id": "tie", "label": "Check", "type": "check", "expr": "{revenue}-{revenue}"}]}]}]}
        self.persist()

    def record(self, period, value, **changes):
        rec = {"observation_id": "filing-" + period, "metric_id": self.metric["metric_id"], "period": period,
               "status": "sourced", "value": value, "basis_id": self.metric["basis_id"], "kind": "actual",
               "measurement_type": "flow", "unit": "USD millions", "source": {"doc_id": "filing", "locator": "table 1"}}
        rec.update(changes)
        return rec

    def persist(self):
        pipeline.write(self.raw / "document_plan.json", self.plan)
        pipeline.write(self.raw / "metric_register.json", self.reg)
        (self.raw / "observations" / "batch.jsonl").write_text("".join(json.dumps(r) + "\n" for r in self.observations))
        pipeline.write(self.root / "layout.json", self.layout)

    def assemble(self):
        pipeline.merge(self.root)
        return pipeline.assemble(self.root, self.root / "layout.json")

    def test_assemble_values_and_cell_homes(self):
        result = self.assemble()
        self.assertEqual(result["mapped_cells"], 2)
        model = pipeline.read(self.root / "model.json")
        rows = model["sheets"][0]["blocks"][0]["rows"]
        self.assertEqual(rows[0]["values"], {"FY2024": 100, "FY2025": 120})
        self.assertEqual(rows[-1]["missing_policy"], "strict")
        self.assertIn("Sources:\nFY2024, FY2025: ", rows[0]["note"])       # one line per document and table
        self.assertIn("table 1", rows[0]["note"])

    def test_same_basis_conflict_requires_review_and_preserves_prior(self):
        self.assemble()
        old = (self.raw / "selected_observations.json").read_bytes()
        self.observations.append(self.record("FY2025", 119, observation_id="deck-2025", source={"doc_id": "deck", "locator": "slide 3"}))
        self.persist()
        with self.assertRaisesRegex(ValueError, "source conflicts"):
            pipeline.merge(self.root)
        self.assertEqual((self.raw / "selected_observations.json").read_bytes(), old)
        pipeline.write(self.raw / "selections.json", {"selections": [{"metric_id": self.metric["metric_id"], "period": "FY2025", "observation_id": "filing-FY2025", "evidence_reason": "Synthetic later deck has a rounded figure; filed exact table governs"}]})
        pipeline.merge(self.root)
        self.assertEqual(pipeline.read(self.raw / "selected_observations.json")["cells"][1]["value"], 120)

    def test_parent_segment_cannot_fill_carveout(self):
        self.observations[0]["basis_id"] = "parent-segment"
        self.persist()
        with self.assertRaisesRegex(ValueError, "incompatible basis_id"):
            pipeline.merge(self.root)

    def test_change_amount_and_period_are_not_silent_aliases(self):
        self.observations[0]["measurement_type"] = "rate"
        self.persist()
        with self.assertRaisesRegex(ValueError, "measurement_type"):
            pipeline.merge(self.root)
        self.observations[0]["measurement_type"] = "flow"
        self.observations[0]["period"] = "6M24"
        self.persist()
        with self.assertRaisesRegex(ValueError, "outside accepted"):
            pipeline.merge(self.root)

    def test_only_explicit_unit_conversion(self):
        self.observations[0].update(unit="USD", value=100_000_000)
        self.persist()
        with self.assertRaisesRegex(ValueError, "no reviewed conversion"):
            pipeline.merge(self.root)
        self.metric["unit_conversions"] = {"USD": {"factor": 0.000001, "reason": "Currency amounts displayed in millions"}}
        self.persist()
        self.assemble()
        self.assertEqual(pipeline.read(self.raw / "selected_observations.json")["cells"][0]["value"], 100)

    def test_unavailable_is_blank_and_requires_real_checks(self):
        self.observations[0].update(status="ndisclosed", value=None, checks=[{"doc_id": "filing", "by": "reader-a"}, {"doc_id": "deck", "by": "reader-b"}])
        self.persist()
        self.assemble()
        row = pipeline.read(self.root / "model.json")["sheets"][0]["blocks"][0]["rows"][0]
        self.assertNotIn("FY2024", row["values"])
        self.observations[0]["checks"][1]["by"] = "reader-a"
        self.persist()
        with self.assertRaisesRegex(ValueError, "distinct reviewers"):
            pipeline.merge(self.root)

    def test_ranges_have_no_midpoint(self):
        self.observations[0].update(value=None, value_kind="range", range={"lower": 90, "upper": 110}, reported_text="90–110")
        self.persist()
        self.assemble()
        row = pipeline.read(self.root / "model.json")["sheets"][0]["blocks"][0]["rows"][0]
        self.assertEqual(row["values"]["FY2024"], "90–110")
        self.observations[0]["value"] = 100
        self.persist()
        with self.assertRaisesRegex(ValueError, "invent a scalar"):
            pipeline.merge(self.root)

    def test_immutable_cache_and_review_status(self):
        self.plan["documents"][0]["status"] = "outstanding"
        self.persist()
        source = self.root / "source.txt"
        source.write_text("Synthetic original filing")
        one = pipeline.cache(self.root, "filing", source)
        self.assertFalse(one["reused"])
        self.assertEqual(one["status"], "outstanding")
        self.assertTrue(pipeline.cache(self.root, "filing", source)["reused"])
        source.write_text("Synthetic amended filing")
        with self.assertRaisesRegex(ValueError, "immutable"):
            pipeline.cache(self.root, "filing", source)

    def test_changes_require_merge_and_assemble(self):
        self.assemble()
        self.observations[1]["value"] = 121
        self.persist()
        with self.assertRaisesRegex(ValueError, "rerun merge"):
            pipeline.assemble(self.root, self.root / "layout.json")

    def test_no_retyped_or_duplicate_source_homes(self):
        self.layout["sheets"][0]["blocks"][0]["rows"].append({"id": "untracked", "type": "input", "values": {"FY2025": 10}})
        self.persist()
        pipeline.merge(self.root)
        with self.assertRaisesRegex(ValueError, "need metric_id"):
            pipeline.assemble(self.root, self.root / "layout.json")

    def test_attaching_review_does_not_invalidate_numerics(self):
        self.assemble()
        before = pipeline.input_fingerprint(self.root)
        pipeline.write(self.raw / "new_audit_receipt.json", {"scope": "synthetic observation review"})
        self.assertEqual(before, pipeline.input_fingerprint(self.root))

    def test_point_cannot_also_have_bound(self):
        self.observations[0]["bound"] = {"operator": ">", "value": 50}
        self.persist()
        with self.assertRaisesRegex(ValueError, "also carries"):
            pipeline.merge(self.root)

    def test_versioned_build_and_unchanged_cache(self):
        self.assemble()
        first = pipeline.build(self.root)
        self.assertFalse(first["reused"])
        self.assertNotEqual(first["status"], "draft_issues", first)
        self.assertTrue(pipeline.build(self.root)["reused"])
        self.assertTrue(pipeline.status(self.root)["inputs_and_workbook_unchanged"])
        path = Path(first["run"]) / "model.xlsx"
        wb = load_workbook(path)
        wb["Income Statement"]["C1"] = "User change"
        wb.save(path)
        wb.close()
        self.assertEqual(pipeline.status(self.root)["status"], "stale")
        second = pipeline.build(self.root)
        self.assertFalse(second["reused"])
        self.assertNotEqual(second["run"], first["run"])
        self.assertTrue(path.exists())

    def test_plan_receipt_refresh_reuses_workbook_and_only_reruns_evidence(self):
        self.assemble()
        first = pipeline.build(self.root)
        original = (Path(first["run"]) / "model.xlsx").read_bytes()
        self.plan["documents"][0]["review_receipt"] = "additional reviewed-scope receipt"
        pipeline.write(self.raw / "document_plan.json", self.plan)
        pipeline.require_current_merge(self.root)
        self.assertEqual(pipeline.status(self.root)["status"], "stale_evidence")
        with patch.object(pipeline, "call", wraps=pipeline.call) as calls:
            second = pipeline.build(self.root)
        self.assertTrue(second["reused"])
        self.assertTrue(second["evidence_refreshed"])
        self.assertEqual(first["run"], second["run"])
        self.assertEqual(original, (Path(second["run"]) / "model.xlsx").read_bytes())
        # evidence-only refresh: the grid audit (plan review status), the disclosure inventory,
        # the standard items and both coverage gates
        self.assertEqual([c.args[0] for c in calls.call_args_list],
                         ["pictures.py", "document_types.py", "schedules.py", "grid_audit.py", "blank_recheck.py", "disclosure_inventory.py", "required_items.py", "coverage_check.py", "coverage_check.py"])
        self.assertNotEqual(first["evidence_fingerprint"], second["evidence_fingerprint"])

    def test_missing_saved_model_invalidates_cache_and_rebuilds(self):
        self.assemble()
        first = pipeline.build(self.root)
        path = Path(first["run"]) / "model.json"
        path.write_text('{}')
        self.assertEqual(pipeline.status(self.root)["status"], "stale")
        path.unlink()
        self.assertEqual(pipeline.status(self.root)["status"], "stale")
        second = pipeline.build(self.root)
        self.assertFalse(second["reused"])
        self.assertNotEqual(first["run"], second["run"])

    def test_source_eligibility_and_bytes_are_not_administrative_metadata(self):
        self.assemble()
        for key, value in (("status", "outstanding"), ("required", False),
                           ("sha256", "different-source"), ("resolution", {"by": "deck"})):
            changed = copy.deepcopy(self.plan)
            changed["documents"][0][key] = value
            pipeline.write(self.raw / "document_plan.json", changed)
            with self.assertRaisesRegex(ValueError, "rerun merge"):
                pipeline.require_current_merge(self.root)
        pipeline.write(self.raw / "document_plan.json", self.plan)

    def test_phase_manifest_cannot_be_finalized_as_limited(self):
        run = self.root / "outputs" / "checkpoint"
        pipeline.write(run / "phase_manifest.json", {"status": "working_checked"})
        with self.assertRaisesRegex(ValueError, "checkpoint is not a final delivery"):
            pipeline.finalize(self.root, run, self.root / "nonexistent-review.json", "limited")

    def test_final_reviews_must_bind_current_evidence(self):
        self.assemble()
        result = pipeline.build(self.root)
        reviews = self.root / "reviews.json"
        pipeline.write(reviews, {"model_sha256": result["model_sha256"],
                                "workbook_sha256": result["workbook_sha256"],
                                "evidence_fingerprint": "stale"})
        with self.assertRaisesRegex(ValueError, "current evidence_fingerprint"):
            pipeline.finalize(self.root, result["run"], reviews, "limited")


class DefinitionChangePipelineTests(unittest.TestCase):
    """One row, two identities (one per definition), plus a first-reported memo row."""
    record = PipelineTests.record
    persist = PipelineTests.persist
    assemble = PipelineTests.assemble

    def setUp(self):
        PipelineTests.setUp(self)
        self.plan["documents"].append({"id": "old10k", "status": "reviewed", "category": "filing",
                                       "url": "https://issuer.example/old10k"})
        old = dict(self.metric, metric_id="spinco.revenue.actual.v0", basis_id="spinco-gross-v0",
                   definition="Revenue gross of pass-through", applicable_periods=["FY2024"])
        new = dict(self.metric, applicable_periods=["FY2025"])
        memo = dict(self.metric, metric_id="spinco.revenue.first_reported.v0", basis_id="spinco-gross-v0",
                    definition="FY2025 revenue as first reported, gross basis", applicable_periods=["FY2025"])
        self.reg["metrics"] = [old, new, memo]
        self.observations = [
            self.record("FY2024", 100, metric_id=old["metric_id"], basis_id=old["basis_id"],
                        observation_id="old-FY2024"),
            self.record("FY2025", 120),
            self.record("FY2025", 126, metric_id=memo["metric_id"], basis_id=memo["basis_id"],
                        observation_id="memo-FY2025", source={"doc_id": "old10k", "locator": "p. 40"})]
        rows = self.layout["sheets"][0]["blocks"][0]["rows"]
        rows[0] = {"id": "revenue", "label": "Revenue", "type": "input",
                   "metric_ids": [old["metric_id"], new["metric_id"]],
                   "definition_changes": [{"old_basis_through": "FY2024", "old_basis_through_q": None,
                                           "old": "Gross of pass-through", "new": "Net of pass-through",
                                           "source": "FY2025 10-K note 2", "old_basis_row": "revenue_fr"}]}
        rows.insert(1, {"id": "revenue_fr", "label": "Revenue - as first reported (earlier definition)",
                        "type": "input", "memo": True, "basis_memo_of": "revenue",
                        "metric_id": memo["metric_id"]})
        self.persist()

    def test_one_row_two_identities_and_memo(self):
        result = self.assemble()
        self.assertEqual(result["mapped_cells"], 3)
        rows = pipeline.read(self.root / "model.json")["sheets"][0]["blocks"][0]["rows"]
        self.assertEqual(rows[0]["values"], {"FY2024": 100, "FY2025": 120})
        self.assertEqual(rows[1]["values"], {"FY2025": 126})
        from verify_model import Evaluator
        ev = Evaluator(pipeline.read(self.root / "model.json"))
        self.assertAlmostEqual(ev.value("IS", "growth", "FY2025"), 126 / 100 - 1)

    def test_overlapping_identities_on_one_row_refused(self):
        self.reg["metrics"][0]["applicable_periods"] = ["FY2024", "FY2025"]
        self.observations.append(self.record("FY2025", 126, metric_id="spinco.revenue.actual.v0",
                                             basis_id="spinco-gross-v0", observation_id="old-FY2025"))
        self.persist()
        with self.assertRaisesRegex(ValueError, "different periods"):
            self.assemble()

if __name__ == "__main__":
    unittest.main()
