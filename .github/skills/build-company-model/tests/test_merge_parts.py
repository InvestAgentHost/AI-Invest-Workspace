"""tools/merge_parts.py: assemblers' parts into raw/metric_register.json and layout.json
(research-and-verify §1E). On the real ASML parts (Dec 2026) it reproduced the run's own files."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


def run(ws, *args):
    r = subprocess.run([sys.executable, str(ROOT / "tools" / "merge_parts.py"), str(ws), *args],
                       capture_output=True, text=True)
    return r.returncode, r.stdout + r.stderr


def metric(mid):
    return {"metric_id": mid, "name": mid, "kind": "actual"}


def sheet(short, rows):
    return {"name": short, "short": short, "kind": "statement", "blocks": [{"title": "X", "rows": rows}]}


def workspace(t):
    ws = Path(t)
    (ws / "raw" / "register_parts").mkdir(parents=True)
    (ws / "raw" / "layout_parts").mkdir()
    (ws / "raw" / "layout_skeleton.json").write_text(json.dumps(
        {"company": {"name": "Co"}, "periods": {"annual": [{"label": "FY2025", "end": "Dec-25"}]}}))
    (ws / "raw" / "register_parts" / "A1.json").write_text(json.dumps({"metrics": [metric("rev"), metric("ni")]}))
    (ws / "raw" / "register_parts" / "A2.json").write_text(json.dumps({"metrics": [metric("cash")]}))
    (ws / "raw" / "layout_parts" / "A1.json").write_text(json.dumps({"sheets": [
        sheet("IS", [{"id": "rev", "type": "input", "metric_id": "rev"}, {"id": "ni", "metric_id": "ni"}])]}))
    (ws / "raw" / "layout_parts" / "A2.json").write_text(json.dumps({"sheets": [
        sheet("BS", [{"id": "cash", "type": "input", "metric_id": "cash"},
                     {"id": "chk", "type": "check", "expr": "{cash}-{cash}"}])]}))
    (ws / "raw" / "layout_parts" / "host.json").write_text(json.dumps({"sheets": [
        {"name": "Cover", "kind": "table", "table": [["x"]]}]}))
    return ws


class MergeParts(unittest.TestCase):
    def test_merge_writes_in_order_then_check_matches(self):
        with tempfile.TemporaryDirectory() as t:
            ws = workspace(t)
            code, out = run(ws, "--order", "Cover,IS,BS")
            self.assertEqual(code, 0, out)
            lay = json.loads((ws / "layout.json").read_text())
            self.assertEqual([s.get("short") or s["name"] for s in lay["sheets"]], ["Cover", "IS", "BS"])
            self.assertEqual(lay["company"]["name"], "Co")
            reg = json.loads((ws / "raw" / "metric_register.json").read_text())
            self.assertEqual([m["metric_id"] for m in reg["metrics"]], ["rev", "ni", "cash"])
            code, out = run(ws, "--order", "Cover,IS,BS", "--check")
            self.assertEqual(code, 0, out)
            self.assertIn("matches", out)
            code, out = run(ws, "--order", "Cover,IS,BS")          # a second write keeps a backup
            self.assertTrue(any((ws / "raw" / "merge_backups").iterdir()))

    def test_skeleton_tables_kept_and_nothing_dropped_silently(self):
        """Review of v1.4.2: Cover and Sources were dropped when no part held them."""
        with tempfile.TemporaryDirectory() as t:
            ws = workspace(t)
            (ws / "raw" / "layout_parts" / "host.json").unlink()
            skel = json.loads((ws / "raw" / "layout_skeleton.json").read_text())
            skel["sheets"] = [{"name": "Cover", "kind": "table", "table": [["x"]]}]
            (ws / "raw" / "layout_skeleton.json").write_text(json.dumps(skel))
            code, out = run(ws, "--order", "Cover,IS,BS")
            self.assertEqual(code, 0, out)
            names = [s.get("short") or s["name"] for s in json.loads((ws / "layout.json").read_text())["sheets"]]
            self.assertEqual(names, ["Cover", "IS", "BS"])
            (ws / "raw" / "layout_parts" / "A2.json").unlink()   # BS no longer in any part
            (ws / "raw" / "register_parts" / "A2.json").unlink()
            code, out = run(ws, "--order", "Cover,IS")
            self.assertEqual(code, 1, out)
            self.assertIn("would be dropped", out)
            code, out = run(ws, "--order", "Cover,IS", "--drop", "BS")
            self.assertEqual(code, 0, out)

    def test_edit_after_merge_is_not_lost(self):
        """Review of v1.4.2: a host edit to the merged register was undone by the next merge."""
        with tempfile.TemporaryDirectory() as t:
            ws = workspace(t)
            self.assertEqual(run(ws, "--order", "Cover,IS,BS")[0], 0)
            reg_p = ws / "raw" / "metric_register.json"
            reg = json.loads(reg_p.read_text())
            reg["metrics"][0]["applicable_periods"] = ["FY2024", "FY2025"]
            reg_p.write_text(json.dumps(reg))
            code, out = run(ws, "--order", "Cover,IS,BS")
            self.assertEqual(code, 1, out)
            self.assertIn("changed after the last merge", out)
            self.assertIn("FY2024", reg_p.read_text())          # the edit is still there
            code, out = run(ws, "--order", "Cover,IS,BS", "--discard-edits")
            self.assertEqual(code, 0, out)
            self.assertNotIn("FY2024", reg_p.read_text())

    def test_refusals(self):
        cases = {
            "metric defined twice differently": ("register_parts/A2.json", {"metrics": [metric("cash"),
                                                                                       {**metric("rev"), "kind": "x"}]}),
            "sheet from two parts": ("layout_parts/A3.json", {"sheets": [sheet("IS", [])]}),
            "unknown metric id": ("layout_parts/A2.json", {"sheets": [sheet("BS", [{"id": "c", "metric_id": "nope"}])]}),
            "duplicate row id": ("layout_parts/A2.json", {"sheets": [sheet("BS", [
                {"id": "cash", "metric_id": "cash"}, {"id": "cash", "type": "calc", "expr": "1"}])]}),
        }
        for name, (rel, content) in cases.items():
            with self.subTest(case=name), tempfile.TemporaryDirectory() as t:
                ws = workspace(t)
                (ws / "raw" / rel).write_text(json.dumps(content))
                code, out = run(ws, "--order", "Cover,IS,BS")
                self.assertEqual(code, 1, out)
                self.assertIn("MERGE REFUSED", out)
                self.assertFalse((ws / "layout.json").exists())     # nothing written
        with tempfile.TemporaryDirectory() as t:
            ws = workspace(t)
            code, out = run(ws, "--order", "IS,BS")                 # Cover missing from the order
            self.assertEqual(code, 1, out)
            code, out = run(ws, "--order", "Cover,IS,BS,KPI")       # a sheet no part has
            self.assertEqual(code, 1, out)


if __name__ == "__main__":
    unittest.main()
