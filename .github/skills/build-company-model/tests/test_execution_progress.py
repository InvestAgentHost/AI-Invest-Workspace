"""Delivery timing targets report actual artifacts and changes, never elapsed-time success."""
from datetime import datetime, timedelta, timezone
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import execution_progress as ep


class ProgressTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.start = datetime(2026, 9, 12, tzinfo=timezone.utc)
        ep.progress(self.root, now=self.start)

    def test_no_output_and_no_progress_report_actions_not_completion(self):
        result = ep.progress_status(self.root, now=self.start + timedelta(minutes=61))
        self.assertTrue(result["review_due"])
        self.assertEqual(len(result["actions"]), 2)
        self.assertIsNone(result["latest_artifact"])

    def test_repeated_status_notes_do_not_reset_data_progress_clock(self):
        ep.progress(self.root, blocker="Awaiting source", now=self.start + timedelta(minutes=20))
        result = ep.progress(self.root, blocker="Still awaiting source", now=self.start + timedelta(minutes=40))
        self.assertEqual(result["minutes_without_observed_progress"], 40)
        self.assertTrue(result["actions"])

    def test_new_reviewed_chunk_resets_data_clock_without_inventing_workbook(self):
        folder = self.root / "raw" / "observations"
        folder.mkdir()
        (folder / "closed-chunk.jsonl").write_text('{"observation_id":"one"}\n')
        result = ep.progress(self.root, now=self.start + timedelta(minutes=40))
        self.assertEqual(result["minutes_without_observed_progress"], 0)
        self.assertIsNone(result["latest_artifact"])

    def test_artifact_is_recorded_and_tampering_invalidates_its_status(self):
        path = self.root / "outputs" / "one" / "model.xlsx"
        path.parent.mkdir(parents=True)
        path.write_bytes(b"fixture artifact identity only")
        ep.record_artifact(self.root, {"workbook": str(path), "status": "working_checked", "phase": "core"}, now=self.start)
        self.assertTrue(ep.progress_status(self.root, now=self.start)["artifact_unchanged"])
        self.assertEqual(ep.pipeline.status(self.root)["status"], "working_checked")
        self.assertEqual(ep.pipeline.status(self.root)["full_build_status"], "not_built")
        path.write_bytes(b"edited")
        self.assertFalse(ep.progress_status(self.root, now=self.start)["artifact_unchanged"])
        self.assertEqual(ep.pipeline.status(self.root)["status"], "stale_checkpoint")

    def test_broken_workbook_does_not_satisfy_usable_output_target(self):
        path = self.root / "outputs" / "issues" / "model.xlsx"
        path.parent.mkdir(parents=True)
        path.write_bytes(b"Known financial errors")
        ep.record_artifact(self.root, {"workbook": str(path), "status": "working_issues"}, now=self.start)
        result = ep.progress_status(self.root, now=self.start + timedelta(minutes=61))
        self.assertTrue(any("first-output" in action for action in result["actions"]))

    def test_failed_generation_partial_file_is_not_recorded(self):
        run = self.root / "outputs" / "timeout"
        run.mkdir(parents=True)
        (run / "model.xlsx").write_bytes(b"partial")
        ep.record_artifact(self.root, {"run": str(run), "workbook": None, "status": "working_issues"}, now=self.start)
        self.assertIsNone(ep.progress_status(self.root, now=self.start)["latest_artifact"])

    def test_invalid_targets_rejected_and_configured_targets_used(self):
        for value in (0, -1, float("nan")):
            with self.assertRaises(ValueError):
                ep.progress(self.root, review_minutes=value, now=self.start)
        ep.progress(self.root, first_output_minutes=120, now=self.start)
        result = ep.progress_status(self.root, now=self.start + timedelta(minutes=61))
        self.assertFalse(any("first-output" in action for action in result["actions"]))


if __name__ == "__main__":
    unittest.main()
