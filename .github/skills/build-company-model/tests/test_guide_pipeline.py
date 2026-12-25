#!/usr/bin/env python3
"""Guide History inside the pipeline: assemble inserts the sheet, build binds the records (v1.2)."""
import json
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "scripts"))
sys.path.insert(0, str(HERE))

import look  # noqa: E402
import model_pipeline as pipeline  # noqa: E402
import test_pipeline  # noqa: E402  (helpers only; module import keeps its tests from re-running here)


def guide(gid, date, low, high, status, event):
    return {"guide_id": gid, "metric": "revenue", "metric_label": "revenue", "fiscal_year": "FY2025",
            "unit": "USD m", "basis": "GAAP", "kind": "range", "low": low, "high": high, "point": None,
            "quote": f"We expect revenue of ${low} million to ${high} million.", "date": date, "event": event,
            "source": {"doc_id": "filing", "locator": "Outlook"}, "status_as_filed": status}


class GuidePipeline(unittest.TestCase):
    def setUp(self):
        helper = test_pipeline.PipelineTests("test_assemble_values_and_cell_homes")
        helper.setUp()                     # its own temporary workspace
        self.addCleanup(helper.doCleanups)
        self.h, self.root, self.raw = helper, helper.root, helper.raw
        (self.raw / "guidance").mkdir(exist_ok=True)
        self.records = [guide("rev-25-1", "2025-01-20", 110, 125, "initial", "4Q24 release"),
                        guide("rev-25-2", "2025-04-20", 115, 125, "update", "1Q25 release")]
        self.write_records()
        pipeline.write(self.raw / "analysis_spec.json", {
            "money_scale": 1000000, "revenue": "IS:revenue",
            "cost_lines": [{"row": "IS:revenue", "sign": 1}],
            "guide_actuals": {"revenue": "IS:revenue"},
            "guide_coverage": {"reason": "began_guiding", "note": "first outlook in the 4Q24 release", "metrics": {}}})

    def write_records(self):
        (self.raw / "guidance" / "outlook.jsonl").write_text("".join(json.dumps(r) + "\n" for r in self.records))

    def test_assemble_inserts_guide_history_after_analysis_sheets(self):
        result = self.h.assemble()
        self.assertTrue(result["guide_history"]["added"], result)
        names = [s["name"] for s in pipeline.read(self.root / "model.json")["sheets"]]
        self.assertIn("Guide History", names)
        self.assertGreater(names.index("Guide History"), names.index("Revenue Model"))
        manifest = pipeline.read(self.raw / "assembly_manifest.json")
        self.assertEqual(manifest["guide_history"]["guidance_sha256"], pipeline.guidance_digest(self.raw))

    def test_actual_is_a_green_live_link_and_build_passes_mechanical_checks(self):
        self.h.assemble()
        result = pipeline.build(self.root)
        from openpyxl import load_workbook
        wb = load_workbook(Path(result["run"]) / "model.xlsx")
        ws = wb["Guide History"]
        links = [c for row in ws.iter_rows() for c in row
                 if isinstance(c.value, str) and c.value.startswith("='Income Statement'!")]
        self.assertTrue(links, "the FY2025 actual links to the model cell")
        self.assertEqual(links[0].font.color.rgb[-6:], look.GREEN)
        score = [c.value for row in wb["Guide Scorecard"].iter_rows() for c in row if isinstance(c.value, str) and "Guide History" in c.value]
        self.assertTrue(any(v.startswith("=IF(COUNT(") for v in score), "the scorecard computes from Guide History")
        for name in ("verify_model.py", "workbook_check.py", "model_values.py"):
            rec = next(c for c in result["checks"] if c["script"] == name)
            self.assertEqual(rec["exit_code"], 0, (Path(result["run"]) / rec["log"]).read_text())

    def test_changed_records_after_assemble_block_build(self):
        self.h.assemble()
        self.records[1]["high"] = 124
        self.write_records()
        with self.assertRaisesRegex(ValueError, "guidance.*changed since assemble"):
            pipeline.build(self.root)

    def test_invalid_records_stop_assemble(self):
        self.records[1]["Low"] = 115   # unknown field (typo) is refused
        self.write_records()
        with self.assertRaisesRegex(ValueError, "Guidance records are invalid"):
            self.h.assemble()

    def test_no_guidance_files_means_no_sheet(self):
        (self.raw / "guidance" / "outlook.jsonl").unlink()
        result = self.h.assemble()
        self.assertFalse(result["guide_history"]["added"])
        names = [s["name"] for s in pipeline.read(self.root / "model.json")["sheets"]]
        self.assertNotIn("Guide History", names)


if __name__ == "__main__":
    unittest.main()
