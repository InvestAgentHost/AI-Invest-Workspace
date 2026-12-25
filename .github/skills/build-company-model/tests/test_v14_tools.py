"""v1.4 tools: hand-edit check, frozen inputs, census by type and period, double entry, build
warnings, briefs and the session status screen. Synthetic fixtures only."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import audit_tools  # noqa: E402
import model_warnings  # noqa: E402
import make_brief  # noqa: E402

PY = sys.executable


def tool(*args):
    r = subprocess.run([PY, str(ROOT / "tools" / args[0]), *map(str, args[1:])], capture_output=True, text=True)
    return r.returncode, r.stdout + r.stderr


def jl(path, rows):
    Path(path).write_text("".join(json.dumps(r) + "\n" for r in rows))


class Delivered(unittest.TestCase):
    def test_same_edited_and_no_record(self):
        with tempfile.TemporaryDirectory() as t:
            ws = Path(t) / "ws"
            run = ws / "outputs" / "R1"
            run.mkdir(parents=True)
            (ws / "raw").mkdir()
            wb = Path(t) / "model.xlsx"
            wb.write_bytes(b"built workbook")
            (run / "delivery.json").write_text(json.dumps({"workbook_sha256": audit_tools.sha256(wb)}))
            (ws / "raw" / "pipeline_state.json").write_text(json.dumps({"run": "outputs/R1"}))
            code, out = tool("audit_tools.py", "delivered", ws, wb)
            self.assertEqual(code, 0, out)
            wb.write_bytes(b"edited by hand")
            code, out = tool("audit_tools.py", "delivered", ws, wb)
            self.assertEqual(code, 1, out)
            self.assertIn("EDITED", out)
            (ws / "raw" / "pipeline_state.json").unlink()
            code, _ = tool("audit_tools.py", "delivered", ws, wb)
            self.assertEqual(code, 2)


class Freeze(unittest.TestCase):
    def test_copies_are_frozen_and_checked(self):
        with tempfile.TemporaryDirectory() as t:
            aud = Path(t) / "aud"
            aud.mkdir()
            src = Path(t) / "m_weak.jsonl"
            src.write_text('{"a": 1}\n')
            code, out = tool("audit_tools.py", "freeze", aud, "triage", "t1", src)
            self.assertEqual(code, 0, out)
            src.write_text('{"a": 2}\n')           # the coordinator rewrites the source afterwards
            code, out = tool("audit_tools.py", "verify-frozen", aud)
            self.assertEqual(code, 0, out)          # the agent's copy is untouched
            (aud / "triage" / "input_t1" / "m_weak.jsonl").write_text("changed")
            code, out = tool("audit_tools.py", "verify-frozen", aud)
            self.assertEqual(code, 1, out)


class Census(unittest.TestCase):
    def test_transcript_with_other_url_is_in_plan(self):
        with tempfile.TemporaryDirectory() as t:
            plan = Path(t) / "plan.json"
            plan.write_text(json.dumps({"documents": [
                {"id": "call-3q26", "category": "Earnings call transcript (FocusAlpha copy)", "periods": ["3Q26"],
                 "filed": "2026-11-04", "url": "https://ir.example.com/events"},
                {"id": "10q-3q26", "category": "10-Q quarterly report", "periods": ["3Q26", "3Q25"],
                 "filed": "2026-11-04", "url": "https://sec.example/10q.htm"}]}))
            census = Path(t) / "census.jsonl"
            jl(census, [
                {"doc_id": "call", "type": "Earnings call transcript (prepared remarks and Q&A)",
                 "periods_covered": ["3Q26", "3Q25"], "date": "2026-11-04", "url": "https://other.example/transcript"},
                {"doc_id": "ex95", "type": "10-Q exhibit (EX-95 Mine Safety Disclosures)", "periods_covered": ["3Q26"],
                 "date": "2026-11-04", "url": "https://sec.example/ex95.htm"},
                {"doc_id": "ng-eps", "type": "IR non-GAAP reconciliation", "periods_covered": ["3Q26"],
                 "date": "2026-11-04", "url": "https://ir.example.com/eps.pdf"}])
            code, out = tool("audit_tools.py", "census", t, plan, census)
            self.assertEqual(code, 0, out)
            missing = [json.loads(x)["doc_id"] for x in (Path(t) / "missing_docs.jsonl").read_text().splitlines()]
            self.assertEqual(sorted(missing), ["ex95", "ng-eps"])

    def test_doc_types(self):
        self.assertEqual(audit_tools.doc_type("Earnings release (8-K EX-99.1)"), "release")
        self.assertEqual(audit_tools.doc_type("8-K exhibit 99.1 (QUIKRETE asset exchange closing)"), "exhibit")
        self.assertEqual(audit_tools.doc_type("10-K Exhibit 13 (annual report)"), "annual_report")
        self.assertEqual(audit_tools.doc_type("Investor day slides (2025 Capital Markets Day)"), "investor_day")


class DoubleEntry(unittest.TestCase):
    def test_agree_disagree_only(self):
        with tempfile.TemporaryDirectory() as t:
            a, b = Path(t) / "a.jsonl", Path(t) / "b.jsonl"
            jl(a, [{"sheet": "IS", "row": 72, "period": "3Q26", "value": 34, "value_printed": "34%"},
                   {"sheet": "BS", "row": 42, "period": "4Q25", "value": 179, "value_printed": "179"}])
            jl(b, [{"sheet": "IS", "row": 72, "period": "3Q26", "value": 34.0, "value_printed": "34%"},
                   {"sheet": "BS", "row": 42, "period": "4Q25", "value": 197, "value_printed": "197"},
                   {"sheet": "PL", "row": 300, "period": "3Q26", "value": 412, "value_printed": "412"}])
            code, out = tool("audit_tools.py", "double-entry", t, "fill1", a, b)
            self.assertEqual(code, 1)
            self.assertIn("agree 1 | disagree 1 | only first 0 | only second 1", out)


class Warnings(unittest.TestCase):
    def model(self):
        rows_is = [{"id": "cgp_spec", "label": "Specialties cash gross profit (company-defined)", "type": "input",
                    "measurement_type": "flow", "values": {"3Q25": 47, "3Q26": 163}},
                   {"id": "ni", "label": "Consolidated net earnings", "type": "input", "measurement_type": "flow",
                    "values": {"FY2024": 100, "FY2025": 100}}]
        rows_sp = [{"id": "k_cgp", "label": "Specialties cash gross profit (non-GAAP) [USD millions]",
                    "type": "input", "measurement_type": "flow", "values": {"3Q25": 47, "3Q26": 163}},
                   {"id": "assets", "label": "Assets employed (period end)", "type": "input",
                    "measurement_type": "stock", "values": {"FY2025": 8783, "4Q25": 10880}},
                   {"id": "ni_ytd", "label": "Net earnings - YTD as filed", "type": "input",
                    "measurement_type": "flow", "values": {"FY2024": 100, "FY2025": 100}}]
        return {"periods": {"annual": [{"label": "FY2025", "end": "Dec-25"}],
                            "quarterly": [{"label": "3Q25", "end": "Sep-25"}, {"label": "4Q25", "end": "Dec-25"}]},
                "sheets": [{"name": "Income Statement", "blocks": [{"rows": rows_is}]},
                           {"name": "Specialties", "blocks": [{"rows": rows_sp}]}]}

    def test_same_series_and_same_date(self):
        m = self.model()
        same = model_warnings.same_series(m)
        self.assertEqual(len(same), 1)              # not the constant net earnings, not the YTD row
        self.assertIn("cgp_spec", same[0]["first"])
        dates = model_warnings.same_date(m)
        self.assertEqual(len(dates), 1)
        self.assertIn("assets", dates[0]["row"])

    def test_cli_never_fails(self):
        with tempfile.TemporaryDirectory() as t:
            run = Path(t) / "outputs" / "R"
            run.mkdir(parents=True)
            (Path(t) / "raw").mkdir()
            (Path(t) / "raw" / "pipeline_state.json").write_text(json.dumps({"run": "outputs/R"}))
            (run / "model.json").write_text(json.dumps(self.model()))
            code, out = tool("model_warnings.py", t)
            self.assertEqual(code, 0, out)
            self.assertLessEqual(out.count("\n"), 12)


class Briefs(unittest.TestCase):
    def test_brief_carries_text_verbatim_and_check_counts(self):
        with tempfile.TemporaryDirectory() as t:
            ws = Path(t)
            (ws / "raw").mkdir()
            sl = ws / "slice.md"
            sl.write_text("Documents: 10-K FY2025 (doc_id 10k-fy2025)\n")
            code, out = tool("make_brief.py", "write", ws, "--id", "k1", "--template", "1A", "--slice", sl,
                             "--outputs", "raw/k1.md")
            self.assertEqual(code, 0, out)
            brief = (ws / "raw" / "briefs" / "k1.md").read_text()
            ref = (ROOT / "references" / "research-and-verify.md").read_text()
            self.assertIn(ref[ref.index("### 1A."):ref.index("### 1B.")].rstrip(), brief)
            self.assertIn(make_brief.constraints_block(), brief)
            self.assertIn("10k-fy2025", brief)
            code, out = tool("make_brief.py", "check", ws, "--id", "k1")
            self.assertEqual(code, 1)                # output not written yet
            (ws / "raw" / "k1.md").write_text("| metric | 2025 |\n|---|---|\n| Units | 5 |\n")
            code, out = tool("make_brief.py", "check", ws, "--id", "k1")
            self.assertEqual(code, 0, out)

    def test_check_judges_each_output_by_type(self):
        """ASML v1.4.1 run, defect 1.10: JSON outputs and notes listing failed documents gave false PROBLEMs."""
        with tempfile.TemporaryDirectory() as t:
            ws = Path(t)
            (ws / "raw").mkdir()
            sl = ws / "slice.md"
            sl.write_text("x\n")
            outs = "raw/layout_part.json,raw/reasons/W1.json,raw/obs.jsonl,raw/note.md"
            code, out = tool("make_brief.py", "write", ws, "--id", "a1", "--template", "1A", "--slice", sl,
                             "--outputs", outs)
            self.assertEqual(code, 0, out)
            (ws / "raw" / "reasons").mkdir()
            (ws / "raw" / "layout_part.json").write_text(json.dumps({"sheets": [{"name": "IS", "blocks": []}]}))
            (ws / "raw" / "reasons" / "W1.json").write_text(json.dumps({"entries": [{"row_id": "x"}]}))
            (ws / "raw" / "obs.jsonl").write_text('{"v": 1}\n')
            (ws / "raw" / "note.md").write_text("| a | b |\n|---|---|\n| 1 | 2 |\n\nfailed: deck-2019.pdf (404)\n")
            code, out = tool("make_brief.py", "check", ws, "--id", "a1")
            self.assertEqual(code, 0, out)
            self.assertIn("WARN raw/note.md: failed documents listed", out)
            (ws / "raw" / "note.md").write_text("| a | b |\n|---|---|\n| 1 | 2 |\n\nfailed: none. Note for the host: x\n")
            code, out = tool("make_brief.py", "check", ws, "--id", "a1")
            self.assertEqual(code, 0, out)
            self.assertNotIn("WARN", out)                       # "none" followed by more text is still none
            (ws / "raw" / "layout_part.json").write_text("{}")
            code, out = tool("make_brief.py", "check", ws, "--id", "a1")
            self.assertEqual(code, 1, out)
            self.assertIn("empty JSON", out)
            (ws / "raw" / "layout_part.json").write_text(json.dumps({"status": "error", "message": "fetch failed"}))
            code, out = tool("make_brief.py", "check", ws, "--id", "a1")
            self.assertEqual(code, 1, out)                      # a reported error is not a result
            self.assertIn("status 'error'", out)
            (ws / "raw" / "layout_part.json").write_text(json.dumps({"sheets": [{"name": "IS"}]}))
            (ws / "raw" / "note.md").write_text("# Notes\n\nfailed: deck-2019.pdf\n")      # no data rows
            code, out = tool("make_brief.py", "check", ws, "--id", "a1")
            self.assertEqual(code, 1, out)

    def test_ambiguous_template_refused(self):
        with tempfile.TemporaryDirectory() as t:
            sl = Path(t) / "s.md"
            sl.write_text("x")
            code, out = tool("make_brief.py", "write", t, "--id", "x", "--template", "agents", "--slice", sl)
            self.assertNotEqual(code, 0)
            self.assertIn("matches", out)


class Session(unittest.TestCase):
    def test_status_short_and_handover_needs_decisions(self):
        with tempfile.TemporaryDirectory() as t:
            ws = Path(t) / "ACME"
            (ws / "raw").mkdir(parents=True)
            (ws / "raw" / "STATE.md").write_text("# ACME build\n## Stage 1\n- research done\n- Next: assemble\n")
            code, out = tool("session_status.py", "status", ws)
            self.assertEqual(code, 0, out)
            self.assertLessEqual(len(out.strip().splitlines()), 20)
            self.assertIn("decisions.md: MISSING", out)
            code, out = tool("session_status.py", "handover", ws, "--stage", "1", "--next", "assemble")
            self.assertEqual(code, 1, out)
            (ws / "raw" / "decisions.md").write_text("## 2026-12-20 window\nQ: window? A: 11 years\n")
            code, out = tool("session_status.py", "handover", ws, "--stage", "1", "--next", "assemble")
            self.assertEqual(code, 0, out)
            self.assertIn("stage 2", out)
            self.assertTrue((ws / "raw" / "HANDOVER.md").exists())
            tool("session_status.py", "compaction", ws)
            code, out = tool("session_status.py", "status", ws)
            self.assertIn("compactions: 1 | handovers: 1", out)

    def test_handover_refuses_stale_state(self):
        with tempfile.TemporaryDirectory() as t:
            ws = Path(t)
            (ws / "raw").mkdir()
            st = ws / "raw" / "STATE.md"
            st.write_text("# x\n")
            (ws / "raw" / "decisions.md").write_text("## a\n")
            old = time.time() - 7200
            os.utime(st, (old, old))
            code, out = tool("session_status.py", "handover", ws, "--stage", "1", "--next", "go")
            self.assertEqual(code, 1, out)


class ToolsDoNotTouchTheBuildFingerprint(unittest.TestCase):
    def test_tools_are_outside_scripts(self):
        # model_pipeline fingerprints scripts/*.py; a new file there would mark every delivered workspace stale
        self.assertFalse(any((ROOT / "scripts" / n).exists() for n in
                             ("audit_match.py", "audit_grid.py", "audit_tools.py", "model_warnings.py",
                              "make_brief.py", "session_status.py")))


if __name__ == "__main__":
    unittest.main()
