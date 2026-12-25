"""The independent audit's folder survives a cloud-session checkpoint (v1.3 fix).

v1.2.1 + step 3B put the audit under WORKSPACE/audit_<date>/, which session_pack.py's
default paths and the raw/ mirror both leave out, so a session that ended mid-audit lost
every agent's output. The audit now lives under raw/audit_<date>/.
"""
from pathlib import Path
import sys
import tempfile
import unittest
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import session_pack  # noqa: E402


class AuditCheckpointTests(unittest.TestCase):
    def test_doc_places_the_audit_under_raw(self):
        text = (ROOT / "references" / "independent-audit.md").read_text()
        self.assertIn("AUDIT_DIR = WORKSPACE/raw/audit_<YYYY-MM-DD>/", text)
        self.assertIn("raw", session_pack.DEFAULT_PATHS)

    def test_default_checkpoint_carries_the_audit_but_not_its_documents(self):
        with tempfile.TemporaryDirectory() as t:
            ws = Path(t) / "ws"
            audit = ws / "raw" / "audit_2026-12-20"
            for rel, body in {"STATE.md": "# audit state\n", "extract/a1.jsonl": '{"v": 1}\n',
                              "census/c1.jsonl": '{"doc": "10-K"}\n', "cache/deck.pdf": "%PDF"}.items():
                (audit / rel).parent.mkdir(parents=True, exist_ok=True)
                (audit / rel).write_text(body)
            out = Path(t) / "ck.zip"
            session_pack.pack(str(ws), str(out))
            names = set(zipfile.ZipFile(out).namelist())
            for rel in ("STATE.md", "extract/a1.jsonl", "census/c1.jsonl"):
                self.assertIn(f"raw/audit_2026-12-20/{rel}", names)
            self.assertNotIn("raw/audit_2026-12-20/cache/deck.pdf", names)
            back = Path(t) / "restored"
            session_pack.unpack(str(out), str(back))
            self.assertEqual((back / "raw/audit_2026-12-20/extract/a1.jsonl").read_text(), '{"v": 1}\n')


if __name__ == "__main__":
    unittest.main()
