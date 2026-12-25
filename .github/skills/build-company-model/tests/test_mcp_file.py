#!/usr/bin/env python3
"""mcp_file.py (Codex): a data result keeps its text on the way to a file, or it is refused. The programs of
references/codex-save.md are run as printed in the Codex version of company-market-data (tests/test_codex.py)."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import mcp_file  # noqa: E402


class McpFile(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.d = Path(t.name)

    def test_a_good_result_is_named_and_a_damaged_one_is_not(self):
        text = '{"note":"it\'s £ \U0001F600","v":[219900000,47800000.5]}'
        part, n = self.d / "f.txt.part", len(text.encode("utf-16-le")) // 2
        part.write_text(text.replace("219900000", "219900001"), encoding="utf-8")
        self.assertIn("hash", mcp_file.finish(part, self.d / "f.txt", n, mcp_file.text_hash(text)))
        part.write_text(text[:-3], encoding="utf-8")
        self.assertIn("characters", mcp_file.finish(part, self.d / "f.txt", n, mcp_file.text_hash(text)))
        self.assertFalse((self.d / "f.txt").exists())
        part.write_text(text, encoding="utf-8")
        self.assertIsNone(mcp_file.finish(part, self.d / "f.txt", n, mcp_file.text_hash(text)))
        self.assertIsNone(mcp_file.check(self.d / "f.txt")[1])

    def test_one_changed_ton_in_a_text_result_is_refused(self):
        body = '{"lines":[["FY2024",219900000]]}'
        t = "@@JSON_BEGIN@@" + body[:-1] + ',"_h":"%s"}@@JSON_END@@' % mcp_file.text_hash(body)
        f = self.d / "r.txt"
        f.write_text(t, encoding="utf-8")
        self.assertIsNone(mcp_file.from_text(f, self.d / "o.json"))
        self.assertEqual(json.loads((self.d / "o.json").read_text())["lines"][0][1], 219900000)
        f.write_text(t.replace("219900000", "219900001"), encoding="utf-8")
        self.assertIn("checksum FAILED", mcp_file.from_text(f, self.d / "o2.json"))
        self.assertFalse((self.d / "o2.json").exists())


if __name__ == "__main__":
    unittest.main()
