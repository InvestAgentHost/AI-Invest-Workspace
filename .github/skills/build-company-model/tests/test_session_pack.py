#!/usr/bin/env python3
"""Checkpoint zips for cloud sessions: pack a model workspace, restore it elsewhere, resume (v1.2)."""
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
SCRIPTS = HERE.parent / "scripts"
sys.path.insert(0, str(SCRIPTS))
sys.path.insert(0, str(HERE))

import model_pipeline as pipeline  # noqa: E402
import session_pack as sp  # noqa: E402
import test_pipeline  # noqa: E402  (helpers only)


class SessionPack(unittest.TestCase):
    def setUp(self):
        helper = test_pipeline.PipelineTests("test_assemble_values_and_cell_homes")
        helper.setUp()
        self.addCleanup(helper.doCleanups)
        self.h, self.root = helper, helper.root
        self.h.assemble()
        pipeline.decide(self.root, "Which window?", "11 years annual and 1Q24 onward, as usual")
        (self.root / "raw" / "cache" / "abc").mkdir(parents=True)
        (self.root / "raw" / "cache" / "abc" / "source.pdf").write_bytes(b"%PDF big cached document")
        self.out = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.out, True)

    def test_pack_restore_resume(self):
        receipt = sp.pack(self.root, self.out / "ck.zip")
        self.assertEqual(receipt["docs_left_out"], 1, "cached source documents are left out by default")
        names = zipfile.ZipFile(self.out / "ck.zip").namelist()
        for must in ("model.json", "layout.json", "raw/decisions.md", "raw/assembly_manifest.json"):
            self.assertIn(must, names)
        dest = self.out / "restored"
        res = sp.unpack(self.out / "ck.zip", dest)
        self.assertTrue(res["ok"], res)
        self.assertEqual((dest / "model.json").read_bytes(), (self.root / "model.json").read_bytes())
        state = pipeline.resume(dest)
        self.assertIn("11 years annual and 1Q24 onward", json.dumps(state))

    def test_damaged_zip_is_refused_and_nothing_written(self):
        sp.pack(self.root, self.out / "ck.zip")
        bad = self.out / "bad.zip"
        with zipfile.ZipFile(self.out / "ck.zip") as zi, zipfile.ZipFile(bad, "w") as zo:
            for n in zi.namelist():
                data = zi.read(n)
                zo.writestr(n, data + b" " if n == "model.json" else data)
        res = sp.unpack(bad, self.out / "r2")
        self.assertFalse(res["ok"])
        self.assertFalse((self.out / "r2" / "model.json").exists())
        r = subprocess.run([sys.executable, str(SCRIPTS / "session_pack.py"), "verify", str(bad)],
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 1)


    def test_restore_into_another_folder_keeps_status(self):
        pipeline.build(self.root)
        before = pipeline.status(self.root)["status"]
        sp.pack(self.root, self.out / "full.zip", include_docs=True)
        dest = self.out / "elsewhere" / "ws"
        self.assertTrue(sp.unpack(self.out / "full.zip", dest)["ok"])
        st = pipeline.resume(dest)["status"]
        self.assertEqual(st["status"], before, st)
        self.assertTrue(st["next"])
        self.assertTrue(st["workbook"].startswith(str(dest)))

    def test_restore_without_documents_says_missing(self):
        pipeline.build(self.root)
        # a cached document named in the plan, then packed without --include-docs
        plan = pipeline.read(self.root / "raw" / "document_plan.json")
        plan["documents"][0].update({"cached_path": "raw/cache/abc/source.pdf",
                                     "sha256": pipeline.digest(self.root / "raw" / "cache" / "abc" / "source.pdf")})
        pipeline.write(self.root / "raw" / "document_plan.json", plan)
        sp.pack(self.root, self.out / "lite.zip")
        dest = self.out / "lite"
        sp.unpack(self.out / "lite.zip", dest)
        st = pipeline.resume(dest)["status"]
        self.assertIn("Cached document missing", st["error"])
        self.assertIn("--include-docs", st["next"])

    def test_edited_spec_makes_status_stale(self):
        pipeline.write(self.root / "raw" / "analysis_spec.json", {"guide_coverage": {"reason": "not_researched", "note": "n"}})
        self.h.assemble()
        pipeline.build(self.root)
        pipeline.write(self.root / "raw" / "analysis_spec.json", {"guide_coverage": {"reason": "archive_start", "note": "n"}})
        self.assertEqual(pipeline.status(self.root)["status"], "stale")

if __name__ == "__main__":
    unittest.main()
