#!/usr/bin/env python3
"""codex_workers.py with a fake `codex` command (no Codex install needed)."""
import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
DRIVER = HERE.parent / "scripts" / "codex_workers.py"

FAKE = r'''#!/usr/bin/env python3
import re, sys, pathlib, os
args = sys.argv[1:]
out = pathlib.Path(args[args.index("--output-last-message") + 1])
prompt = args[-1]
tid = re.search(r"research worker (\S+) for", prompt).group(1)
ws = pathlib.Path(re.search(r"The workspace is (\S+)\.", prompt).group(1))
mode = (ws / "raw" / f"mode_{tid}").read_text().strip() if (ws / "raw" / f"mode_{tid}").exists() else "done"
counter = ws / "raw" / f"runs_{tid}"
n = int(counter.read_text()) + 1 if counter.exists() else 1
counter.write_text(str(n))
if mode == "done" or (mode == "fail_once" and n > 1):
    (ws / "raw" / f"{tid}.md").write_text(f"# Receipt {tid}\n\n| doc | status |\n|---|---|\n| d1 | reviewed |\n")
    out.write_text(f"DONE {tid}\nreceipt written\n")
elif mode == "blocked":
    out.write_text(f"BLOCKED {tid}: which segment owns the aftermarket line?\n")
else:
    out.write_text(f"FAILED {tid}: document unreadable\n")
'''


class CodexWorkers(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.company = Path(self.tmp.name) / "Safran"
        self.ws = self.company / "model_2026-11-18"
        (self.ws / "raw" / "briefs").mkdir(parents=True)
        self.fake = Path(self.tmp.name) / "codex"
        self.fake.write_text(FAKE)
        self.fake.chmod(self.fake.stat().st_mode | stat.S_IEXEC)

    def tasks(self, *ids, outputs=None):
        for tid in ids:
            (self.ws / "raw" / "briefs" / f"{tid}.md").write_text(f"Brief for {tid}")
        data = {"tasks": [{"id": tid, "brief": f"raw/briefs/{tid}.md",
                           "outputs": outputs or [f"raw/{tid}.md"], "phase": "core" if i == 0 else "supporting"}
                          for i, tid in enumerate(ids)]}
        (self.ws / "raw" / "codex_tasks.json").write_text(json.dumps(data))

    def run_driver(self, *extra, codex=None):
        p = subprocess.run([sys.executable, "-I", str(DRIVER), str(self.ws), "--codex", str(codex or self.fake),
                            *extra], capture_output=True, text=True, timeout=120)
        state_p = self.ws / "raw" / "codex_tasks_state.json"
        state = json.loads(state_p.read_text()) if state_p.exists() else {}
        return p.returncode, p.stdout + p.stderr, state

    def test_workers_done_and_outputs_checked(self):
        self.tasks("is_annual", "bs_annual")
        code, out, state = self.run_driver("--parallel", "2")
        self.assertEqual(code, 0, out)
        self.assertEqual({t: s["status"] for t, s in state["tasks"].items()},
                         {"is_annual": "done", "bs_annual": "done"})
        code, out, _ = self.run_driver()
        self.assertIn("nothing to run", out)

    def test_failed_worker_is_retried_once(self):
        self.tasks("cf_q")
        (self.ws / "raw" / "mode_cf_q").write_text("fail_once")
        code, out, state = self.run_driver()
        self.assertEqual(code, 0, out)
        self.assertEqual(state["tasks"]["cf_q"]["attempts"], 2)
        self.tasks("kpi_a")
        (self.ws / "raw" / "mode_kpi_a").write_text("fail")
        code, out, state = self.run_driver("--only", "kpi_a")
        self.assertEqual(code, 3)
        self.assertEqual(state["tasks"]["kpi_a"]["status"], "failed")
        self.assertEqual(state["tasks"]["kpi_a"]["attempts"], 2)

    def test_blocked_and_missing_output(self):
        self.tasks("seg")
        (self.ws / "raw" / "mode_seg").write_text("blocked")
        code, out, state = self.run_driver()
        self.assertEqual((code, state["tasks"]["seg"]["status"]), (3, "blocked"))
        self.assertIn("aftermarket", state["tasks"]["seg"]["reason"])
        self.tasks("notes", outputs=["raw/notes.md", "raw/observations/notes.jsonl"])
        code, out, state = self.run_driver("--only", "notes", "--no-retry")
        self.assertEqual(state["tasks"]["notes"]["status"], "failed")
        self.assertIn("observations/notes.jsonl: missing", state["tasks"]["notes"]["reason"])

    def test_bad_task_list_and_missing_codex(self):
        self.tasks("x")
        data = json.loads((self.ws / "raw" / "codex_tasks.json").read_text())
        data["tasks"][0]["outputs"] = ["../../escape.md"]
        (self.ws / "raw" / "codex_tasks.json").write_text(json.dumps(data))
        code, out, _ = self.run_driver()
        self.assertEqual(code, 2)
        self.assertIn("outside the workspace", out)
        self.tasks("x")
        code, out, _ = self.run_driver(codex="/nonexistent/codex")
        self.assertEqual(code, 5)

    def test_a_tier_uses_its_model_on_the_first_attempt_only(self):
        self.tasks("copy", "judge")
        p = self.ws / "raw" / "codex_tasks.json"
        data = json.loads(p.read_text())
        data["tasks"][0]["tier"], data["tasks"][1]["tier"] = "sonnet", "main"
        p.write_text(json.dumps(data))
        (self.ws / "raw" / "mode_copy").write_text("fail_once")
        code, out, _ = self.run_driver("--tier-models", "sonnet=small-model")
        self.assertEqual(code, 0, out)
        starts = [x for x in out.splitlines() if x.startswith("start ")]
        self.assertEqual(["-m small-model" in x for x in starts if "copy" in x], [True, False])
        self.assertFalse(any("small-model" in x for x in starts if "judge" in x))

    def test_a_picture_packet_is_attached(self):
        self.tasks("is_q")
        (self.ws / "raw" / "pic.jpg").write_bytes(b"x")
        (self.ws / "raw" / "packet.md").write_text("- `d#pic.jpg` | file: raw/pic.jpg | document periods: FY2025 | printed before it: x\n")
        p = self.ws / "raw" / "codex_tasks.json"
        data = json.loads(p.read_text())
        data["tasks"][0]["images"] = "raw/packet.md"
        p.write_text(json.dumps(data))
        code, out, state = self.run_driver("--dry-run")
        self.assertEqual(code, 0)
        self.assertRegex(out, r"-i \S*raw/pic\.jpg")

    def test_the_default_flags_are_the_ones_codex_accepts(self):
        self.tasks("is_q")
        _, out, _ = self.run_driver("--dry-run")
        self.assertIn("exec --sandbox workspace-write --skip-git-repo-check -c approval_policy=never "
                      "-c sandbox_workspace_write.network_access=true", out)
        self.assertNotIn("--full-auto", out)

    def test_dry_run_starts_nothing(self):
        self.tasks("is_q")
        code, out, state = self.run_driver("--dry-run")
        self.assertEqual(code, 0)
        self.assertIn("[dry run] is_q", out)
        self.assertFalse((self.ws / "raw" / "is_q.md").exists())


if __name__ == "__main__":
    unittest.main()
