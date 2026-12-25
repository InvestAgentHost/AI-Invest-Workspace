"""v1.6: data feeds as a check, transcripts first, one row choice filled through all documents. Synthetic data only."""
import contextlib
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest

SKILL = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SKILL / "scripts"))
sys.path.insert(0, str(SKILL / "tools"))
sys.path.insert(0, str(SKILL / "tests"))
import audit_sample  # noqa: E402
import feeds  # noqa: E402
import result_page  # noqa: E402
import row_fill  # noqa: E402
import table_store  # noqa: E402
from test_v15 import html, workspace  # noqa: E402


def quiet(fn, *a):
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        code = fn(*a)
    return code, out.getvalue()


IS = "Consolidated Statements of Earnings (in millions)"


def annual(y, rows, title=IS):
    return html([(title, ["Year ended December 31, %d" % (y - k) for k in range(3)], rows)])


class Feeds(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.TemporaryDirectory(); self.addCleanup(self.d.cleanup)
        self.root = Path(self.d.name)

    def put(self, obj):
        p = self.root / "saved.txt"
        p.write_text(obj if isinstance(obj, str) else json.dumps(obj))
        return p

    def test_sec_periods_follow_the_fiscal_year(self):
        rows = [{"start": "2024-09-29", "end": "2025-09-27", "val": 400, "filed": "2025-11-01"},
                {"start": "2024-09-29", "end": "2024-12-28", "val": 90, "filed": "2025-02-01"},
                {"start": "2024-09-29", "end": "2025-03-29", "val": 190, "filed": "2025-05-01"},
                {"end": "2025-10-03", "val": 7, "filed": "2025-11-01"}]
        line = next(feeds.sec_lines({"facts": {"us-gaap": {"Revenues": {"label": "Revenues", "units": {"USD": rows}}}}}, 9))
        self.assertEqual(sorted(line["values"]), ["1Q25", "6M25", "FY2025"])
        self.assertEqual(line["values"]["FY2025"], [[400, "2025-11-01"], [7, "2025-11-01"]])

    def test_a_refusal_is_recorded_and_exits_4(self):
        f = self.put("Error: Free credits used up. Upgrade your plan to continue.")
        code, out = quiet(feeds.main, ["calls", str(self.root), str(f)])
        self.assertEqual(code, 4)
        self.assertIn("Tell the analyst now", out)
        code, out = quiet(feeds.main, ["status", str(self.root)])
        self.assertIn("TELL THE ANALYST NOW", out)
        self.assertIn("TELL THE ANALYST", result_page.feed_line(self.root))

    # Disabled Fiscal.ai test: the installed feed set is FocusAlpha-only.
    #     def test_an_unreadable_result_is_an_error_not_an_empty_feed(self):
    #         code, out = quiet(feeds.main, ["fiscal", str(self.root), str(self.put("<html>oops</html>"))])
    #         self.assertEqual(code, 2)
    #         self.assertFalse((self.root / "raw/feeds/fiscal_ai.json").exists())

    # Disabled Fiscal.ai test: the installed feed set is FocusAlpha-only.
    #     def test_fiscal_year_to_date_of_twelve_months_is_the_year(self):
    #         f = self.put({"companyKey": "X", "lines": [{"id": "IS:1", "label": "Revenue", "values": [["12M25", 10], ["3M25", 2], ["6M25", 4]]}]})
    #         self.assertEqual(quiet(feeds.main, ["fiscal", str(self.root), str(f)])[0], 0)
    #         self.assertEqual(sorted(feeds.load(self.root)["fiscal_ai"][0]["values"]), ["1Q25", "6M25", "FY2025"])

    def test_focusalpha_leaves_out_guidance_and_changes(self):
        base = {"metric_key": "tons", "row_label": "Tons", "period": "Q3-FY26", "period_end": "2026-09-30", "value": 60.5}
        f = self.put({"data": [{**base, "fact_id": "1"}, {**base, "fact_id": "2", "is_forward": True, "value": 99},
                               {**base, "fact_id": "3", "is_change": True, "value": 5},
                               {**base, "fact_id": "4", "period": "AS_OF", "period_end": "2025-12-31", "value": 8}]})
        quiet(feeds.main, ["focusalpha", str(self.root), str(f)])
        self.assertEqual(feeds.load(self.root)["focusalpha"][0]["values"], {"3Q26": [[60.5, ""]], "FY2025": [[8, ""]]})

    def test_a_cut_transcript_is_not_the_whole_call(self):
        seg = [{"documentId": "d1", "sequence": 2, "speakerName": "Ann", "content": "Second."},
               {"documentId": "d1", "sequence": 1, "speakerName": "Ann", "content": "First."}]
        f = self.put({"segments": seg, "meta": {"total": 2}})
        self.assertEqual(quiet(feeds.main, ["transcript", str(self.root), str(f), "--id", "call-2q25"])[0], 0)
        text = (self.root / "docs/call-2q25.txt").read_text()
        self.assertLess(text.index("First."), text.index("Second."))
        code, out = quiet(feeds.main, ["transcript", str(self.root), str(self.put({"segments": seg, "meta": {"total": 140}})), "--id", "c"])
        self.assertEqual(code, 3)
        self.assertIn("CUT", out)


class RowFill(unittest.TestCase):
    def build(self, docs, feed=None):
        d = tempfile.TemporaryDirectory(); self.addCleanup(d.cleanup)
        root = Path(d.name) / "w"
        workspace(root, docs)
        table_store.build(root)
        if feed:
            feeds.save(root, "sec_xbrl", [{"id": k, "label": k, "group": k, "values": {p: [[v, ""]] for p, v in vs.items()}} for k, vs in feed.items()])
        return root

    def run_fill(self, root, choose, years=("2019", "2024")):
        code, out = quiet(row_fill.main, ["choose", str(root), "--id", "is"] + choose)
        self.assertEqual(code, 0, out)
        code, out = quiet(row_fill.main, ["run", str(root), "--annual-from", years[0], "--quarters-from", years[1]])
        self.assertEqual(code, 0, out)
        recs = [json.loads(x) for x in (root / "raw/candidates/rowfill-is.jsonl").read_text().splitlines()]
        state = json.loads((root / "raw/row_fill/state-is.json").read_text())
        return {(r["candidate_key"], r["period"]): r for r in recs}, state

    def three(self, new, old, **k):
        return {"k25": (["FY2025", "FY2024", "FY2023"], annual(2025, new, **k), {"filed": "2026-02-01"}),
                "k23": (["FY2023", "FY2022", "FY2021"], annual(2023, old, **k), {"filed": "2024-02-01"})}

    def test_a_renamed_line_is_followed_by_its_prior_year_column(self):
        root = self.build(self.three([["Total revenues", "812.4", "800.5", "777.7"]], [["Net sales and revenues", "777.7", "741.1", "702.3"]]),
                          {"Rev": {"FY2025": 812.4e6, "FY2024": 800.5e6, "FY2022": 741.1e6, "FY2021": 702.3e6}})
        got, state = self.run_fill(root, ["--doc", "k25", "--table", "1"])
        self.assertEqual(got[("is-001", "FY2022")]["doc_id"], "k23")
        self.assertEqual(got[("is-001", "FY2022")]["value"], 741.1)
        self.assertEqual(list(state["is-001"]["open"]), ["FY2023"])      # the feed has no 2023 figure: a reader decides

    def test_without_a_feed_nothing_is_accepted(self):
        root = self.build(self.three([["Total revenues", "812.4", "800.5", "777.7"]], [["Total revenues", "777.7", "741.1", "702.3"]]))
        got, state = self.run_fill(root, ["--doc", "k25", "--table", "1"])
        self.assertEqual(got, {})
        self.assertEqual(len(state["is-001"]["open"]), 5)
        self.assertEqual(quiet(row_fill.main, ["status", str(root)])[0], 3)

    def test_a_feed_that_differs_stops_acceptance(self):
        root = self.build(self.three([["Total revenues", "812.4", "800.5", "777.7"]], [["Total revenues", "777.7", "741.1", "702.3"]]),
                          {"Rev": {"FY2025": 812.4e6, "FY2024": 800.5e6, "FY2023": 777.7e6, "FY2022": 755.5e6, "FY2021": 702.3e6}})
        got, state = self.run_fill(root, ["--doc", "k25", "--table", "1"])
        self.assertEqual(list(state["is-001"]["open"]), ["FY2022"])
        self.assertIn("feed differs", (root / "raw/row_fill/review-is.md").read_text())

    def test_a_restated_year_goes_to_a_reader(self):
        root = self.build(self.three([["Total revenues", "812.4", "800.5", "790.2"]], [["Total revenues", "777.7", "741.1", "702.3"]]),
                          {"Rev": {"FY2025": 812.4e6, "FY2024": 800.5e6, "FY2023": 790.2e6}})
        got, state = self.run_fill(root, ["--doc", "k25", "--table", "1"])
        self.assertIn("FY2023", state["is-001"]["open"])
        self.assertNotIn(("is-001", "FY2023"), got)

    def test_two_rows_with_one_label_do_not_mix(self):
        """ASML: "Contract liabilities", current and noncurrent, in one balance sheet."""
        new = [["Contract liabilities", "1600.6", "1257.1", "1101.1"], ["Contract liabilities", "336.6", "562.5", "480.4"]]
        old = [["Contract liabilities", "322.7", "163.9", "175.9"]]      # the older report prints only the current one
        root = self.build(self.three(new, old), {"cur": {"FY2025": 336.6e6, "FY2024": 562.5e6, "FY2022": 163.9e6, "FY2021": 175.9e6},
                                                 "non": {"FY2025": 1600.6e6, "FY2024": 1257.1e6}})
        p = root / "raw/row_choices/is.json"; p.parent.mkdir(parents=True)
        p.write_text(json.dumps({"id": "is", "lines": [{"line": "noncurrent", "caption": "Contract liabilities", "section": "",
                                                        "from": [{"doc": "k25", "t": 1, "r": 2}]}]}))
        quiet(row_fill.main, ["run", str(root), "--annual-from", "2019", "--quarters-from", "2024"])
        recs = [json.loads(x) for x in (root / "raw/candidates/rowfill-is.jsonl").read_text().splitlines()]
        self.assertEqual({r["period"]: r["value"] for r in recs}, {"FY2025": 1600.6, "FY2024": 1257.1})

    def test_segment_columns_become_their_own_lines(self):
        head = ["Year ended December 31, 2025 East Group", "Year ended December 31, 2025 West Group", "Year ended December 31, 2025 Total"]
        page = html([("Segment information (in millions)", head, [["Segment revenues", "101.5", "202.5", "304.0"]])])
        root = self.build({"k25": (["FY2025"], page, {})})
        quiet(row_fill.main, ["choose", str(root), "--id", "seg", "--doc", "k25", "--table", "1"])
        lines = json.loads((root / "raw/row_choices/seg.json").read_text())["lines"]
        self.assertEqual([ln["column"] for ln in lines], ["east group", "west group", "total"])
        store = row_fill.Rows(root)
        self.assertEqual([x["s"] for x in row_fill.follow(lines[1], store)["FY2025"]], ["202.5"])

    def test_a_flipped_sign_is_carried_on_the_record(self):
        root = self.build(self.three([["Interest expense", "(81.4)", "(80.5)", "(77.7)"]], [["Interest expense", "77.7", "74.1", "70.3"]]),
                          {"Int": {"FY2025": 81.4e6, "FY2024": 80.5e6, "FY2023": 77.7e6, "FY2022": 74.1e6, "FY2021": 70.3e6}})
        got, _ = self.run_fill(root, ["--doc", "k25", "--table", "1"])
        self.assertEqual((got[("is-001", "FY2025")]["value"], got[("is-001", "FY2025")]["line_sign"]), (-81.4, 1))
        self.assertEqual((got[("is-001", "FY2022")]["value"], got[("is-001", "FY2022")]["line_sign"]), (74.1, -1))

    def test_percentages_ignore_the_table_scale(self):
        root = self.build(self.three([["Operating margin", "21.4%", "20.5%", "19.7%"]], [["Operating margin", "19.7%", "18.1%", "17.3%"]]),
                          {"m": {"FY2025": 0.214, "FY2024": 0.205, "FY2022": 0.181}})
        got, _ = self.run_fill(root, ["--doc", "k25", "--table", "1"])
        self.assertIn(("is-001", "FY2022"), got)

    def test_apply_takes_only_printed_cells_and_verify_finds_a_changed_number(self):
        root = self.build(self.three([["Total revenues", "812.4", "800.5", "777.7"]], [["Total revenues", "777.7", "741.1", "702.3"]]))
        self.run_fill(root, ["--doc", "k25", "--table", "1"])
        dec = root / "raw/row_fill/decisions-is.json"
        dec.write_text(json.dumps({"reviewer": "R1", "accept": ["is-001|FY2025", "is-001|FY2024", "is-001|FY2021"], "reject": ["is-001|FY2023"],
                                   "take": [{"cell": "is-001|FY2022", "doc": "k23", "t": 1, "r": 2, "c": 2}]}))
        self.assertEqual(quiet(row_fill.main, ["apply", str(root)])[0], 0)
        self.assertEqual(quiet(row_fill.main, ["status", str(root)])[0], 0)
        self.assertTrue(row_fill.summary(root)[1])
        f = root / "raw/candidates/rowfill-is-read.jsonl"
        self.assertIn('"read_by": "R1"', f.read_text())
        f.write_text(f.read_text().replace("741.1", "714.1"))
        self.assertEqual(quiet(row_fill.main, ["verify", str(root)])[0], 1)
        self.assertFalse(row_fill.summary(root)[1])

    def test_apply_needs_a_reviewer_and_refuses_an_unknown_cell(self):
        root = self.build(self.three([["Total revenues", "812.4", "800.5", "777.7"]], [["Total revenues", "777.7", "741.1", "702.3"]]))
        self.run_fill(root, ["--doc", "k25", "--table", "1"])
        dec = root / "raw/row_fill/decisions-is.json"
        dec.write_text(json.dumps({"accept": ["is-001|*"]}))
        self.assertEqual(quiet(row_fill.main, ["apply", str(root)])[0], 2)
        dec.write_text(json.dumps({"reviewer": "R1", "take": [{"cell": "is-001|FY2022", "doc": "k23", "t": 9, "r": 2, "c": 2}]}))
        self.assertEqual(quiet(row_fill.main, ["apply", str(root)])[0], 1)

    def test_accept_false_sends_everything_to_a_reader(self):
        docs = self.three([["Total revenues", "812.4", "800.5", "777.7"]], [["Total revenues", "777.7", "741.1", "702.3"]])
        root = self.build(docs, {"Rev": {"FY2025": 812.4e6, "FY2024": 800.5e6, "FY2023": 777.7e6}})
        got, _ = self.run_fill(root, ["--doc", "k25", "--table", "1"])
        self.assertEqual(len(got), 3)
        p = root / "raw/row_choices/is.json"
        p.write_text(json.dumps({**json.loads(p.read_text()), "accept": False}))
        quiet(row_fill.main, ["run", str(root)])
        self.assertEqual((root / "raw/candidates/rowfill-is.jsonl").read_text(), "")

    def test_rounding(self):
        self.assertTrue(row_fill.same(4856826e3, 4856.8e6, 1e5))
        self.assertTrue(row_fill.same(1853.6e6, 1853.7e6, 1e5))          # one in the last digit of a long number
        self.assertFalse(row_fill.same(15.0e6, 15.1e6, 1e5))             # not in a short one
        self.assertEqual(row_fill.grain(4856800000), 100000)
        self.assertEqual(row_fill.grain(4000000000), 4000000)            # never more than 0.1%


class Others(unittest.TestCase):
    def test_sept_is_september(self):
        self.assertEqual(table_store.header_period("Three Months Ended Sept 30, 2018", "", "", {"annual": True, "interim_month": None}, 12), "3Q18")
        self.assertEqual(table_store.month_of("Sep. 30"), 9)

    def test_two_wrong_accepted_numbers_need_a_reader_for_all(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            def write(name, n):
                (d / (name + ".json")).write_text(json.dumps({"population": 100, "items": [{"key": "%s%d" % (name, i)} for i in range(n)]}))
            write("sample_blanks", 2); write("sample_values", 2); write("sample_accepted", 5)
            ok = [{"key": "sample_blanks%d" % i, "verdict": "blank_is_right"} for i in range(2)] + \
                 [{"key": "sample_values%d" % i, "verdict": "right"} for i in range(2)]
            def acc(wrong):
                (d / "verdicts_a.json").write_text(json.dumps(ok + [{"key": "sample_accepted%d" % i, "verdict": "wrong" if i < wrong else "right"} for i in range(5)]))
                return quiet(audit_sample.result, d)[0]
            self.assertEqual([acc(0), acc(1), acc(2)], [0, 0, 4])

    def test_accepted_numbers_are_found_by_their_candidate_ref(self):
        with tempfile.TemporaryDirectory() as d:
            ws = Path(d); (ws / "raw").mkdir()
            cells = [{"metric_id": "m1", "period": "FY2025", "candidate_ref": "rowfill-is.jsonl#L1"},
                     {"metric_id": "m2", "period": "FY2025", "candidate_ref": "rowfill-is-read.jsonl#L1"},
                     {"metric_id": "m3", "period": "FY2025", "candidate_ref": "stmt.jsonl#L1"}]
            (ws / "raw/selected_observations.json").write_text(json.dumps({"cells": cells}))
            model = {"sheets": [{"name": "Income Statement", "blocks": [{"rows": [{"id": "a", "metric_id": "m1"}, {"id": "b", "metric_ids": ["m2", "m3"]}]}]}]}
            self.assertEqual(audit_sample.script_filled(ws, model), {("Income Statement", "a", "FY2025")})

    def test_no_row_fill_is_not_a_failure(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(row_fill.summary(d), ("Numbers filled by script (row_fill.py): not used", True))


class AuditFill(unittest.TestCase):
    """tools/audit_fill.py: findings of the audit-company-model skill become observations only when unit, sign and
    size are certain."""

    def setUp(self):
        import audit_fill
        self.af = audit_fill
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.d = Path(t.name)
        self.ws, self.aud = self.d / "ws", self.d / "audit_1"
        (self.ws / "raw/observations").mkdir(parents=True)
        (self.aud / "findings").mkdir(parents=True)
        reg = [{"metric_id": "rev", "unit": "USD millions", "basis_id": "b", "kind": "actual", "measurement_type": "flow", "applicable_periods": ["FY2023", "1Q24"]},
               {"metric_id": "cost", "unit": "USD millions", "basis_id": "b", "kind": "actual", "measurement_type": "flow", "applicable_periods": ["FY2023", "FY2024"]},
               {"metric_id": "eps", "unit": "USD per share", "basis_id": "b", "kind": "actual", "measurement_type": "ratio", "applicable_periods": ["FY2023", "FY2024"]},
               {"metric_id": "mix", "unit": "fraction", "basis_id": "b", "kind": "actual", "measurement_type": "ratio", "applicable_periods": ["FY2023", "FY2024"]}]
        (self.ws / "raw/metric_register.json").write_text(json.dumps({"metrics": reg}))
        old = {"rev": (100.0, 100000), "cost": (-60.0, 60000), "eps": (2.5, 2.5), "mix": (0.4, 40)}
        (self.ws / "raw/observations/a.jsonl").write_text("".join(json.dumps(
            {"observation_id": k, "metric_id": k, "period": "FY2023", "status": "sourced", "value": v, "raw_value": r}) + "\n" for k, (v, r) in old.items())
            + json.dumps({"observation_id": "nd", "metric_id": "cost", "period": "FY2024", "status": "ndisclosed"}) + "\n")
        (self.ws / "raw/workbook_cell_map.json").write_text(json.dumps({"cells": [{"metric_id": k, "sheet": "IS", "row_id": "r_" + k, "period": "FY2023"} for k in old]}))
        (self.ws / "raw/document_plan.json").write_text(json.dumps({"documents": [{"id": "10k-fy2024", "url": "https://x/1.htm"}]}))
        (self.aud / "docs.json").write_text(json.dumps([{"doc_id": "a24", "url": "https://x/1.htm"}, {"doc_id": "new", "title": "Deck", "url": "https://x/2.pdf"}]))
        (self.aud / "grid.csv").write_text("sheet,row_id,period,value\n" + "".join("IS,r_%s,FY2023,%s\n" % (k, v) for k, (v, _) in old.items()))

    def fill(self, *cells):
        (self.aud / "findings/cells_to_fill.jsonl").write_text("".join(json.dumps(
            {"sheet": "IS", "row_id": "r_" + m, "label": m, "period": "FY2024", "value": v, "value_printed": str(v), "unit": u, "doc_id": doc, "locator": "p 1",
             "status": "fill", "readers": ["R"], "confirmed_by": "K"}) + "\n" for m, v, u, doc in cells))
        code, _ = quiet(self.af.main, [str(self.aud), str(self.ws)])
        got = [json.loads(x) for x in (self.ws / "raw/observations/auditfill-audit-1.jsonl").read_text().splitlines()]
        return code, {o["metric_id"]: o["value"] for o in got}, (self.ws / "raw/auditfill_todo.md").read_text()

    def test_units_and_signs(self):
        code, got, _ = self.fill(("rev", 110500, "$ thousands", "a24"), ("cost", 65, "$ millions", "a24"), ("eps", 2.71, "$", "a24"), ("mix", 41, "%", "a24"))
        self.assertEqual((code, got), (0, {"rev": 110.5, "cost": -65.0, "eps": 2.71, "mix": 0.41}))
        reg = json.loads((self.ws / "raw/metric_register.json").read_text())["metrics"]
        self.assertEqual(reg[0]["applicable_periods"], ["FY2023", "FY2024", "1Q24"])          # the row's periods are extended
        sel = json.loads((self.ws / "raw/selections.json").read_text())["selections"]
        self.assertEqual([(s["metric_id"], s["period"]) for s in sel], [("cost", "FY2024")])   # over the earlier "not disclosed"

    def test_uncertain_values_go_to_the_list(self):
        code, got, todo = self.fill(("rev", 110500, "$ millions", "a24"), ("mix", 41, "$ millions", "a24"), ("eps", 2.71, "$", "new"))
        self.assertEqual((code, got), (3, {}))
        self.assertIn("does not fit the size of the row", todo)
        self.assertIn("convert by hand", todo)
        self.assertIn("Documents to add to the plan", todo)

    def test_a_filled_cell_is_not_overwritten(self):
        (self.ws / "raw/observations/b.jsonl").write_text(json.dumps({"observation_id": "x", "metric_id": "rev", "period": "FY2024", "status": "sourced", "value": 111.0, "raw_value": 111.0}) + "\n")
        self.assertIn("already holds an observation", self.fill(("rev", 110.5, "$ millions", "a24"))[2])

    def test_a_placeholder_is_not_an_address(self):
        import audit_tools
        (self.d / "plan.json").write_text(json.dumps({"documents": [{"id": "c1", "category": "earnings call transcript", "periods": ["1Q24"], "url": "TBD"}]}))
        (self.d / "census.jsonl").write_text(json.dumps({"title": "2Q24 call", "type": "transcript", "date": "2024-08-01", "periods_covered": ["2Q24"], "url": "TBD"}) + "\n")
        quiet(audit_tools.main, ["audit_tools.py", "census", str(self.aud), str(self.d / "plan.json"), str(self.d / "census.jsonl")])
        self.assertIn("2Q24 call", (self.aud / "missing_docs.md").read_text())


class Routing(unittest.TestCase):
    """tools/make_brief.py names the model for each job."""

    def job(self, title, reference="research-and-verify.md", job=None):
        import argparse
        import make_brief
        return make_brief.job_of(argparse.Namespace(job=job, reference=reference), title)

    def test_every_template_has_a_kind_of_job(self):
        import make_brief
        text = (SKILL / "references/research-and-verify.md").read_text(encoding="utf-8")
        found = {t.split(".")[0] for _, _, t in make_brief.headings(text) if t[:1].isdigit()}
        self.assertLessEqual(set(make_brief.JOBS), found)                      # no entry for a template that is gone
        self.assertLessEqual(found - set(make_brief.JOBS), {"0", "1", "7"})    # these are not agent templates

    def test_a_wrong_answer_nothing_catches_stays_on_the_main_model(self):
        import make_brief
        for t in ("0A. Row choice", "1C. Disclosure inventory", "1E. Assembler", "4. Comparability checker", "5. Verification gates"):
            self.assertEqual(make_brief.MODEL[self.job(t)], "main", t)
        for ref in ("independent-audit.md", "data-schema.md"):
            self.assertEqual(make_brief.MODEL[self.job("Step A4: triage", ref)], "main")

    def test_the_brief_prints_and_records_the_model(self):
        import make_brief
        with tempfile.TemporaryDirectory() as d:
            ws = Path(d)
            (ws / "slice.md").write_text("Fill the lines of 10k-fy2025 t41-t48.")
            _, out = quiet(make_brief.main, ["write", str(ws), "--id", "x1", "--template", "1E", "--slice", str(ws / "slice.md")])
            self.assertEqual(json.loads((ws / "raw/briefs/x1.json").read_text())["model"], "main")
            quiet(make_brief.main, ["write", str(ws), "--id", "x2", "--template", "1E", "--slice", str(ws / "slice.md"), "--model", "haiku"])
            self.assertEqual(json.loads((ws / "raw/briefs/x2.json").read_text())["model"], "haiku")


if __name__ == "__main__":
    unittest.main()
