#!/usr/bin/env python3
"""Regression tests for the P1 renderer patches (ASML visual review V4).

Run: python3 -m unittest tests/test_p1_renderer.py
Synthetic fixtures only; they test how the builder writes cells, not data.
"""
import copy
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import json
import analysis_sheets as an
import guide_history as gh
import build_workbook as bw
import look
from openpyxl import load_workbook

FIX = Path(__file__).resolve().parent / "fixtures"
AN_MODEL = json.loads((FIX / "analysis_model.json").read_text())
AN_SPEC = json.loads((FIX / "analysis_spec.json").read_text())


def analysis_labels(model, short=None):
    out = []
    for sh in model["sheets"]:
        if sh.get("short") in (("RM", "CS", "UE", "ALG") if short is None else (short,)):
            for b in sh["blocks"]:
                out.append(b.get("title", ""))
                out += [r.get("label", "") for r in b["rows"]]
    return out


def fixture():
    return {
        "company": {"name": "GridCo", "ticker": "GRD", "currency": "EUR",
                    "units": "€ in millions", "model_date": "2026-12-21"},
        "periods": {"annual": [{"label": "FY2024", "end": "Dec-24"},
                               {"label": "FY2025", "end": "Dec-25"}],
                    "quarterly": [{"label": "1Q26", "end": "Mar-26"},
                                  {"label": "2Q26", "end": "Jun-26"}],
                    "scrap_cols": 2},
        "sheets": [{"name": "Income Statement", "short": "IS", "kind": "statement",
                    "blocks": [{"title": "Income statement", "rows": [
                        {"id": "a", "label": "Product sales", "indent": 1,
                         "values": {"FY2024": 60, "FY2025": 70, "1Q26": 15, "2Q26": 16}},
                        {"id": "b", "label": "Service sales", "indent": 1,
                         "values": {"FY2024": 40, "FY2025": 50, "1Q26": 10, "2Q26": 11}},
                        {"id": "rev", "label": "Total net sales", "type": "subtotal",
                         "children": ["a", "b"]},
                        {"id": "rev_g", "label": "% growth y/y", "type": "growth_yoy", "of": "rev",
                         "fmt": "pct", "memo": True, "indent": 2},
                        {"id": "cost", "label": "Cost of sales", "values": {"FY2024": -50, "FY2025": -55,
                                                                            "1Q26": -12, "2Q26": -13}},
                        {"id": "gp", "label": "Gross profit", "type": "calc", "expr": "{rev}+{cost}",
                         "style": "total"},
                    ]},
                   {"title": "Detail", "rows": [
                        {"id": "d1", "label": "Detail one", "group": True, "indent": 1,
                         "values": {"FY2024": 1, "FY2025": 2}},
                        {"id": "d2", "label": "Detail two", "group": True, "indent": 1,
                         "values": {"FY2024": 3, "FY2025": 4}},
                        {"id": "dt_chk", "label": "check: detail total", "type": "check",
                         "expr": "{dt}-{d1}-{d2}"},
                        {"id": "dt", "label": "Detail total", "type": "subtotal", "children": ["d1", "d2"]},
                        {"id": "x", "label": "Next visible row", "values": {"FY2024": 5, "FY2025": 6}},
                        {"id": "c1", "label": "Collapsed memo one", "collapsed": True,
                         "values": {"FY2024": 7, "FY2025": 8}},
                        {"id": "y", "label": "Row after the collapsed memo", "values": {"FY2024": 9, "FY2025": 9}},
                        {"id": "long", "label": "Weighted average number of diluted shares outstanding used "
                                                "in computing diluted earnings per share (millions)",
                         "fmt": "num1", "values": {"FY2024": 400.1, "FY2025": 395.2}},
                   ]}]}]}


def build(model):
    d = tempfile.mkdtemp()
    out = str(Path(d) / "m.xlsx")
    bw.Builder(copy.deepcopy(model)).run(out)
    return load_workbook(out)


def find_row(ws, label):
    for r in range(1, ws.max_row + 1):
        if ws.cell(r, 1).value == label:
            return r
    raise AssertionError(f"no row labelled {label!r}")


def find_cell(ws, label, col):
    return ws.cell(find_row(ws, label), col)


class Indentation(unittest.TestCase):
    """V4 F1: an indent only renders with a horizontal alignment."""

    def test_indented_labels_are_left_aligned(self):
        ws = build(fixture())["Income Statement"]
        for label, n in (("Product sales", 1), ("% growth y/y", 2), ("Detail one", 1)):
            al = ws.cell(find_row(ws, label), 1).alignment
            self.assertEqual(al.indent, n, label)
            self.assertEqual(al.horizontal, "left", label)

    def test_contents_lines_are_left_aligned(self):
        m = fixture()
        m["sheets"][0]["contents"] = True
        ws = build(m)["Income Statement"]
        cell = ws.cell(bw.DATA_START_ROW + 1, 1)
        self.assertTrue(str(cell.value).startswith("=HYPERLINK("), cell.value)
        self.assertEqual(cell.alignment.horizontal, "left")
        self.assertEqual(ws.row_dimensions[bw.DATA_START_ROW].height, 10)


class ScratchColumns(unittest.TestCase):
    """V4 F5: scratch columns hold no value and no border; they stay white below their one word of heading."""

    def test_scratch_columns_empty_and_unruled(self):
        m = fixture()
        ws = build(m)["Income Statement"]
        scrap = [bw.DATA_START_COL + 2, bw.DATA_START_COL + 3]   # two annual columns first
        for c in scrap:
            for r in range(1, ws.max_row + 1):
                cell = ws.cell(r, c)
                if ws.cell(r, scrap[0]).fill.fill_type and ws.cell(r, 1).fill.fgColor.rgb[-6:] == look.INK:
                    continue   # the title band and the section bands span the grid
                self.assertEqual(cell.value, "SCRATCH" if (r, c) == (2, scrap[0]) else None, f"row {r} col {c}")
                b = cell.border
                self.assertFalse(any(getattr(b, side).style for side in ("top", "bottom", "left", "right")),
                                 f"border at row {r} col {c}")
                self.assertIsNone(cell.fill.fill_type, f"fill at row {r} col {c}")
        # the totals still carry their rule on the period columns
        r = find_row(ws, "Gross profit")
        self.assertTrue(ws.cell(r, bw.DATA_START_COL).border.bottom.style)


class OutlineCollapsedFlags(unittest.TestCase):
    """V4 F6: a "collapsed" flag only where the whole group above it is hidden."""

    def test_collapsed_only_over_hidden_groups(self):
        ws = build(fixture())["Income Statement"]
        dims = ws.row_dimensions
        d1, chk, dt = find_row(ws, "Detail one"), find_row(ws, "check: detail total"), find_row(ws, "Detail total")
        self.assertEqual(chk, dt - 1)
        self.assertFalse(dims[d1].hidden)
        self.assertTrue(dims[chk].hidden)
        # the group over d1..chk holds visible rows: no collapsed flag on dt
        self.assertFalse(dims[dt].collapsed)
        # a group of hidden rows only (the collapsed memo) keeps its flag
        c1, y = find_row(ws, "Collapsed memo one"), find_row(ws, "Row after the collapsed memo")
        self.assertTrue(dims[c1].hidden)
        self.assertTrue(dims[y].collapsed)
        # and no flag anywhere sits below a visible outlined row
        for r in range(2, ws.max_row + 1):
            if dims[r].collapsed:
                k = r - 1
                while k >= 1 and (dims[k].outlineLevel or 0) > (dims[r].outlineLevel or 0):
                    self.assertTrue(dims[k].hidden, f"row {r} collapsed over visible row {k}")
                    k -= 1


class LabelsDoNotWrap(unittest.TestCase):
    """V4 F7: no wrapped labels in 30/45 pt rows; 15 pt rows, column A wide enough."""

    def test_long_labels_stay_on_one_15pt_row(self):
        m = fixture()
        m["sheets"][0]["blocks"][0]["rows"].insert(0, {
            "id": "mid", "label": "Operating margin excluding restructuring and one-off items",
            "fmt": "pct", "values": {"FY2024": 0.1, "FY2025": 0.12}})
        ws = build(m)["Income Statement"]
        self.assertEqual(ws.column_dimensions["A"].width, look.LABEL_WIDTH)      # the same on every sheet
        for r in range(bw.DATA_START_ROW, ws.max_row + 1):
            al = ws.cell(r, 1).alignment
            self.assertFalse(al.wrap_text, f"row {r} wraps")
            if not ws.row_dimensions[r].hidden and ws.cell(r, 1).value:
                self.assertIn(ws.row_dimensions[r].height, (10, 15), f"row {r}")
        mid = ws.cell(find_row(ws, "Operating margin excluding restructuring and one-off items"), 1)
        self.assertFalse(mid.alignment.shrink_to_fit)              # it fits
        long_ = [c for c in ws["A"] if isinstance(c.value, str) and c.value.startswith("Weighted average")][0]
        self.assertTrue(long_.alignment.shrink_to_fit)           # too long: shrinks, never wraps
        self.assertEqual(ws.row_dimensions[long_.row].height, 15)


class CurrencyInAnalysisLabels(unittest.TestCase):
    """V4 F9: the analysis sheets name the model's currency, never a hard-coded "$1"."""

    def labels_for(self, company_ccy, spec_ccy=None):
        m, sp = copy.deepcopy(AN_MODEL), copy.deepcopy(AN_SPEC)
        m["company"]["currency"] = company_ccy
        if spec_ccy:
            sp["currency"] = spec_ccy
        out, _ = an.apply(m, sp)
        return analysis_labels(out, "RM")

    def test_usd_keeps_dollar(self):
        labels = self.labels_for("USD")
        self.assertIn("Where $1 of revenue goes — income statement", labels)

    def test_eur_reads_euro(self):
        labels = self.labels_for("EUR")
        self.assertIn("Where €1 of revenue goes — income statement", labels)
        self.assertIn("Cash from operations (CFO) per €1 of revenue", labels)
        self.assertFalse([x for x in labels if "$" in x], "no dollar sign on a EUR model")

    def test_other_currency_and_spec_precedence(self):
        labels = self.labels_for("USD", spec_ccy="JPY")
        self.assertIn("Net working capital per 1 JPY of revenue", labels)


class PerUnitScale(unittest.TestCase):
    """V4 F3: per-unit rows are whole currency units; the sheet says so and the columns fit them."""

    def big_units_model(self, ccy="EUR"):
        m, sp = copy.deepcopy(AN_MODEL), copy.deepcopy(AN_SPEC)
        m["company"]["currency"] = ccy
        m["company"]["units"] = "€ in millions" if ccy == "EUR" else m["company"]["units"]
        for sh in m["sheets"]:
            for b in sh.get("blocks", []):
                for r in b["rows"]:
                    if r.get("id") == "procedures":      # few, expensive units (lithography systems)
                        r["label"] = "Systems sold"
                        r["values"] = {k: v / 50 for k, v in r["values"].items()}
        sp["unit"] = {"row": "SEG:procedures", "name": "systems sold", "singular": "system", "scale": 1}
        return an.apply(m, sp)[0]

    def test_units_stated_and_columns_wide_enough(self):
        out = self.big_units_model()
        sheets = {sh.get("short"): sh for sh in out["sheets"]}
        ue, alg, cs = sheets["UE"], sheets["ALG"], sheets["CS"]
        self.assertTrue(ue["units"].startswith("€ per system (whole currency units)"))
        ue_labels = analysis_labels(out, "UE")
        self.assertIn("Values in € per system (whole currency units, not € millions like the statements)", ue_labels)
        self.assertIn("Values in € per system (whole currency units, not € millions like the statements)",
                      analysis_labels(out, "CS"))
        self.assertIn("Revenue per system (all revenue; € per system)", analysis_labels(out, "ALG"))
        # FY2025 revenue per system = 7,700m x 1e6 / 53 = 145,283,019 -> "145,283,019" needs > 10.5
        from verify_model import Evaluator
        v = Evaluator(out).value("UE", "ue_rev", "FY2025")
        self.assertAlmostEqual(v, 7700e6 / 53, delta=1)
        cost = Evaluator(out).value("CS", "cs_is_cogs_product_pu", "FY2025")   # largest cost per system
        wb = build(out)
        for sheet, number in ((ue, v), (alg, v), (cs, cost)):       # the builder measures the longest figure of each sheet
            width = wb[sheet["name"]].column_dimensions["C"].width
            self.assertGreaterEqual(look.room(width), look.px(f"{number:,.0f})", look.SIZE, True), sheet["short"])
        self.assertEqual(find_cell(wb["Unit Economics"], "Revenue per system (all revenue)", 3).number_format, bw.FMT["num"])
        ws = wb["Unit Economics"]
        self.assertTrue(str(ws["A2"].value).startswith("€ per system"))
        # statement sheets keep their own width and units line
        ws_is = wb[[n for n in wb.sheetnames if n.startswith("Income")][0]]
        self.assertEqual(ws_is.column_dimensions["C"].width, look.NUMBER_WIDTH)
        self.assertTrue(str(ws_is["A2"].value).startswith("€ in millions"))

    def test_analysis_checks_still_pass(self):
        import verify_model
        out = self.big_units_model()
        import contextlib
        import io
        verify_model.failures.clear()
        with contextlib.redirect_stdout(io.StringIO()):
            verify_model.numeric_checks(out)
        self.assertEqual(verify_model.failures, [])

    def test_small_per_unit_values_get_two_decimals(self):
        """$12 per ton read without cents hides every change; 2,000 per procedure needs none."""
        out, _ = an.apply(copy.deepcopy(AN_MODEL), copy.deepcopy(AN_SPEC))
        ue = next(sh for sh in out["sheets"] if sh.get("short") == "UE")
        rows = lambda sheet: {r["id"]: r for b in sheet["blocks"] for r in b["rows"] if r.get("id")}  # noqa: E731
        self.assertEqual(rows(ue)["ue_rev"]["fmt"], "num")
        cheap = copy.deepcopy(AN_SPEC)
        cheap["unit"]["scale"] = AN_SPEC["unit"].get("scale", 1) * 1000
        model = json.loads(json.dumps(AN_MODEL).replace("(thousands)", "(millions)"))
        low = {sh.get("short"): sh for sh in an.apply(copy.deepcopy(model), cheap)[0]["sheets"]}
        self.assertEqual({rows(low["UE"])[k]["fmt"] for k in ("ue_rev", "ue_ebit", "ue_cash")}, {"ps"})
        self.assertEqual(rows(low["ALG"])["alg_rpu"]["fmt"], "ps")
        self.assertTrue(all(r["fmt"] == "ps" for k, r in rows(low["CS"]).items() if k.endswith("_pu")))
        cheap["unit"]["per_unit_fmt"] = "num1"                      # the spec still decides
        low = {sh.get("short"): sh for sh in an.apply(copy.deepcopy(model), cheap)[0]["sheets"]}
        self.assertEqual(rows(low["UE"])["ue_rev"]["fmt"], "num1")
        self.assertTrue(ue["units"].startswith("$ per procedure"))


class GuideHistoryWidths(unittest.TestCase):
    """V4 F10: Guide History: one header, frozen; every line one row high; words that would be cut have a hover note."""

    def setUp(self):
        fx = str(FIX / "guide_isrg")
        records, errs = gh.load_records(fx)
        self.assertEqual(errs, [])
        spec = json.loads((FIX / "guide_isrg" / "analysis_spec.json").read_text())
        self.sheet = gh.guide_history_sheet(records, {}, "Intuitive Surgical, Inc.",
                                            coverage=spec["guide_coverage"],
                                            metric_order=spec["guide_metric_order"])

    def test_words_beside_other_words_fit_their_column(self):
        widths = self.sheet["col_widths"]
        self.assertEqual(widths, gh.COL_WIDTHS)
        for row in self.sheet["table"][1:]:
            if not row or row[0].get("row") == "group":
                continue
            for c, cell in enumerate(row[:12]):              # source and wording may run to the right or be cut: their link and note remain
                if cell.get("text"):
                    need = look.px(cell["text"], look.SMALL) + 9 * cell.get("indent", 0)
                    beside = c + 1 >= len(row) or row[c + 1].get("text") or "value" in row[c + 1]
                    self.assertTrue(need <= look.room(widths[c]) or not beside, f"column {c}: {cell['text'][:60]!r}")

    def test_one_frozen_header_and_even_rows(self):
        model = {"company": {"name": "Co", "currency": "USD", "units": "$m"},
                 "periods": {"annual": [{"label": "FY2025", "end": "Dec-25"}], "quarterly": []},
                 "sheets": [self.sheet]}
        ws = build(model)["Guide History"]
        headers = [r for r in range(1, ws.max_row + 1) if ws.cell(r, 1).value == "Fiscal year"]
        self.assertEqual((headers, ws.freeze_panes), ([4], "B5"))
        for r in range(4, ws.max_row + 1):
            empty = all(c.value is None for c in ws[r])
            self.assertEqual(ws.row_dimensions[r].height, 10 if empty else 15, f"row {r}")


if __name__ == "__main__":
    unittest.main()
