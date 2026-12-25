"""v1.8: the look of the workbook (look.py), the generated front pages (front_page.py), and everything that reads the new layout."""
import contextlib
import copy
import io
import json
import re
import shutil
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "scripts"))
sys.path.insert(0, str(HERE.parent / "tools"))
from openpyxl import load_workbook  # noqa: E402

import audit_grid  # noqa: E402
import build_workbook as bw  # noqa: E402
import front_page  # noqa: E402
import grid_audit  # noqa: E402
import look  # noqa: E402
import store_results  # noqa: E402
import verify_model as vm  # noqa: E402
import workbook_check as wc  # noqa: E402

YEARS = ["FY2021", "FY2022", "FY2023", "FY2024", "FY2025"]
QUARTERS = [f"{q}Q{y}" for y in (24, 25) for q in (1, 2, 3, 4)]


def inp(rid, label, *years, **k):
    """An input row: five years, and quarters of a quarter of the year each."""
    v = dict(zip(YEARS, years))
    q = {f"{n}Q{y[-2:]}": v[y] / 4 for y in ("FY2024", "FY2025") for n in (1, 2, 3, 4) if v.get(y) is not None}
    return {"id": rid, "label": label, "type": "input", "values": {k_: x for k_, x in {**v, **q}.items() if x is not None}, **k}


def model():
    share = "% of total revenues, 10-K Item 1"
    return {
        "company": {"name": "Test Materials", "ticker": "TST", "currency": "USD", "units": "$ in millions except per-share data",
                    "model_date": "2026-01-31", "latest_reported": "4Q25 (quarter ended 31 Dec 2025; 10-K filed 30 Jan 2026)"},
        "periods": {"annual": [{"label": y, "end": "Dec-" + y[-2:]} for y in YEARS],
                    "quarterly": [{"label": q, "end": "x"} for q in QUARTERS]},
        "sheets": [
            {"name": "Cover", "kind": "table", "table": [
                [{"text": "Test Materials — historical financial model", "bold": True}], ["Fiscal year", "Calendar year"],
                ["Model date", "2026-01-31"], ["Window", "FY2021–FY2025"], ["Limits", "Two call transcripts could not be obtained."],
                [{"text": "Colour legend", "bold": True}], ["Blue", "typed in"], ["Black", "formula"],
                [{"text": "Sheets", "bold": True}], ["Cover"], ["Income Statement"]]},
            {"name": "Income Statement", "short": "IS", "kind": "statement", "contents": True, "tab_color": "FF0000", "blocks": [
                {"title": "Income statement", "basis": "As reported, consolidated", "rows": [
                    {"type": "label", "label": "Revenues and costs"},
                    inp("rev", "Total revenues", 1000, 1100, 1210, 1150, 1300),
                    inp("cost", "Cost of revenues", -700, -750, -800, -790, -850, indent=1),
                    {"id": "gp", "label": "Gross profit", "type": "subtotal", "children": ["rev", "cost"]},
                    {"id": "chk", "label": "check: gross profit", "type": "check", "expr": "{gp}-{rev}-{cost}"},
                    {"type": "label", "label": "Per share"},
                    inp("eps", "Diluted EPS", 1.5, 1.6, 2.0, 1.8, 2.4, fmt="ps", style="total")]},
                {"title": "GROWTH (% Y/Y)", "role": "analysis", "rows": [
                    {"id": "rev_g", "label": "Total revenues % growth y/y", "type": "growth_yoy", "of": "rev", "fmt": "pct", "memo": True},
                    {"id": "gm", "label": "Gross margin", "type": "calc", "expr": "{gp}/{rev}", "fmt": "pct", "memo": True}]},
                {"title": "END-USE SHARES — 10-K ITEM 1", "rows": [
                    inp("s1", f"Residential ({share})", .2, .2, .21, .22, .2, fmt="pct"),
                    inp("s2", f"Highways ({share})", .5, .5, .49, .48, .5, fmt="pct"),
                    inp("s3", f"Other ({share})", .3, .3, .3, .3, .3, fmt="pct")]}]},
            {"name": "Cash Flow", "short": "CF", "kind": "statement", "blocks": [
                {"title": "CASH FLOW STATEMENT", "rows": [
                    inp("cfo", "Net cash provided by operating activities", 200, 210, 230, 220, 260),
                    inp("capex", "Purchases of property, plant and equipment", -90, -95, -99, -120, -110)]}]},
            {"name": "Aggregates", "short": "AGG", "kind": "statement", "blocks": [
                {"title": "Volume", "basis": "", "rows": [inp("tons", "Aggregates shipments (million tons)", 180.4, 190.1, 195, 188, 201.6, fmt="num1")]}]},
            {"name": "Sources", "kind": "table", "table": [[{"text": "Document register", "bold": True}], ["ID", "Type", "Status"],
                                                          ["10k-fy2025", "10-K", "reviewed"], ["call-1q24", "call", "inaccessible: no transcript"]]}]}


ANALYSIS = {"revenue": "IS:rev", "operating_income": "IS:gp", "eps_diluted": "IS:eps", "cfo": "CF:cfo", "capex": ["CF:capex"],
            "unit": {"row": "AGG:tons", "name": "Aggregates shipments (million tons)", "singular": "ton"}}


class Built(unittest.TestCase):
    """One workbook with the default front page, shared by the tests that only read it."""

    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.TemporaryDirectory()
        cls.model = model()
        front_page.resolve(cls.model, ANALYSIS, {})
        cls.json, cls.xlsx = Path(cls.dir.name, "model.json"), Path(cls.dir.name, "model.xlsx")
        cls.json.write_text(json.dumps(cls.model))
        cls.builder = bw.Builder(copy.deepcopy(cls.model))
        cls.builder.run(cls.xlsx)
        cls.wb = load_workbook(cls.xlsx)

    @classmethod
    def tearDownClass(cls):
        cls.dir.cleanup()

    def row(self, sheet, rid):
        return self.builder.registry[sheet][rid]

    def color(self, cell):
        return cell.fill.fgColor.rgb[-6:] if cell.fill.fill_type else None


class Titles(unittest.TestCase):
    def test_capitals_and_brackets(self):
        own = look.own_words(["sold in Texas and of EUV systems"])
        for old, new in (("1. AGGREGATES — REVENUES, GROSS PROFIT AND CASH GROSS PROFIT (NOTE 15)", ("Revenues, gross profit and cash gross profit", "Note 15")),
                         ("INCOME STATEMENT — AS REPORTED (US GAAP, EUR MILLIONS)", ("Income statement", "As reported; US GAAP, EUR millions")),
                         ("EUV SALES IN TEXAS (FY2020–1Q24, 10-K AND 20-F)", ("EUV sales in Texas", "FY2020–1Q24, 10-K and 20-F")),
                         ("Where $1 of revenue goes — income statement", ("Where $1 of revenue goes", "Income statement"))):
            self.assertEqual(look.split_title(old, "Aggregates", own), new)

    def test_new_models_give_both_parts(self):
        sheet = {"name": "X", "blocks": [{"title": "Debt (by instrument)", "basis": "10-K Note 6"}, {"title": "OTHER ASSETS (CURRENT; NOTE 8)"},
                                         {"title": "OTHER ASSETS (NON-CURRENT; NOTE 8)"}]}
        self.assertEqual(look.section_titles(sheet), [("Debt (by instrument)", "10-K Note 6"), ("Other assets, current", "Note 8"),
                                                      ("Other assets, non-current", "Note 8")])

    def test_widths_and_steps(self):
        self.assertAlmostEqual(look.px("0123456789", 10), 74.1, delta=.5)
        self.assertGreater(look.px("Total", 10, True), look.px("Total", 10))
        self.assertEqual([look.nice_step(x) for x in (7941, .293, 0)], [5000, .1, None])


class PeriodSheets(Built):
    def test_everything_that_reads_the_layout_agrees(self):
        with contextlib.redirect_stdout(io.StringIO()) as said:
            self.assertEqual(wc.check_workbook(str(self.json), str(self.xlsx), None), 0, said.getvalue())
            vm.failures.clear()
            vm.structural_checks(self.model, str(self.xlsx))
        self.assertEqual(vm.failures, [])
        self.assertRegex(said.getvalue(), r"\b(\d+)/\1 first-column inputs")

    def test_shared_bracket_moves_to_the_band_and_full_labels_stay(self):
        ws, r = self.wb["Income Statement"], self.row("IS", "s1")
        self.assertEqual([ws.cell(r + i, 1).value for i in range(3)], ["Residential", "Highways", "Other"])
        self.assertEqual(ws.cell(r - 1, 1).value, "3. End-use shares")
        self.assertIn("% of total revenues", ws.cell(r - 1, 3).value)
        self.assertIn("Full name: Residential (% of total revenues, 10-K Item 1)", ws.cell(r, 1).comment.text)
        full = grid_audit.full_labels(self.wb)
        self.assertEqual(full["Income Statement", r], "Residential (% of total revenues, 10-K Item 1)")
        self.assertEqual(self.wb[bw.LABELS_SHEET].sheet_state, "veryHidden")
        out = Path(self.dir.name, "rows.json")
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(wc.dump_rows(str(self.json), str(self.xlsx), "Income Statement", "FY2025", 3, str(out), mapped=False), 0)
        self.assertIn("Residential (% of total revenues, 10-K Item 1)", json.loads(out.read_text())["rows"])     # the filing comparison

    def test_long_label_loses_its_bracket_only_when_nothing_is_lost(self):
        row = lambda label: {"id": re.sub(r"\W", "", label)[:30], "label": label, "type": "input", "values": {}}  # noqa: E731
        sheet = {"name": "S", "short": "S", "blocks": [{"title": "T", "rows": [
            row("Adjusted earnings before interest and taxes of the group (company definition, excludes the gain on the sale of the plant)"),
            row("Freight-adjusted cash cost of sales of all aggregates sold ($ per ton, excluding the acquired plants)"),
            row("Return on average invested capital of the whole company (as printed; twelve months)"),
            row("Return on average invested capital of the whole company (calculated on year-end balances only)")]}]}
        labels = list(bw.shown_labels(sheet)[0].values())
        self.assertEqual(labels[0], "Adjusted earnings before interest and taxes of the group")
        self.assertIn("$ per ton", labels[1])
        self.assertEqual(len(set(labels)), 4)
        self.assertEqual(labels[2], "Return on average invested capital of the whole company (as printed)")

    def test_key_totals_latest_period_and_growth(self):
        ws, rev, cost, g = self.wb["Income Statement"], self.row("IS", "rev"), self.row("IS", "cost"), self.row("IS", "rev_g")
        late = self.builder.layout.col_of["FY2025"]
        self.assertEqual([self.color(ws.cell(rev, c)) for c in (1, 3, late)], [look.KEY, look.KEY, look.KEY_LATE])
        self.assertEqual([self.color(ws.cell(cost, c)) for c in (1, 3, late)], [None, None, look.LATE])
        self.assertEqual(self.color(ws.cell(3, late)), look.KEY_LATE)
        down = [r for r in ws.conditional_formatting for rule in r.rules if rule.type == "cellIs" and rule.operator == "lessThan"]
        self.assertTrue(any(f"C{g}" in str(r.sqref) for r in down))
        self.assertFalse(any(f"C{self.row('IS', 'gm')}" in str(r.sqref) for r in down))       # a margin is no growth rate
        self.assertIn(">999%", ws.cell(g, 5).number_format)

    def test_an_empty_cell_carries_no_rule(self):
        m = model()
        m["sheets"][1]["blocks"][0]["rows"][3]["applicable_periods"] = ["FY2025", "4Q25"]
        with tempfile.TemporaryDirectory() as t:
            bw.Builder(m).run(Path(t, "m.xlsx"))
            ws = load_workbook(Path(t, "m.xlsx"))["Income Statement"]
        r = next(r for r in range(1, 40) if ws.cell(r, 1).value == "Gross profit")
        ruled = {ws.cell(3, c).value for c in range(3, ws.max_column + 1) if ws.cell(r, c).border.top is not None and ws.cell(r, c).border.top.style}
        self.assertEqual(ruled, {"FY2025", "4Q25"})
        self.assertEqual(ws.cell(r, bw.Builder(m).layout.col_of["1Q25"]).border.left.style, "thin")        # the line that opens a fiscal year

    def test_key_rows_marked_by_the_layout_replace_the_defaults(self):
        m = model()
        m["key_rows"] = ["IS:rev"]
        self.assertEqual(bw.Builder(m).keys["IS"], {"rev", "eps"})
        m["sheets"][1]["blocks"][0]["rows"][3]["key"] = True
        self.assertEqual(bw.Builder(m).keys["IS"], {"gp"})

    def test_gap_above_captions_and_three_contents_columns(self):
        ws = self.wb["Income Statement"]
        ops = bw.sheet_plan(self.model["sheets"][1])[0]
        links = [ws.cell(7, c).value for c in bw.CONTENTS_COLS]
        self.assertTrue(all(str(x).startswith("=HYPERLINK(") for x in links))
        gaps = [op[1] for op in ops if op[0] == "gap" and op[2] is not None]
        self.assertEqual(len(gaps), 1)                       # above "Per share"; none between the band and "Revenues and costs"
        self.assertEqual((ws.row_dimensions[gaps[0]].height, ws.cell(gaps[0] + 1, 1).value), (10, "Per share"))

    def test_print_areas_and_type_colours(self):
        ws = self.wb["Income Statement"]
        with zipfile.ZipFile(self.xlsx) as z:              # columns before rows, as Excel writes it
            self.assertIn("'Income Statement'!$A:$A,'Income Statement'!$1:$4<", z.read("xl/workbook.xml").decode())
        self.assertEqual(len(ws.print_area.split(",") if isinstance(ws.print_area, str) else ws.print_area), 2)
        self.assertEqual({n: self.wb[n].sheet_properties.tabColor.rgb[-6:] for n in ("Income Statement", "Aggregates", "Cover", "Sources")},
                         {"Income Statement": look.TABS["statements"], "Aggregates": look.TABS["segments"], "Cover": look.TABS["overview"],
                          "Sources": look.TABS["records"]})

    def test_one_typeface(self):
        for ws in self.wb:
            for row in ws.iter_rows():
                for c in row:
                    if c.value is not None:
                        self.assertEqual(c.font.name, "Arial", f"{ws.title}!{c.coordinate}")

    def test_audit_grid_reads_section_and_full_label(self):
        rows, _summary = audit_grid.build_grid(self.xlsx)
        line = next(r for r in rows if r[8] == "s1" and r[5] == "FY2025")
        self.assertEqual((line[2], line[3]), ("Residential (% of total revenues, 10-K Item 1)", "3. End-use shares (10-K Item 1; % of total revenues, 10-K Item 1)"))
        self.assertFalse(any(re.match(r"^\d+\. ", r[2]) for r in rows), "a section band is no row")


class Cover(Built):
    def cells(self, sheet="Cover"):
        return [c for row in self.wb[sheet].iter_rows() for c in row if c.value is not None]

    def test_host_rows_shown_elsewhere_are_left_out(self):
        text = "\n".join(str(c.value) for c in self.cells())
        self.assertIn("Two call transcripts could not be obtained.", text)
        self.assertIn("Fiscal year. Calendar year", text)
        for gone in ("Window", "typed in", "historical financial model\n"):
            self.assertNotIn(gone, text)
        self.assertIn("10-K filed 30 Jan 2026", text)

    def test_key_figures_are_formulas_on_the_model(self):
        ws = self.wb["Cover"]
        at = {}
        for c in self.cells():
            if c.column == 2 and not c.hyperlink:
                at.setdefault(c.value, c.row)
        col = self.builder.layout.col_of["FY2025"]
        letter = bw.get_column_letter(col)
        k = next(c.column for c in ws[at["Total revenues"] - 1] if c.value == "FY2025")
        self.assertEqual(ws.cell(at["Total revenues"], k).value, f"='Income Statement'!{letter}{self.row('IS', 'rev')}")
        self.assertIn(f"{letter}{self.row('IS', 'rev_g')}", ws.cell(at["Total revenues"] + 1, k).value)          # the model's own growth row
        fcf = ws.cell(at["Free cash flow (CFO + capex)"], k).value
        self.assertIn(f"'Cash Flow'!{letter}{self.row('CF', 'cfo')}+'Cash Flow'!{letter}{self.row('CF', 'capex')}", fcf)
        self.assertIn(f"'Income Statement'!{bw.get_column_letter(col - 1)}{self.row('IS', 'eps')}", ws.cell(at["Diluted EPS"] + 1, k).value)
        numbers = [c for c in self.cells() if isinstance(c.value, (int, float))]
        self.assertEqual(numbers, [], "nothing on the Cover is typed")

    def test_directory_lists_every_visible_sheet_with_its_checks(self):
        listed = [c.value for c in self.cells() if c.column == 2 and c.hyperlink]
        self.assertEqual(listed, [ws.title for ws in self.wb if ws.sheet_state == "visible" and ws.title != "Cover"])
        ws = self.wb["Cover"]
        r = next(c.row for c in self.cells() if c.value == "Income Statement")
        self.assertIn("_Model Checks", ws.cell(r, front_page.CHECK_COL).value)
        self.assertEqual(ws.cell(r, 3).value, "Income statement, growth, end-use shares")

    def test_charts_read_the_model_rows(self):
        self.assertEqual(len(self.wb["Cover"]._charts), 3)          # no Cost Structure sheet here, so no margin chart
        self.assertGreaterEqual(len(self.wb["Charts"]._charts), 3)
        ref = self.wb["Cover"]._charts[0].series[0].val.numRef.f
        self.assertEqual(ref.replace("$", ""), f"'Income Statement'!C{self.row('IS', 'rev')}:G{self.row('IS', 'rev')}")
        with zipfile.ZipFile(self.xlsx) as z:
            xml = [z.read(n).decode() for n in z.namelist() if n.startswith("xl/charts/chart")]
        self.assertTrue(xml and all('sourceLinked="0"' in x for x in xml))
        self.assertEqual([c.value for c in self.wb[front_page.LABELS][1]], ["FY21", "FY22", "FY23", "FY24", "FY25"])

    @unittest.skipUnless(shutil.which("soffice"), "no LibreOffice")
    def test_previews_show_the_charts(self):
        book = Path(self.dir.name, "stored.xlsx")
        shutil.copy(self.xlsx, book)
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(store_results.store(book, shutil.which("soffice")), 0)
        with zipfile.ZipFile(book) as z:
            xml = "".join(z.read(n).decode() for n in z.namelist() if n.startswith("xl/charts/chart"))
        self.assertRegex(xml, r'numCache.*?<(?:c:)?pt idx="4"><(?:c:)?v>1300(\.0)?</')
        self.assertIn(">FY25<", xml)
        self.assertEqual(load_workbook(book, data_only=True)["Cover"]["F7"].value, "13 pass")

    def test_a_sheet_name_with_an_apostrophe_reaches_the_charts(self):
        m = model()
        m["sheets"][1]["name"] = "Income & Loss (O'Neil)"
        front_page.resolve(m, ANALYSIS, {})
        with tempfile.TemporaryDirectory() as t:
            bw.Builder(m).run(Path(t, "m.xlsx"))
            with zipfile.ZipFile(Path(t, "m.xlsx")) as z:
                xml = z.read("xl/charts/chart1.xml").decode()
        self.assertIn("'Income &amp; Loss (O''Neil)'!$C$", xml)

    @unittest.skipUnless(shutil.which("soffice"), "no LibreOffice")
    def test_a_broken_check_is_red_on_the_cover(self):
        m = copy.deepcopy(self.model)
        rows = m["sheets"][1]["blocks"][0]["rows"]
        rows[4]["expr"] = "{gp}-{rev}-{cost}+IF({rev}=1300,7,0)"
        with tempfile.TemporaryDirectory() as t, contextlib.redirect_stdout(io.StringIO()):
            book = Path(t, "m.xlsx")
            bw.Builder(m).run(book)
            store_results.store(book, shutil.which("soffice"))
            ws, rules = load_workbook(book, data_only=True)["Cover"], load_workbook(book)["Cover"].conditional_formatting
        at = {ws.cell(r, 2).value: ws.cell(r, front_page.CHECK_COL).value for r in range(1, ws.max_row + 1)}
        self.assertEqual((ws["F7"].value, at["Income Statement"], at["All sheets"]), ("1 FAIL", "1 FAIL", "FAIL: 1 cell"))
        self.assertEqual({rule.dxf.fill.bgColor.rgb[-6:] for x in rules for rule in x.rules}, {"FFC7CE"})     # Excel reads this colour

    def test_a_long_note_gets_its_own_section_and_a_draft_stands_first(self):
        m = copy.deepcopy(self.model)
        m["sheets"][0]["table"] += [["Perimeter", "The plants bought in 2023 are included from the day of purchase. " * 12]]
        m["sheets"][0]["draft"] = [["WORKING DRAFT — NOT FINAL", ""], ["Phase", "core"]]
        b = bw.Builder(m)
        table = b.table_rows(b.sheets[0])
        text = [" ".join(front_page.cell_text(c) for c in r).strip() for r in table]
        at = lambda words: next(i for i, t in enumerate(text) if words in t)  # noqa: E731
        self.assertLess(at("WORKING DRAFT"), at("Key figures"))
        self.assertLess(at("Sheets Click"), at("About this model"))
        self.assertLess(at("About this model"), at("Colour code"))

    def test_wrong_reference_stops_the_build_a_missing_default_does_not(self):
        with self.assertRaisesRegex(ValueError, "IS:nope"):
            front_page.resolve(model(), ANALYSIS, {"figures": [{"label": "x", "ref": "IS:nope"}]})
        page = front_page.resolve(model(), {}, {})
        self.assertEqual((page["figures"], page["charts"], page["chart_page"]), ([], [], []))
        m = model()
        front_page.resolve(m, {}, {})
        self.assertNotIn("Charts", [s["name"] for s in bw.Builder(m).sheets])

    def test_a_checkpoint_leaves_out_what_is_not_in_its_scope(self):
        spec = {"figures": [{"label": "x", "ref": "IS:nope"}, {"label": "Revenues", "ref": "IS:rev"}],
                "chart_page": [{"title": "Later", "charts": [{"title": "x", "ref": "ASP:rev"}]}]}
        page = front_page.resolve(model(), ANALYSIS, spec, skip_missing=True)
        self.assertEqual(([f["label"] for f in page["figures"]], page["chart_page"]), (["Revenues"], []))

    def test_figures_chosen_by_the_host(self):
        m = model()
        front_page.resolve(m, ANALYSIS, {"listing": "NYSE: TST", "figures": [
            {"label": "Revenues", "ref": "IS:rev", "growth": True, "margin": "IS:gm", "margin_label": "Gross margin"},
            {"label": "Shipments", "ref": "AGG:tons", "memo": True}]})
        b = bw.Builder(m)
        lines = front_page.figure_lines(b, m["front_page"]["figures"])
        self.assertEqual([(x["label"], x["main"], x["fmt"]) for x in lines],
                         [("Revenues", True, "num"), ("Growth y/y", False, "pct"), ("Gross margin", False, "pct"), ("Shipments", False, "num1")])
        self.assertEqual(m["key_rows"][:1], ["IS:rev"])


class Tables(Built):
    def test_a_table_without_marks_gets_its_headers(self):
        ws = self.wb["Sources"]
        self.assertEqual([self.color(ws.cell(4, c)) for c in (1, 3)], [look.KEY, look.KEY])
        self.assertTrue(ws.cell(5, 1).font.b and ws.cell(5, 1).border.bottom.style == "medium")
        self.assertEqual(ws.cell(7, 3).font.color.rgb[-6:], look.WARN)

    def test_typed_numbers_are_blue_and_older_fills_get_the_new_look(self):
        m = model()
        m["sheets"].insert(2, {"name": "Maturities", "kind": "table", "col_widths": [30, 12, 12], "table": [
            [{"text": "1. Debt by year", "bold": True, "fill": "D9E1F2"}],
            [{"text": "Year", "bold": True, "fill": "F2F2F2"}, {"text": "Dec 2025", "bold": True, "fill": "F2F2F2"}],
            ["2026", {"value": 400.5, "fmt": "num1"}], ["Sum", {"value": "=SUM(B6:B6)", "fmt": "num1", "style": "total"}],
            ["Linked", {"value": "='Income Statement'!C10", "fmt": "num1"}]]})
        with tempfile.TemporaryDirectory() as t:
            bw.Builder(m).run(t + "/m.xlsx")
            ws = load_workbook(t + "/m.xlsx")["Maturities"]
        self.assertEqual([self.color(ws.cell(4, c)) for c in (1, 3)], [look.INK, look.INK])
        self.assertEqual((self.color(ws["B5"]), ws["B5"].alignment.horizontal), (None, "right"))
        self.assertEqual([ws[x].font.color.rgb[-6:] for x in ("B6", "B7", "B8")], [look.BLUE, look.TEXT, look.GREEN])
        self.assertEqual(ws["B7"].border.bottom.style, "double")
        self.assertEqual(ws.sheet_properties.tabColor.rgb[-6:], look.TABS["statements"])


if __name__ == "__main__":
    unittest.main()
