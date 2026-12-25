"""v1.4.1: checkpoint zips for the company folder after every wave of agents and at handovers,
and a status line that shows when the work was last saved."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
import zipfile

ROOT = Path(__file__).resolve().parents[1]
PY = sys.executable


def tool(*args):
    r = subprocess.run([PY, str(ROOT / "tools" / "session_status.py"), *map(str, args)], capture_output=True, text=True)
    return r.returncode, r.stdout + r.stderr


def workspace(t):
    ws = Path(t) / "ACME"
    (ws / "raw" / "observations").mkdir(parents=True)
    (ws / "raw" / "cache" / "abc").mkdir(parents=True)
    (ws / "raw" / "STATE.md").write_text("# ACME\n## Stage 1\n- wave 1 done\n")
    (ws / "raw" / "decisions.md").write_text("## 2026-12-20 window\nQ: window? A: 11 years\n")
    (ws / "raw" / "observations" / "k1.jsonl").write_text('{"v": 1}\n')
    (ws / "raw" / "cache" / "abc" / "source.htm").write_text("<html>10-K</html>")
    return ws


class Saving(unittest.TestCase):
    def test_wave_zip_is_small_and_rolling_stage_zip_has_documents(self):
        with tempfile.TemporaryDirectory() as t:
            ws, out = workspace(t), Path(t) / "out"
            code, msg = tool("pack", ws, "--ticker", "acme", "--wave", "--out", out)
            self.assertEqual(code, 0, msg)
            z = out / "ACME_checkpoint_latest.zip"
            names = set(zipfile.ZipFile(z).namelist())
            self.assertIn("raw/observations/k1.jsonl", names)
            self.assertNotIn("raw/cache/abc/source.htm", names)
            code, msg = tool("pack", ws, "--ticker", "ACME", "--wave", "--out", out)   # same name again
            self.assertEqual(code, 0, msg)
            self.assertEqual(len(list(out.glob("*latest.zip"))), 1)
            code, msg = tool("pack", ws, "--ticker", "ACME", "--stage", "1", "--out", out)
            self.assertEqual(code, 0, msg)
            stage = next(out.glob("ACME_checkpoint_*_stage1.zip"))
            self.assertIn("raw/cache/abc/source.htm", set(zipfile.ZipFile(stage).namelist()))

    def test_status_shows_never_then_last_save_and_changes(self):
        with tempfile.TemporaryDirectory() as t:
            ws, out = workspace(t), Path(t) / "out"
            code, msg = tool("status", ws)
            self.assertIn("saved to the company folder: NEVER", msg)
            tool("pack", ws, "--ticker", "ACME", "--wave", "--out", out)
            z = out / "ACME_checkpoint_latest.zip"
            code, msg = tool("saved", ws, "--zip", z, "--where", "/company/ACME",
                             "--written", "%s %d" % (z.name, z.stat().st_size))
            self.assertEqual(code, 0, msg)
            code, msg = tool("status", ws)
            self.assertIn("last saved to the company folder: 0 min ago (ACME_checkpoint_latest.zip, 1 saves)", msg)
            self.assertIn("files changed since: 0", msg)
            time.sleep(1.1)
            (ws / "raw" / "observations" / "k2.jsonl").write_text('{"v": 2}\n')
            later = time.time() + 2
            os.utime(ws / "raw" / "observations" / "k2.jsonl", (later, later))
            code, msg = tool("status", ws)
            self.assertIn("files changed since: 1", msg)
            self.assertLessEqual(len(msg.strip().splitlines()), 20)
            ev = [json.loads(x) for x in (ws / "raw" / "session_log.jsonl").read_text().splitlines()]
            self.assertEqual(ev[-1]["event"], "saved")
            self.assertEqual(len(ev[-1]["sha256"]), 64)

    def test_handover_names_the_stage_zip(self):
        with tempfile.TemporaryDirectory() as t:
            ws = workspace(t)
            code, msg = tool("handover", ws, "--stage", "1", "--next", "assemble", "--mirror", "/company/ACME")
            self.assertEqual(code, 0, msg)
            self.assertIn("--stage 1", msg)
            self.assertIn("_stage*.zip", msg)

    def test_large_zip_is_split_and_joins_back(self):
        """ASML v1.4.1 run, defect 1.11: a 28.6 MB stage zip exceeded the bridge's ~25 MB limit."""
        with tempfile.TemporaryDirectory() as t:
            ws, out = workspace(t), Path(t) / "out"
            (ws / "raw" / "cache" / "abc" / "big.bin").write_bytes(os.urandom(300_000))
            code, msg = tool("pack", ws, "--ticker", "ACME", "--stage", "2", "--out", out, "--split-mb", "0.1")
            self.assertEqual(code, 0, msg)
            name = next(out.glob("ACME_checkpoint_*_stage2.zip")).name
            parts = sorted(out.glob(name + ".part*"))
            self.assertGreaterEqual(len(parts), 3)
            self.assertTrue(all(p.stat().st_size <= 0.1 * 1024 * 1024 for p in parts))
            self.assertIn("split", msg)
            whole = (out / name).read_bytes()
            d = Path(t) / "mac"
            d.mkdir()
            for p in parts + [out / (name + ".parts.json")]:
                (d / p.name).write_bytes(p.read_bytes())
            code, msg = tool("join", d, name)
            self.assertEqual(code, 0, msg)
            self.assertEqual((d / name).read_bytes(), whole)
            (d / parts[0].name).write_bytes(b"x" + parts[0].read_bytes()[1:])     # a damaged part
            code, msg = tool("join", d, name)
            self.assertEqual(code, 1, msg)

    def test_join_never_overwrites_a_newer_whole_zip(self):
        """Review of v1.4.2: wave 1 saved in parts, wave 2 small and saved whole; join must not
        bring back wave 1 over wave 2, and a pack that does not split clears its own old parts."""
        with tempfile.TemporaryDirectory() as t:
            ws, out = workspace(t), Path(t) / "out"
            big = ws / "raw" / "big_notes.bin"                  # outside the cache: a wave save keeps it
            big.write_bytes(os.urandom(300_000))
            code, msg = tool("pack", ws, "--ticker", "ACME", "--wave", "--out", out, "--split-mb", "0.1")
            self.assertEqual(code, 0, msg)
            name = "ACME_checkpoint_latest.zip"
            d = Path(t) / "mac"
            d.mkdir()
            for p in list(out.glob(name + ".part*")):
                (d / p.name).write_bytes(p.read_bytes())
            big.unlink()                                         # wave 2 is small
            (ws / "raw" / "observations" / "w2.jsonl").write_text('{"v": 2}\n')
            code, msg = tool("pack", ws, "--ticker", "ACME", "--wave", "--out", out, "--split-mb", "0.1")
            self.assertEqual(code, 0, msg)
            self.assertEqual(list(out.glob(name + ".part*")), [])   # old parts cleared in its own folder
            wave2 = (out / name).read_bytes()
            (d / name).write_bytes(wave2)                        # the company folder still has wave 1's parts
            code, msg = tool("join", d, name)
            self.assertEqual(code, 1, msg)
            self.assertIn("JOIN REFUSED", msg)
            self.assertEqual((d / name).read_bytes(), wave2)
            code, msg = tool("join", d, name, "--force")
            self.assertEqual(code, 0, msg)

    def test_handover_during_a_stage_continues_that_stage(self):
        with tempfile.TemporaryDirectory() as t:
            ws = workspace(t)
            code, msg = tool("handover", ws, "--stage", "2", "--next", "finish the grid sweep", "--unfinished")
            self.assertEqual(code, 0, msg)
            self.assertIn("stage 2", msg)
            self.assertIn("not finished", msg)
            self.assertNotIn("stage 3", msg)
            self.assertTrue((ws / "raw" / "HANDOVER.md").read_text().startswith("# Handover during stage 2"))

    def test_bad_ticker_refused(self):
        with tempfile.TemporaryDirectory() as t:
            ws = workspace(t)
            code, _ = tool("pack", ws, "--ticker", "../x", "--wave", "--out", Path(t) / "o")
            self.assertNotEqual(code, 0)


if __name__ == "__main__":
    unittest.main()
