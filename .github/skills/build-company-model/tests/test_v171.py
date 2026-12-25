"""v1.7.1: documents and places in the reader's words; stated figures compared at their printed decimals; blanks that one
reader explained are searched again; conference presentations and Regulation FD filings; settings and wording."""
import argparse
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from openpyxl import load_workbook

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_guide_history import actual, rec  # noqa: E402
from test_v15 import A, Blanks, SKILL, html, values, workspace  # noqa: E402
import analysis_sheets  # noqa: E402
import auto_blanks  # noqa: E402
import blank_recheck  # noqa: E402
import build_workbook  # noqa: E402
import disclosure_inventory  # noqa: E402
import doc_names  # noqa: E402
import document_types  # noqa: E402
import grid_audit  # noqa: E402
import guide_history as gh  # noqa: E402
import result_page  # noqa: E402


def D(i, category="", periods=(), **kw):
    return {"id": i, "category": category, "periods": list(periods), "status": "reviewed", **kw}


class Names(unittest.TestCase):
    def test_names_come_from_the_plan_and_never_repeat_for_two_documents(self):
        n = doc_names.names({"documents": [
            D("10k-fy2025", "10-K annual report (SEC)", ["FY2025", "FY2024"], accession="0000000001-26-000001"),
            D("10k-fy2025-seg", "10-K annual report - segment note", ["FY2025"], accession="0000000001-26-000001"),
            D("rel-3q26", "earnings release, 8-K exhibit 99.1 (SEC)", ["3Q26", "3Q25"]),
            D("20F-FY2025", "Annual report on Form 20-F", ["FY2025"], filed="2026-02-11"),
            D("AR-FY2025", "Annual Report (statutory; amounts come from the 20-F)", ["FY2025"], filed="2026-03-01"),
            D("q4Q21-fs", "6-K Exhibit (Q4 results package): financials.htm", ["4Q21", "FY2021"]),
            D("raymond-james-2016", "Presentation at the Raymond James conference", ["2Q16"], filed="2016-03-08"),
            D("inv-a", "standing investor presentation", ["2Q26"], filed="2026-05-04"),
            D("inv-b", "standing investor presentation", ["2Q26"], filed="2026-05-30"),
            D("day-x", "Investor Day materials (6-K exhibit)", ["FY2024"], reader_name="Investor Day 2024, chief executive"),
            D("iday2024-exhibit992", "Investor Day materials (6-K exhibit)", ["FY2024"]),
            D("iday2024-exhibit993", "Investor Day materials (6-K exhibit)", ["FY2024"])]})
        self.assertEqual(n, {
            "10k-fy2025": "FY2025 Form 10-K", "10k-fy2025-seg": "FY2025 Form 10-K", "rel-3q26": "3Q26 earnings release",
            "20F-FY2025": "FY2025 Form 20-F", "AR-FY2025": "FY2025 annual report", "q4Q21-fs": "4Q21 financial statements",
            "raymond-james-2016": "Raymond James 2016 conference presentation", "inv-a": "Investor presentation, 4 May 2026",
            "inv-b": "Investor presentation, 30 May 2026", "day-x": "Investor Day 2024, chief executive",
            "iday2024-exhibit992": "Investor Day 2024 materials (exhibit 99.2)", "iday2024-exhibit993": "Investor Day 2024 materials (exhibit 99.3)"})

    def test_an_id_without_a_plan_entry(self):
        for i, want in (("release-4q26", "4Q26 earnings release"), ("release-4q26-ex992", "4Q26 earnings release supplement"), ("10q-3q25", "3Q25 Form 10-Q"),
                        ("8k-2025-01-02", "Form 8-K, 2 Jan 2025"), ("recast-10k-fy2021", "8-K recast (Form 10-K FY2021)"), ("call-4q26", "4Q26 earnings call")):
            self.assertEqual(doc_names.words(i), want)

    def test_a_place_keeps_table_and_page_and_drops_our_line_numbers(self):
        for text, want in (
                ("Consolidated Balance Sheets (Item 8), docs/10k-fy2015.txt line 5186 (statement lines 5174-5420)", ("Consolidated Balance Sheets (Item 8)", "")),
                ("Condensed Consolidated Statements of Cash Flows, Form 10-Q page 4, column 'Nine Months Ended September 30, 2024', row 'Dividends paid' (docs/10q-3q25.txt line 262)",
                 ("Condensed Consolidated Statements of Cash Flows, Form 10-Q page 4", "Dividends paid")),
                ("Note 18 Personnel - FTEs per sector; row 'Payroll employees'; column '2022' (HTML table #841; Notes (in millions))", ("Note 18 Personnel - FTEs per sector", "Payroll employees")),
                ("R5.htm (Consolidated Balance Sheets), column 'as of 2025-12', caption 'Total Liabilities'", ("Consolidated Balance Sheets", "Total Liabilities")),
                ("Item 5, cash flow table (HTML table 247, Annual Report p.58), column 2018 (prior-year comparative column, footnote 1)", ("Item 5, cash flow table (Annual Report p.58)", "")),
                ("Ratios and Other Data (HTML table 6 of 8), row 'Net bookings'", ("Ratios and Other Data", "Net bookings")),
                ("Debt note, line of credit (docs/10k-fy2018.txt line 8172)", ("Debt note, line of credit", "")),
                ("Quarterly Summary (slide 7 (embedded text layer)), row 'Basic net income per share', column 'Dec 31, 2025'", ("Quarterly Summary (slide 7)", "Basic net income per share"))):
            self.assertEqual(doc_names.place(text), want)

    def test_note_groups_periods_and_names_a_line_the_document_calls_otherwise(self):
        line = doc_names.note_line([("FY2024", "10k-fy2025", "Balance Sheets, row 'Trade receivables' (docs/a.txt line 5)"), ("FY2025", "10k-fy2025", "Balance Sheets, row 'Trade receivables' (docs/a.txt line 6)"),
                                    ("3Q26", "10q-3q26", "Balance Sheets, page 3")], {}, "Accounts receivable, net")
        self.assertEqual(line, 'Sources:\nFY2024, FY2025: FY2025 Form 10-K, Balance Sheets, line "Trade receivables"\n3Q26: 3Q26 Form 10-Q, Balance Sheets, page 3')
        self.assertNotIn("line", doc_names.note_line([("FY2025", "10k-fy2025", "Note 5, row 'Inventories, net'")], {}, "Inventories, net (Note 5)"))


class Guides(unittest.TestCase):
    def test_half_of_the_last_printed_decimal(self):
        for value, quote, want in ((13.0, "EPS of $13.00", .005), (15, "grew 15%", .5), (1100, "capex of $1.1 billion", 50), (4.3, "no number here", 0), (1100, "of $1,100 million", .5)):
            self.assertAlmostEqual(gh.printed_half(value, quote), want, msg=quote)

    def sheet(self, stated, quote, shown):
        guide = rec(metric="eps", unit="USD per share", kind="point", point=13.2, low=None, high=None)
        done = actual(stated, gid="ra", metric="eps", unit="USD per share", quote=quote)
        sid = next(iter(gh.build_series([guide])))
        acts = {sid: {"origin": "model", "value": shown, "basis": guide["basis"], "unit": "USD per share", "source": {"doc_id": "model IS:eps", "locator": "FY2025"}, "formula": None}}
        return json.dumps(gh.guide_history_sheet([guide, done], acts, "X", doc_words_of={done["source"]["doc_id"]: "4Q25 earnings release"}))

    def test_a_figure_with_two_decimals_is_compared_at_two_decimals(self):
        told = self.sheet(13.0, "Diluted EPS was $13.00 for the year", 13.4)
        self.assertIn("The 4Q25 earnings release states", told)
        self.assertNotIn("this workbook shows", self.sheet(13.0, "Diluted EPS was about $13 for the year", 13.4))

    def test_the_company_row_is_no_actual_of_a_segment(self):
        spec = {"growth": "IS:total", "china": "SEG:china", "growth|GAAP|EUV": "SEG:euv"}
        self.assertEqual(gh._mapping_for(spec, "growth", "GAAP", "Service", {"company", "Service"}), (None, None))
        self.assertEqual(gh._mapping_for(spec, "growth", "GAAP", "Service", {"Service", "EUV"}), (None, None))
        self.assertEqual(gh._mapping_for(spec, "growth", "GAAP", "EUV", {"Service", "EUV"})[1], "SEG:euv")
        self.assertEqual(gh._mapping_for(spec, "china", "GAAP", "China", {"China"})[1], "SEG:china")     # guided for one segment only
        guides = [rec(metric="growth", segment=s) for s in ("company", "Service")]
        self.assertEqual(gh.segments_without_mapping(guides, {"guide_actuals": spec}), ["growth|%s|Service" % guides[1]["basis"]])

    def test_years_kept_out_of_a_mapping(self):
        r = rec()
        model = {"company": {"currency": "USD"}, "periods": {"annual": [{"label": r["fiscal_year"]}], "quarterly": []}, "sheets": []}
        for extra, there in (({}, True), ({"record_years": [r["fiscal_year"]]}, False), ({"only_years": ["FY2001"]}, False), ({"only_years": [r["fiscal_year"]]}, True)):
            got = gh.resolve_model_actuals(model, {"guide_actuals": {r["metric"]: {"ref": "IS:x", **extra}}}, [r])
            self.assertEqual(bool(got), there, extra)


    def test_exported_values_stand_in_for_the_evaluator(self):
        r = rec(metric="growth", unit="% growth", basis="GAAP", fiscal_year="FY2025")
        model = {"company": {"currency": "USD"}, "periods": {"annual": [{"label": "FY2024"}, {"label": "FY2025"}], "quarterly": []}, "sheets": [
            {"name": "Income Statement", "short": "IS", "kind": "statement", "blocks": [{"role": "filed", "rows": [
                {"id": "rev", "label": "Revenue", "type": "input", "values": {"FY2024": 100, "FY2025": 115.6}},
                {"id": "g", "label": "% growth y/y", "type": "growth_yoy", "of": "rev", "fmt": "pct"}]}]}]}
        for values in (None, {"IS:g": {"FY2025": 0.156}}):
            got = next(iter(gh.resolve_model_actuals(model, {"guide_actuals": {"growth": "IS:g"}}, [r], link=False, values=values).values()))
            self.assertAlmostEqual(got["value"], 15.6)

    def test_the_opposite_sign_warning_reads_the_sheet_as_it_is_written(self):
        sys.path.insert(0, str(SKILL / "tools"))
        import model_warnings
        from openpyxl import Workbook
        guides = [rec(gid="a", metric="tax_rate", low=22.0, high=24.0), rec(gid="b", metric="margin", low=5.0, high=6.0)]
        acts = {sid: {"origin": "model", "value": -64.2 if "tax" in sid else 5.5, "unit": guides[0]["unit"], "basis": guides[0]["basis"], "sheet_name": "IS", "row_label": "x",
                      "source": {"doc_id": "model IS:x", "locator": "FY2025"}, "formula": "='IS'!C%d" % (5 if "tax" in sid else 6)} for sid in gh.build_series(guides)}
        with tempfile.TemporaryDirectory() as t:
            wb = Workbook()
            wb.active.title = "IS"
            wb["IS"]["C3"] = guides[0]["fiscal_year"]
            m = wb.create_sheet("_Model Row Map")
            for row in (["sheet", "row_id", "row", "block", "type"], ["IS", "tax", 5, 1, "input"], ["IS", "gm", 6, 1, "input"]):
                m.append(row)
            wb.save(Path(t) / "model.xlsx")
            fy = guides[0]["fiscal_year"]
            (Path(t) / "model_values.json").write_text(json.dumps({"rows": [{"sheet": "IS", "id": "tax", "values": {fy: -.642}}, {"sheet": "IS", "id": "gm", "values": {fy: .055}}]}))
            got = model_warnings.guide_signs({"sheets": [gh.guide_history_sheet(guides, acts, "X")]}, Path(t))
        self.assertEqual([(x["year"], x["actual"]) for x in got], [(fy, -.642)])


class Recheck(unittest.TestCase):
    ROWS = [{"id": "book", "label": "Net bookings of systems (units)", "type": "input", "values": {"FY2023": 241, "FY2024": 303}},
            {"id": "gm", "label": "International gross margin (as printed)", "type": "input", "fmt": "pct", "values": {"FY2024": .2215, "1Q25": .2101, "2Q25": .2233}},
            {"id": "sales", "label": "International sales", "type": "input", "values": {"FY2024": 10000, "FY2025": 10000, "1Q25": 10000, "2Q25": 10000}},
            {"id": "gp", "label": "International gross profit", "type": "input", "values": {"FY2024": 2215, "FY2025": 2091, "1Q25": 2101, "2Q25": 2233}},
            {"id": "gm_c", "label": "International gross margin", "type": "calc", "fmt": "pct", "expr": "{gp}/{sales}"}]

    def docs(self, unit=656, said="International gross margin was 20.91% of sales in fiscal 2025, on higher volume of branded products."):
        return {"k24": (["FY2024", "FY2023"], html([("Ratios and other data", ["2024", "2023"], [["Net bookings of systems (in units)", "303", "241"], ["Payroll employees", "5,001", "4,870"]])]), {}),
                "k25": (["FY2025", "FY2024"], html([("Ratios and other data", ["2025", "2024"], [["Net bookings of systems (in units)", str(unit), "303"], ["Payroll employees", "5,120", "5,001"]])], said), {})}

    def reasons(self, reader="r1", more=()):
        base = {"scope": "annual", "reason": "after_last_disclosure", "docs": ["k24", "k25"], "comparative_checked": "k24", "boundary": "FY2024", "from": "FY2025", "note": "no longer printed"}
        return {reader: [{"sheet": "Segments", "row_id": r, **base} for r in ("book", "gm")], **dict(more)}

    def run_check(self, docs=None, reasons=None, settled=None):
        with tempfile.TemporaryDirectory() as t:
            Blanks().build(t, self.ROWS, docs or self.docs())
            root = Path(t)
            (root / "raw" / "blank_cells").mkdir()
            for name, entries in (reasons or self.reasons()).items():
                (root / "raw" / "blank_cells" / (name + ".json")).write_text(json.dumps({"entries": entries}))
            if settled:
                (root / "raw" / "blank_recheck.json").write_text(json.dumps({"settled": settled}))
            return blank_recheck.check(root, root / "outputs" / "R")

    def test_a_number_under_the_rows_name_and_a_margin_told_in_a_sentence_are_found(self):
        r = self.run_check()
        self.assertEqual({(x["kind"], x["row_id"], x["period"], x["doc_id"]) for x in r["places"]}, {("named", "book", "FY2025", "k25"), ("twin", "gm", "FY2025", "k25")})
        self.assertEqual((r["status"], r["open"]), ("blocked", 2))
        self.assertIn("656", next(x["place"] for x in r["places"] if x["kind"] == "named"))

    def test_a_reader_settles_a_place_with_a_reason(self):
        entry = {"sheet": "Segments", "row_id": "book", "period": "FY2025", "doc_id": "k25", "by": "br-1", "why": "counts upgrades too, another definition"}
        r = self.run_check(settled=[entry, {**entry, "row_id": "gm"}])
        self.assertEqual((r["status"], r["settled"]), ("pass", 2))
        self.assertEqual(self.run_check(settled=[{**entry, "why": "no"}])["status"], "fail")

    def test_silent_documents_give_no_place_and_two_readers_leave_only_the_calculated_twin(self):
        silent = {"k24": self.docs()["k24"], "k25": (["FY2025", "FY2024"], html([("Ratios and other data", ["2025"], [["Payroll employees", "5,120"]])]), {})}
        self.assertEqual(self.run_check(docs=silent)["places"], [])
        both = self.reasons("r2", self.reasons("r1").items())
        self.assertEqual([x["kind"] for x in self.run_check(reasons=both)["places"]], ["twin"])


class Documents(unittest.TestCase):
    def check(self, filings, read=(), docs=()):
        with tempfile.TemporaryDirectory() as t:
            (Path(t) / "raw").mkdir()
            if filings is not None:
                (Path(t) / "raw" / "filings.json").write_text(json.dumps({"filings": filings}))
            plan = {"documents": [D("k", "10-K annual report", ["FY2025"], accession="0000000009-26-000001"), *docs], "filings_read": list(read)}
            return document_types.fd_filings(t, plan, plan["documents"], ["FY2024", "FY2025"])

    def test_regulation_fd_filings_are_in_the_plan_or_read(self):
        f = lambda day, acc, items="7.01,9.01": {"form": "8-K", "filed": day, "acc": acc, "items": items}  # noqa: E731
        filings = [f("2025-03-04", "0000000009-25-000004"), f("2025-06-12", "0000000009-25-000006"), f("2025-07-24", "0000000009-25-000007", "2.02,9.01"), f("2023-03-01", "0000000009-23-000003")]
        self.assertEqual(self.check(filings), (["2025-03-04 0000000009-25-000004", "2025-06-12 0000000009-25-000006"], []))
        conference = D("rj-2025", "Presentation at the Raymond James conference", ["4Q24"], accession="0000000009-25-000004")
        from_site = D("day", "investor day presentation, IR site PDF", ["1Q25"], date="2025-06-12")
        self.assertEqual(self.check(filings, docs=[conference, from_site]), ([], []))
        self.assertEqual(self.check(filings[:1], read=[{"accession": "0000000009-25-000004", "holds": "press release on a new director, no figures"}]), ([], []))
        self.assertEqual(len(self.check(filings[:1], read=[{"accession": "0000000009-25-000004", "holds": "-"}])[1]), 1)
        self.assertIn("filings.json is missing", self.check(None)[0][0])

    def test_a_conference_deck_is_no_results_deck(self):
        self.assertEqual(document_types.kinds_of(D("jpm-2025", "slides")), {"conference presentation"})
        self.assertEqual(document_types.kinds_of(D("x", "earnings conference call transcript")), {"call"})


class Wording(unittest.TestCase):
    def test_the_sheet_says_whether_a_person_checked(self):
        self.assertEqual(grid_audit.person_names(["ps-3", "auto", "person: Chenyu", "analyst", "analyst-2", "personnel"]), ["Chenyu", "the analyst"])
        grid = argparse.Namespace(order={"FY2024": 0, "FY2025": 1}, rows=[])
        result = {"unresolved_total": 0, "grid_cells": 4, "populated": 2, "explained": 2}
        cell = lambda by: ("explained", ("agent:x", "cell", "not_disclosed", 0, {"docs": ["10k-fy2025"], "reviewers": by, "note": "n"}, False), [])  # noqa: E731
        text = lambda *by: json.dumps(grid_audit.audit_sheet(grid, {("S", "r%d" % i, "FY2025"): cell(b) for i, b in enumerate(by)}, {}, result))  # noqa: E731
        self.assertIn("no person has checked these lines", text(["ps-1", "ps-2"]))
        told = text(["ps-1", "ps-2"], ["ps-1", "person:Chenyu"])
        self.assertIn("1 of the 2 lines were checked by a person (Chenyu)", told)
        self.assertNotIn("no person", told)

    def test_open_script_numbers_count_as_a_check(self):
        with tempfile.TemporaryDirectory() as t:
            root, run = Path(t), Path(t) / "outputs" / "R"
            run.mkdir(parents=True)
            (root / "raw").mkdir()
            manifest = {"status": "verified_draft", "checks": [{"script": "build_workbook.py", "exit_code": 0, "state": "pass", "log": "build.log"}]}
            import row_fill
            for summary, line, bad in ((("Numbers filled by script (row_fill.py): 4 accepted, 21 still open", False), "1 of 2 checks pass", 1),
                                       (("Numbers filled by script (row_fill.py): 25 accepted, 0 still open", True), "2 of 2 checks pass", 0),
                                       (("Numbers filled by script (row_fill.py): not used", True), "1 of 1 checks pass", 0)):
                with patch.object(row_fill, "summary", return_value=summary):
                    out = result_page.write_result(root, run, manifest)
                self.assertIn(line, (run / "RESULT.md").read_text())
                self.assertEqual(len(out["checks_not_passing"]), bad)

    def test_margin_decimals_is_a_setting(self):
        self.assertEqual(analysis_sheets.fine({}), ("pct", "ps3"))
        self.assertEqual(analysis_sheets.fine({"margin_decimals": 2}), ("pct2", "ps4"))
        self.assertIn("margin_decimals", analysis_sheets.SPEC_KEYS)


class Earlier(unittest.TestCase):
    """Changes that came with the Cencora build and had no test."""

    def test_a_reason_covers_only_the_years_it_names(self):
        rows = [{"id": "x", "label": "Sites opened in the year", "type": "input", "values": {"FY2025": 12, "1Q25": 3, "2Q25": 4, "3Q25": 5}},
                {"id": "x_ytd", "label": "Sites opened, YTD", "type": "input", "values": {"2Q25": 7, "3Q25": 12}}]
        docs = {"q1": (["1Q25"], html([("Sites", ["Three Months Ended March 31, 2025"], [["Sites opened in the year", "3"]])]), {}),
                "k25": (["FY2025"], html([("Sites", ["2025"], [["Sites opened in the year", "12"]])]), {})}
        entry = {"sheet": "Segments", "row_id": "x_ytd", "scope": "all", "reason": "not_applicable"}
        got = {}
        for name, more in (("whole", {}), ("ranged", {"from": "2Q25", "to": "3Q25"})):
            with tempfile.TemporaryDirectory() as t:
                Blanks().build(t, rows, docs)
                (Path(t) / "raw" / "blank_cells").mkdir()
                (Path(t) / "raw" / "blank_cells" / "r1.json").write_text(json.dumps({"entries": [{**entry, **more}]}))
                reasons = auto_blanks.run(Path(t), Path(t) / "outputs" / "R")[0]["entries"]
                got[name] = sorted(p for e in reasons if e["row_id"] == "x_ytd" for p in e["periods"])
        self.assertEqual(got["whole"], [])          # the reader's entry speaks for every cell of the row
        self.assertIn("1Q25", got["ranged"])        # and here only for the quarters it names

    def test_a_row_of_a_table_sheet_is_a_home_only_with_a_figure(self):
        from openpyxl import Workbook
        with tempfile.TemporaryDirectory() as t:
            wb = Workbook()
            wb.active.title = "Acquisitions"
            for row in (["Purchase price allocations"], ["Goodwill", None, 12.5], ["Note: preliminary"], [None, "Net assets", "=C2+1"]):
                wb["Acquisitions"].append(row)
            m = wb.create_sheet("_Model Row Map")
            m.append(["sheet", "row_id", "row", "block", "type"])
            m.append(["Income Statement", "rev", 5, 1, "input"])
            wb.create_sheet("Income Statement")
            wb.save(Path(t) / "m.xlsx")
            labels, _ = disclosure_inventory.model_labels(Path(t) / "m.xlsx", None)
        self.assertEqual({k for k in labels if k.startswith("Acquisitions:")}, {"Acquisitions:Goodwill", "Acquisitions:Net assets"})

    def model(self, table_formula='="Checks: all 2 check cells pass"'):
        change = {"old_basis_through": "FY2024", "old_basis_through_q": None, "old": "Old", "new": "New", "source": "10-K"}
        return {"company": {"name": "S", "ticker": "S", "currency": "USD", "units": "$m"},
                "periods": {"annual": [{"label": a, "end": a} for a in A], "quarterly": [], "scrap_cols": 5},
                "sheets": [{"name": "Cover", "kind": "table", "table": [["S"], [{"contents": True}]]},
                           {"name": "Income Statement", "short": "IS", "kind": "statement", "blocks": [{"title": "FACE", "rows": [
                               {"id": "rev", "label": "Revenue", "type": "input", "values": {"FY2024": 5, "FY2025": 6}, "definition_changes": [change]},
                               {"id": "g", "label": "% growth", "type": "growth_yoy", "of": "rev", "fmt": "pct"},
                               {"id": "c", "label": "check", "type": "check", "expr": "{rev}-{rev}"}]}]},
                           {"name": "Deals", "kind": "table", "check_summary": {"cell": "A1"}, "table": [[table_formula], ["Goodwill", 5]]}]}

    def test_cover_turns_red_on_the_rows_of_the_checks(self):
        with tempfile.TemporaryDirectory() as t:
            Path(t, "m.json").write_text(json.dumps(self.model()))
            r = subprocess.run([sys.executable, build_workbook.__file__, t + "/m.json", t + "/m.xlsx"], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            ws = load_workbook(t + "/m.xlsx")["Cover"]
            at = {str(ws.cell(r, 2).value): r for r in range(ws.max_row, 0, -1)}
            first, last = at["Sheet"], at["All sheets"]
            self.assertIn("Deals", at)
            ranges = [str(x.sqref) for x in ws.conditional_formatting if str(x.sqref).startswith("K")]       # the column of results
            rows = {n for x in ranges for n in range(int(x.split(":")[0][1:]), int(x.split(":")[-1][1:]) + 1)}
            self.assertTrue({at["Income Statement"], at["Deals"], last} <= rows, (ranges, at))
            self.assertNotIn(last + 2, rows)
            self.assertGreater(min(rows), first)


if __name__ == "__main__":
    unittest.main()
