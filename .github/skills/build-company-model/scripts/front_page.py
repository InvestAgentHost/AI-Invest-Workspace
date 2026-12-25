#!/usr/bin/env python3
"""front_page.py - the generated sheets of the workbook (v1.8): the Cover, the Charts and the Definition Changes.

build_workbook.py calls it; every figure on these sheets is a formula or a chart that reads the model rows, so
nothing here can differ from the model.

The Cover needs no work by the host: its key figures and charts come from raw/analysis_spec.json. To choose them,
write raw/cover_spec.json (every key optional):
  {"listing": "NYSE: VMC",
   "figures": [{"label": "Total revenues", "ref": "IS:total_rev", "growth": true},
               {"label": "Adjusted EBITDA", "ref": "IS:adj_ebitda", "margin": "IS:adj_ebitda_margin"},
               {"label": "Return on invested capital", "ref": "IS:roic", "memo": true}],
   "charts": [{"title": "Total revenues (US$ millions)", "ref": "IS:total_rev"}, ... four],
   "chart_page": [{"title": "Company", "basis": "US$ millions unless stated", "charts": [ ... four ]}, ...],
   "about": {"Aggregates": "Revenue, profit, shipments, price and profit per ton"}}
  growth: true adds a growth line (the model's own growth row where it has one); margin: a row, or true for the
  figure as % of revenue; memo: a small line of its own. chart_page: one band of up to four charts per item.

The host's Cover table keeps only what a script cannot know: limits, basis, comparability. Rows the page now shows
itself (title, ticker, model date, latest period, window, colour legend, list of sheets) are left out.

Usage: front_page.py check WORKSPACE     (tests raw/cover_spec.json against model.json)
"""
import json
import re
import sys
from pathlib import Path

from openpyxl.chart import BarChart, Reference
from openpyxl.chart.data_source import NumFmt
from openpyxl.chart.reference import DummyWorksheet
from openpyxl.chart.label import DataLabel, DataLabelList
from openpyxl.chart.series import DataPoint
from openpyxl.chart.shapes import GraphicalProperties
from openpyxl.chart.text import RichText
from openpyxl.drawing.line import LineProperties
from openpyxl.drawing.text import CharacterProperties, Font as DrawFont, Paragraph, ParagraphProperties
from openpyxl.formatting.rule import FormulaRule

sys.path.insert(0, str(Path(__file__).resolve().parent))
import look  # noqa: E402

COVER_WIDTHS = [2.5, 43] + [12] * 9
LAST = len(COVER_WIDTHS)
TYPE_COL, CHECK_COL = 9, 11                       # columns of the sheet directory
YEARS_SHOWN, QUARTERS_SHOWN = 4, 5
CHART_COLS = ("B", "C", "F", "I")                 # where the four Cover charts stand
LABELS = "_Chart Labels"
TYPES = {"overview": "Overview", "statements": "Statements", "segments": "Segments and KPIs", "analysis": "Analysis",
         "records": "Records"}
ANALYSIS = {"revenue model", "cost structure", "unit economics", "algorithm", "guide scorecard"}
STATEMENTS = re.compile(r"(?i)income statement|statements? of|profit (and|&) loss|balance sheet|bs detail|cash ?flow|"
                        r"\b(equity|debt|maturit\w+|leases?|tax|pensions?|notes?|detail)\b")
ABOUT = {
    "Charts": "Yearly charts of the main figures; every chart reads the model rows",
    "Revenue Model": "Where each unit of revenue goes: costs, cash, capital tied up",
    "Cost Structure": "Costs as % of revenue, cost growth against revenue growth, average cost per unit",
    "Unit Economics": "Volume, and revenue, cost and cash per unit",
    "Algorithm": "How EPS growth is built up, year by year",
    "Guide Scorecard": "Actual against the first guide, by metric and year",
    "Guide History": "Every full-year guide, each update, and the result",
    "Definition Changes": "Rows whose definition changed, with sources",
    "Blank Cell Audit": "Every empty cell, its reason, and which are least certain",
    "Sources": "Documents used",
    "Maturities": "Debt and lease payments by year",
}
# rows of the host's Cover that the page shows itself
SHOWN = {"ticker", "listing", "model date", "latest reported", "latest reported quarter", "latest period", "window", "periods",
         "grid completeness", "colour legend", "color legend", "colours", "colors", "blue", "black", "green", "grey", "gray", "yellow",
         "yellow shading", "shaded", "shading", "contents", "sources", "sheets", "company", "red"}
NUMBERS = "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen".split()


def cell_text(c):
    return str((c.get("value", c.get("text")) if isinstance(c, dict) else c) or "").strip()


# ------------------------------------------------------------------- which sheets --
def sheet_type(sheet):
    """overview, statements, segments, analysis or records: decides the tab colour and the group on the Cover."""
    if sheet.get("group") in TYPES:
        return sheet["group"]
    name = str(sheet.get("name", "")).strip()
    if sheet.get("front") or name.lower() == "cover":
        return "records" if sheet.get("front") == "changes" else "overview"
    if name.lower() in ANALYSIS:
        return "analysis"
    if STATEMENTS.search(name):
        return "statements"
    return "segments" if sheet.get("kind") == "statement" else "records"


def all_sheets(b):
    """The sheets of the workbook in order: the model's own, with the Cover filled in, the Charts after it and the
    Definition Changes before the records at the end."""
    model = b.model
    sheets = [dict(s) if b.is_cover(s) else s for s in model["sheets"]]
    if not any(s.get("kind") == "statement" for s in sheets):
        return sheets
    spec = model.get("front_page") or {}
    out = []
    for s in sheets:
        if b.is_cover(s) and not s.get("front"):
            s.update(front="cover", col_widths=COVER_WIDTHS)
        out.append(s)
    page = spec.get("chart_page") or []
    if page:
        at = next((i + 1 for i, s in enumerate(out) if s.get("front") == "cover"), 0)
        first = b.layout.annual_labels[0], b.layout.annual_labels[-1]
        out.insert(at, {"name": "Charts", "kind": "table", "front": "charts", "col_widths": [47] * 4,
                        "units": f"Fiscal years {first[0]} to {first[1]}. Every chart reads the model rows, so it changes with them. "
                                 "The dark bar is the latest year."})
    if any(row.get("definition_changes") for s in sheets if s.get("kind") == "statement" for bl in s.get("blocks") or []
           for row in bl.get("rows", [])):
        at = next((i for i, s in enumerate(out) if s["name"] in ("Blank Cell Audit", "Sources")), len(out))
        out.insert(at, {"name": "Definition Changes", "kind": "table", "front": "changes", "col_widths": [24, 56, 54, 54, 54],
                        "freeze": "A5", "head_row": 4,
                        "units": "Sand-coloured cells in the model are periods on an earlier definition. Each row below says what "
                                 "changed and where the company says so."})
    return out


def rows(b, sheet):
    """Table rows of a table sheet: generated for the sheets of this file, the model's own for every other sheet."""
    front = sheet.get("front")
    if front == "cover":
        return cover_rows(b, sheet)
    if front == "charts":
        return chart_rows(b, sheet)
    if front == "changes":
        return change_rows(b)
    return list(sheet.get("table", []))


# --------------------------------------------------------------------------- Cover --
def band(title, basis="", col=1, **k):
    row = [{"text": title if col == 1 else "", "row": "band", **k}]
    if col > 1:
        row += [{"text": title, "style": "title"}]
    return row + ([{"text": basis}] if basis else [])


def cover_header(b, ws, last):
    co = b.model["company"]
    spec = b.model.get("front_page") or {}
    for r, height in ((1, 12), (2, 30), (3, 18)):
        ws.row_dimensions[r].height = height
        for c in range(1, last + 1):
            ws.cell(r, c).fill = look.fill(look.INK)
    name = ws.cell(2, 2, co.get("name", ""))
    name.font, name.alignment = look.font(20, "FFFFFF", bold=True), look.Alignment(vertical="center")
    listing = spec.get("listing") or co.get("ticker", "")
    line = "   |   ".join(x for x in (listing, "Historical financial model", co.get("units", ""),
                                      f'Model date {co["model_date"]}' if co.get("model_date") else "") if x)
    sub = ws.cell(3, 2, line)
    sub.font, sub.alignment = look.font(look.SIZE, look.PALE), look.Alignment(vertical="center")


def host_rows(b, sheet):
    """(draft rows, [(label, text)] of the notes) from the host's Cover table, without the rows shown elsewhere."""
    names = {s["name"].lower() for s in b.model["sheets"]}
    draft, notes, heading, found = [[cell_text(c) for c in row] for row in sheet.get("draft") or []], [], "", {}
    for i, row in enumerate(sheet.get("table", [])):
        texts = [cell_text(c) for c in row]
        if not any(texts):
            continue
        if any(isinstance(c, dict) and c.get("fill") in ("FFF2CC", "FCE4D6") or isinstance(c, dict) and c.get("draft") for c in row):
            draft.append(texts)
            continue
        label, text = texts[0], " ".join(t for t in texts[1:] if t)
        low = label.lower().rstrip(":")
        found.setdefault(low, text)
        if any(isinstance(c, dict) and c.get("contents") for c in row):
            continue
        if not text:
            heading = low if low in ("sheets", "contents", "colour legend", "color legend") else ""
            continue                                   # a title or a heading of its own
        if low in SHOWN or low in names or heading:
            continue
        notes.append((label.rstrip(":"), text))
    return draft, notes, found


def totals(b):
    """(failing, errors, tested) expressions over every sheet with checks, and the number of those sheets."""
    f, e, t, n = [], [], [], 0
    for s in b.model["sheets"]:
        if s.get("kind") == "statement":
            refs = b.summary_refs(s["short"])
            if refs:
                f.append(refs[0])
                e.append(refs[1])
                t.append(refs[2])
                n += 1
    for s in b.checked_tables():
        f.append(table_fails(b, s))
        n += 1
    return "+".join(f) or "0", "+".join(e) or "0", "+".join(t) or "0", n


def table_ref(s):
    return "'%s'!%s" % (str(s["name"])[:31].replace("'", "''"), s["check_summary"]["cell"])


def table_fails(b, s):
    return f'(LEFT({table_ref(s)},11)<>"Checks: all")'


def check_cells(b):
    """{sheet name: formula of its check result}, "All sheets" included."""
    out, fails = {}, []
    for s in b.model["sheets"]:
        if s.get("kind") != "statement":
            continue
        refs = b.summary_refs(s["short"])
        if refs:
            f, e, t = refs
            fails += [f, e]
            out[s["name"]] = (f'=IF({f}+{e}=0,IF({t}=0,"no values yet",TEXT({t},"#,##0")&" pass"),'
                              f'{f}+{e}&" FAIL")')
    for s in b.checked_tables():
        fails.append(table_fails(b, s))
        out[s["name"]] = f'=SUBSTITUTE(SUBSTITUTE(SUBSTITUTE({table_ref(s)},"Checks: all ",""),"Checks: ","")," check cells","")'
    total = "+".join(fails) or "0"
    out["All sheets"] = f'=IF(({total})=0,"all pass","FAIL: "&({total})&IF(({total})=1," cell"," cells"))'
    return out


def period_words(n, word):
    return f"{n} {word}{'' if n == 1 else 's'}"


def cover_rows(b, sheet):
    L, co, model = b.layout, b.model["company"], b.model
    spec = model.get("front_page") or {}
    draft, notes, found = host_rows(b, sheet)
    changes = any(s.get("front") == "changes" for s in b.sheets)
    out = [[{"text": "", "row": "band", "height": 12}], []]
    # ---- four facts
    latest = (L.quarterly_labels or L.annual_labels)[-1]
    said = co.get("latest_reported") or found.get("latest reported") or ""
    said = max((said, found.get("latest reported", "")), key=len)
    inside = re.search(r"\((.*)\)", said)
    when = (inside[1] if inside else said).split(";")[-1].strip()
    F, E, T, n = totals(b)
    stats = next((s.get("stats") for s in model["sheets"] if s.get("stats")), None) or {}
    interim = "half-year" if L.interim_n == 2 else "quarter"
    span = " and ".join(period_words(len(x), w) for x, w in ((L.annual_labels, "fiscal year"), (L.quarterly_labels, interim)) if x)
    first = (L.annual_labels or L.quarterly_labels)[0]
    tiles = [("LATEST " + (interim.upper() if L.quarterly_labels else "YEAR"), latest, when, "tile"),
             ("PERIODS", f"{first} – {latest}", span, "tile"),
             ("CHECKS", f'=IF({F}+{E}=0,TEXT({T},"#,##0")&" pass",{F}+{E}&" FAIL")',
              f'=IF({F}+{E}=0,"0 fail on {period_words(n, "sheet")} with checks","see the red results below")', "tile_ok"),
             ("EMPTY CELLS", f'{stats["empty"]:,}' if stats else "not audited",
              ("all explained; " if not stats.get("open") else f'{stats["open"]:,} still open; ')
              + f'{stats["least_certain"]:,} least certain' if stats else "no Blank Cell Audit sheet yet", "tile")]
    lines = [[None] * LAST for _ in range(3)]
    for (a, v, t, st), col in zip(tiles, (2, 3, 6, 9)):
        for k, (x, style) in enumerate(((a, "tile_label"), (v, st), (t, "memo"))):
            lines[k][col - 1] = {"value": x, "style": style, "indent": 1, "line": "ink", "align": "left"}
    for k, h in enumerate((13, 24, 14)):
        lines[k][0] = {"text": "", "height": h}
    out += lines + [[]]
    if draft:                                  # a checkpoint says first that it is not finished
        out.append(band("Working draft", col=2))
        for texts in draft:
            out.append([None, {"text": texts[0], "style": "warn", "bold": True, "wrap": True},
                        {"text": " ".join(t for t in texts[1:] if t), "style": "small", "span": LAST - 2}])
        out.append([])
    # ---- key figures
    shown = L.annual_labels[-YEARS_SHOWN:] + L.quarterly_labels[-QUARTERS_SHOWN:]
    split = 3 + len(L.annual_labels[-YEARS_SHOWN:])
    if spec.get("figures"):
        out.append(band("Key figures", "Links to the model sheets; the fill marks the latest period", col=2))
        out.append([{"text": "", "row": "head", "from": 2}, {"text": ""}]
                   + [{"text": p, "align": "right", "fill": look.KEY_LATE if p == shown[-1] else None,
                       "line": "hair" if c == split else None} for c, p in enumerate(shown, 3)])
        for k, line in enumerate(figure_lines(b, spec["figures"])):
            main = line["main"]
            row = [{"text": "", **({"rule": "hair", "from": 2} if main and k else {})},
                   {"text": line["label"], "bold": main, "style": "plain" if main else "memo", "indent": 0 if main else 1}]
            for c, p in enumerate(shown, 3):
                row.append({"value": line["cells"].get(p), "fmt": line["fmt"], "align": "right",
                            "style": "link" if main else "growth", "fill": look.LATE if p == shown[-1] else None,
                            "line": "hair" if c == split else None})
            out.append(row)
        out.append([])
    # ---- charts
    if spec.get("charts"):
        years = len(L.annual_labels)
        word = NUMBERS[years].capitalize() if years < len(NUMBERS) else str(years)
        out.append(band(f"{word} years at a glance", "Fiscal years; the dark bar is the latest year", col=2))
        top = [None] * LAST
        top[0] = {"text": "", "height": 18}
        for ch, col in zip(spec["charts"][:4], CHART_COLS):
            top[ord(col) - 65] = {"text": ch["title"], "style": "head"}
        sheet["charts"] = [dict(ch, at=f"{col}{4 + len(out) + 1}", width=6.9, height=4.0) for ch, col in zip(spec["charts"][:4], CHART_COLS)]
        out.append(top)
        out += [[{"text": "", "height": 13.5}] for _ in range(9)] + [[]]
    # ---- sheet directory
    checks = check_cells(b)
    out.append(band("Sheets", "Click a name to open the sheet", col=2))
    head = [{"text": "", "row": "head", "from": 2}] + [None] * (LAST - 1)
    head[1], head[2], head[TYPE_COL - 1] = {"text": "Sheet"}, {"text": "What it holds"}, {"text": "Type"}
    head[CHECK_COL - 1] = {"text": "Checks", "align": "right"}
    out.append(head)
    sheet["check_rows"] = 4 + len(out)
    before = ""
    for s in b.sheets:
        if s.get("front") == "cover":
            continue
        kind = sheet_type(s)
        row = [None] * LAST
        row[0] = {"text": "", "fill": look.TABS[kind], "rule": "hair" if kind == before else "memo", "from": 2}
        name = s["name"][:31]
        row[1] = {"text": s["name"], "url": "#'%s'!A1" % name.replace("'", "''")}
        row[2] = {"text": about(b, s, spec, found), "style": "memo"}
        row[TYPE_COL - 1] = {"text": TYPES[kind], "style": "memo"}
        if s["name"] in checks:
            row[CHECK_COL - 1] = {"value": checks[s["name"]], "style": "ok", "align": "right"}
        out.append(row)
        before = kind
    row = [None] * LAST
    row[0] = {"text": "", "rule": "ink", "from": 2}
    row[1], row[CHECK_COL - 1] = {"text": "All sheets", "bold": True}, {"value": checks["All sheets"], "style": "ok", "bold": True, "align": "right"}
    out += [row, []]
    sheet["check_rows"] = (sheet["check_rows"], 4 + len(out) - 2)
    # ---- colour code, with the notes of the model beside it when they are short
    code = [("Typed in from a company document", "1,234.5", {"style": "input"}),
            ("Formula (such as 4Q = full year less nine months)", "1,234.5", {"style": "plain"}),
            ("Link to another sheet", "1,234.5", {"style": "link"}),
            ("Growth, margin or other memo line", "7.1%", {"style": "memo"}),
            ("Growth below zero", "(4.7%)", {"style": "down"}),
            ("Key total", "1,234.5", {"style": "plain", "bold": True, "fill": look.KEY}),
            ("Latest fiscal year and latest " + interim, "1,234.5", {"style": "input", "fill": look.LATE})]
    if changes:
        code.append(("Period on an earlier definition (note on the row label)", "1,234.5", {"style": "input", "fill": look.OLD_BASIS}))
    text = "\n".join(f"{a}. {t}" if a.lower() not in ("limits", "limit") else t for a, t in notes)
    beside = bool(text) and look.lines_needed(text, 6 * 12, look.SMALL) * 13 <= 15 * len(code)
    if notes and not beside:
        out.append(band("About this model", "Basis, comparability and limits", col=2))
        for a, t in notes:
            out.append([{"text": "", **({"rule": "hair", "from": 2} if a != notes[0][0] else {})}, {"text": a, "wrap": True},
                        {"text": t, "style": "small", "span": LAST - 2}])
        out.append([])
    title = band("Colour code", col=2) + [None] * (LAST - 2)
    if beside:
        title[5] = {"text": "Basis and limits", "style": "title"}
    out.append(title)
    for k, (words, number, st) in enumerate(code):
        row = [{"text": ""}, {"text": words, "style": "plain", "fill": st.get("fill")}, {"text": number, "align": "right", **st}]
        if beside and k == 0:
            row += [None, None, {"text": text, "style": "small", "span": 6, "down": len(code), "wrap": True}]
        out.append(row)
    return out


def about(b, s, spec, found):
    """One line on what a sheet holds."""
    name = s["name"]
    said = (spec.get("about") or {}).get(name) or s.get("about")
    if not said and name == "Sources" and found.get("sources"):
        said = re.sub(r"[;,.]?\s*see the Sources sheet\.?$", "", found["sources"], flags=re.I)
        said = said if look.px(said, look.SMALL) <= 6 * 12 * 7 - 8 else None
    if not said and s.get("kind") == "statement" and name not in ABOUT:
        said, room = "", 6 * 12 * 7 - 30
        titles = [b.block_text[id(x)][0] for x in s.get("blocks", [])]
        titles = list(dict.fromkeys(t for t in titles if not t.lower().startswith("year-to-date")))
        for i, t in enumerate(titles):
            t = t if i == 0 or t[:2].isupper() or re.match(r"[A-Z][a-z]*[A-Z&]", t) else t[:1].lower() + t[1:]
            longer = said + (", " if said else "") + t
            if look.px(longer, look.SMALL) > room:
                said += ", …" if said else t[:60]
                break
            said = longer
    return said or ABOUT.get(name, "")


def figure_lines(b, figures):
    """[{label, fmt, main, cells: {period: formula}}] for the key figures: links, growth and margin lines."""
    L, out = b.layout, []
    periods = L.annual_labels[-YEARS_SHOWN:] + L.quarterly_labels[-QUARTERS_SHOWN:]
    rows_ = {(s["short"], r["id"]): r for s in b.model["sheets"] if s.get("kind") == "statement"
             for bl in s.get("blocks") or [] for r in bl.get("rows", []) if r.get("id")}

    def cells(expr):
        got = {}
        for p in periods:
            f = b.render_expr("", expr, L.col_of[p], strict=True)
            m = re.fullmatch(r"=IF\(COUNT\((.+?)\)<1,\"\",\1\)", f or "")
            got[p] = f"={m[1]}" if m and has(expr, p) else f
        return got

    def has(expr, p):
        """The row holds a figure in this period, so a plain link shows no false zero."""
        s, r = expr.strip("{}").split(":")
        return b.value_at(s, r, p) is not None

    def expr_of(f):
        return f.get("expr") or "{%s}" % f["ref"]

    for f in figures:
        expr = expr_of(f)
        base = rows_.get(tuple(f["ref"].split(":"))) if f.get("ref") else {}
        out.append({"label": f["label"], "fmt": f.get("fmt") or (base or {}).get("fmt", "num"), "main": not f.get("memo"), "cells": cells(expr)})
        if f.get("growth"):
            line = {"label": f.get("growth_label", "Growth y/y"), "fmt": "pct", "main": False, "cells": {}}
            short, _, rid = (f.get("ref") or ":").partition(":")
            own = next((r["id"] for (s, _i), r in rows_.items() if s == short and r.get("type") == "growth_yoy" and r.get("of") == rid
                        and str(r.get("fmt", "pct")).startswith("pct") and not r.get("method")), None)
            if isinstance(f["growth"], str):
                line["cells"] = cells("{%s}" % f["growth"])
            elif own:
                line["cells"] = cells("{%s:%s}" % (short, own))
            else:
                from build_workbook import growth_formula
                for p in periods:
                    order = L.annual_labels if p in L.annual_labels else L.quarterly_labels
                    k = order.index(p) - (1 if p in L.annual_labels else L.interim_n)
                    if k >= 0:
                        cur, prev = (value_expr(b, expr, L.col_of[x]) for x in (p, order[k]))
                        if cur and prev:
                            line["cells"][p] = growth_formula(cur, prev)
            out.append(line)
        if f.get("margin"):
            m = f["margin"]
            expr_m = "{%s}" % m if isinstance(m, str) else f"({expr})/{{{b.model['front_page'].get('revenue')}}}"
            out.append({"label": f.get("margin_label", "Margin"), "fmt": "pct", "main": False, "cells": cells(expr_m)})
    return out


def value_expr(b, expr, col):
    """A single cell reference for one-row figures, the summed expression otherwise."""
    refs = b.expr_refs("", expr, col)
    return refs[0] if len(refs) == 1 else "SUM(%s)" % ",".join(refs)


def cover_finish(b, ws, sheet, rows_):
    from build_workbook import F_SUMMARY_FAIL, FILL_SUMMARY_FAIL
    a, z = sheet["check_rows"]
    col = chr(64 + CHECK_COL)
    for rng, cell in ((f"{col}{a}:{col}{z}", f"{col}{a}"), ("F7", "F7")):
        ws.conditional_formatting.add(rng, FormulaRule(formula=[f'ISNUMBER(SEARCH("FAIL",{cell}))'],
                                                       font=F_SUMMARY_FAIL, fill=FILL_SUMMARY_FAIL))


# -------------------------------------------------------------- Definition Changes --
def change_rows(b):
    from build_workbook import basis_periods_text
    out = [[{"text": "Sheet", "row": "head"}] + [{"text": t} for t in ("Row", "Earlier definition (shaded periods)", "Next definition", "Source")]]
    before = None
    for s in b.model["sheets"]:
        if s.get("kind") != "statement":
            continue
        labels = [str(r.get("label", "")) for bl in s.get("blocks", []) for r in bl.get("rows", [])]
        for bl in s.get("blocks", []):
            inside = [str(r.get("label", "")) for r in bl.get("rows", [])]
            part = ""                              # the caption above a row tells "Other, net" rows apart
            for row in bl.get("rows", []):
                if row.get("type") == "label":
                    part = str(row.get("label", "")).strip().rstrip(":")
                for ch in row.get("definition_changes") or []:
                    label = str(row.get("label", row.get("id", "")))
                    if part and inside.count(label) > 1:
                        label = f"{part}: {label}"
                    elif labels.count(label) > 1:
                        label = f"{b.block_text[id(bl)][0]}: {label}"
                    name = b.sheet_names[s["short"]]
                    at = b.registry[s["short"]].get(row.get("id"))
                    out.append([{"text": name if name != before else "", "bold": True, "rule": "hair" if name == before else "memo", "wrap": True},
                                {"text": label, "wrap": True, **({"url": f"#'{name}'!A{at}"} if at else {})},
                                {"text": f"{ch['old']} ({basis_periods_text(ch)})", "wrap": True, "style": "small"},
                                {"text": ch["new"], "wrap": True, "style": "small"}, {"text": ch["source"], "wrap": True, "style": "small"}])
                    before = name
    return out


# -------------------------------------------------------------------------- charts --
def chart_rows(b, sheet):
    """One dark band per group with up to four charts under it."""
    out, charts = [[]], []
    for g in b.model["front_page"]["chart_page"]:
        row = [{"text": g["title"], "row": "band"}]
        if g.get("basis"):
            row.append({"text": g["basis"]})
        out.append(row)
        top = 4 + len(out)
        line = []
        for ch, col in zip(g["charts"][:4], "ABCD"):
            short, rid = ch["ref"].split(":")
            line.append({"text": ch["title"], "style": "head", "url": f"#'{b.sheet_names[short]}'!A{b.registry[short][rid]}"})
            charts.append(dict(ch, at=f"{col}{top + 1}", width=8.4, height=4.3))
        line[0]["height"] = 18
        out.append(line)
        out += [[{"text": "", "height": 14}] for _ in range(9)] + [[]]
    sheet["charts"] = charts
    return out


def draw_charts(b, ws, charts):
    L = b.layout
    a, z = (L.col_of[x] for x in (L.annual_labels[0], L.annual_labels[-1]))
    n = len(L.annual_labels)
    rows_ = {(s["short"], r["id"]): r for s in b.model["sheets"] if s.get("kind") == "statement"
             for bl in s.get("blocks") or [] for r in bl.get("rows", []) if r.get("id")}

    def text(size, color, bold=False):
        p = Paragraph(pPr=ParagraphProperties(defRPr=CharacterProperties(sz=size, b=bold, solidFill=color, latin=DrawFont(typeface=look.FONT))),
                      endParaRPr=CharacterProperties())
        return RichText(p=[p])

    for ch in charts:
        short, rid = ch["ref"].split(":")
        r = b.registry[short][rid]
        fmt = ch.get("fmt") or rows_[short, rid].get("fmt", "num")
        values = [v for v in (b.value_at(short, rid, p) for p in L.annual_labels) if v is not None]
        top, low = max(values, default=0), min(values, default=0)
        code = "0.0%" if fmt.startswith("pct") else {"num1": "#,##0.0", "ps": "0.00", "ps3": "0.000", "x": '0.0"x"'}.get(fmt, "#,##0")
        big = next(((m, w) for m, w in ((1e6, ',,"m"'), (1e5, ',"k"')) if max(top, -low) >= m), None) if code.startswith("#") else None
        if big:                                    # 34,560,856 would not fit above its bar
            code = "#,##0" + (".0" if max(top, -low) < big[0] * 1000 else "") + big[1]
        g = BarChart()
        g.type, g.gapWidth, g.legend, g.style = "col", 45, None, 2
        g.add_data(Reference(DummyWorksheet(b.sheet_names[short]), min_col=a, max_col=z, min_row=r), from_rows=True, titles_from_data=False)
        g.set_categories(Reference(DummyWorksheet(LABELS), min_col=1, max_col=n, min_row=1))
        bars = g.series[0]
        bars.graphicalProperties = GraphicalProperties(solidFill=look.MUTED_BAR)
        bars.graphicalProperties.line.noFill = True
        bars.invertIfNegative = False
        last = DataPoint(idx=n - 1)
        last.graphicalProperties = GraphicalProperties(solidFill=look.INK)
        last.graphicalProperties.line.noFill = True
        bars.dPt.append(last)
        off = dict(showSerName=False, showCatName=False, showLegendKey=False, showPercent=False)
        bars.dLbls = DataLabelList(dLbl=[DataLabel(idx=n - 1, showVal=True, numFmt=code, dLblPos="outEnd", txPr=text(900, look.INK, True), **off)],
                                   showVal=False, **off)
        g.x_axis.delete = g.y_axis.delete = False
        step = look.nice_step(max(top, 0) - min(low, 0))
        # as many decimals on the axis as its steps need
        axis = "0%" if fmt.startswith("pct") else "#,##0" if not step or step >= 1 else "0.0" if step >= .1 else "0.00"
        if fmt.startswith("pct") and step and step < .01:
            axis = "0.0%"
        if big:
            axis = "#,##0" + big[1]
        g.y_axis.numFmt = NumFmt(formatCode=axis, sourceLinked=False)
        g.y_axis.majorGridlines.spPr = GraphicalProperties(ln=LineProperties(solidFill=look.GRID, w=6350))
        g.y_axis.graphicalProperties = GraphicalProperties(ln=LineProperties(noFill=True))
        g.x_axis.graphicalProperties = GraphicalProperties(ln=LineProperties(solidFill=look.HAIR, w=9525))
        g.x_axis.txPr = g.y_axis.txPr = text(750, look.MEMO)
        g.x_axis.majorTickMark = g.y_axis.majorTickMark = "none"
        g.x_axis.tickLblPos = "low"
        if low >= 0:
            g.y_axis.scaling.min = 0
        if step:
            g.y_axis.majorUnit = step
        g.graphical_properties = GraphicalProperties(noFill=True, ln=LineProperties(noFill=True))
        g.width, g.height = ch["width"], ch["height"]
        ws.add_chart(g, ch["at"])


def chart_labels(b):
    """Year labels of the charts on a veryHidden sheet: the first, the middle and the last year, so none overlaps."""
    if not any(ws._charts for ws in b.wb.worksheets):
        return
    names = [re.sub(r"^FY20", "FY", x) for x in b.layout.annual_labels]
    n = len(names)
    keep = set(range(n)) if n <= 5 else {0, (n - 1) // 2, n - 1}
    ws = b.wb.create_sheet(LABELS)
    ws.append([x if i in keep else " " for i, x in enumerate(names)])
    ws.sheet_state = "veryHidden"


# -------------------------------------------------------------- what the page shows --
def find(model):
    return {(s["short"], r["id"]): r for s in model["sheets"] if s.get("kind") == "statement"
            for bl in s.get("blocks") or [] if not bl.get("months") for r in bl.get("rows", []) if r.get("id")}


def resolve(model, analysis=None, cover=None, skip_missing=False):
    """model["front_page"] and model["key_rows"]: the host's raw/cover_spec.json, completed from raw/analysis_spec.json.
    A reference to a row that does not exist is an error of the spec, except in a checkpoint (skip_missing), whose scope
    may leave the row out; a default is left out silently."""
    a, c, rows_ = analysis or {}, dict(cover or {}), find(model)
    have = lambda ref: isinstance(ref, str) and ref.count(":") == 1 and tuple(ref.split(":")) in rows_
    if skip_missing:
        def kept(items):
            return [x for x in items if all(have(ref) for _w, ref in named_refs({"figures": [x]} if "expr" in x or "label" in x else {"charts": [x]}))]
        for k in ("figures", "charts"):
            if k in c:
                c[k] = kept(c[k])
        if "chart_page" in c:
            c["chart_page"] = [g for g in (dict(g, charts=kept(g.get("charts") or [])) for g in c["chart_page"]) if g["charts"]]
    wrong = [f"{where}: {ref}" for where, ref in named_refs(c) if not have(ref)]
    if wrong:
        raise ValueError("raw/cover_spec.json names rows the model does not have: " + "; ".join(wrong[:8]))
    # the front page never grows with the model: a company without an analysis spec gets no figures it did not choose
    refs = {k: a.get(k) for k in ("revenue", "operating_income", "net_income", "eps_diluted", "cfo") if have(a.get(k))}
    capex = a.get("capex") if isinstance(a.get("capex"), list) else [a.get("capex")]
    label = lambda ref: rows_[tuple(ref.split(":"))].get("label", "")
    unit = a.get("unit") or {}
    if "figures" not in c:
        figures = []
        if "revenue" in refs:
            figures.append({"label": label(refs["revenue"]), "ref": refs["revenue"], "growth": True})
        if "operating_income" in refs:
            figures.append({"label": label(refs["operating_income"]), "ref": refs["operating_income"], "margin": "revenue" in refs})
        if "eps_diluted" in refs:
            figures.append({"label": "Diluted EPS", "ref": refs["eps_diluted"], "growth": True})
        if "cfo" in refs and capex and all(map(have, capex)):
            figures.append({"label": "Free cash flow (CFO + capex)", "fmt": "num",
                            "expr": "+".join("{%s}" % x for x in [refs["cfo"], *capex])})
        if have(unit.get("row")):
            figures.append({"label": unit.get("name") or label(unit["row"]), "ref": unit["row"], "growth": True})
        if have("UE:ue_ebit") and rows_["UE", "ue_ebit"].get("fmt", "num") != "pct":
            figures.append({"label": label("UE:ue_ebit"), "ref": "UE:ue_ebit", "growth": True})
        c["figures"] = figures
    chart = lambda title, ref: {"title": title, "ref": ref} if have(ref) else None
    if "charts" not in c:
        c["charts"] = [x for x in (chart(label(refs["revenue"]) if "revenue" in refs else "", refs.get("revenue")),
                                   chart("Operating margin", "CS:cs_margin"),
                                   chart("Diluted EPS", refs.get("eps_diluted")),
                                   chart(label("UE:ue_ebit") if have("UE:ue_ebit") else "Cash from operations", "UE:ue_ebit" if have("UE:ue_ebit")
                                         else refs.get("cfo"))) if x]
    if "chart_page" not in c:
        page = [{"title": "Company", "charts": [x for k in ("revenue", "operating_income", "net_income", "eps_diluted") if k in refs
                                                for x in [chart("Diluted EPS" if k == "eps_diluted" else label(refs[k]), refs[k])]]}]
        if have("UE:ue_units"):
            page.append({"title": "Per " + unit.get("singular", "unit"),
                         "charts": [chart(label("UE:" + k), "UE:" + k) for k in ("ue_units", "ue_rev", "ue_ebit", "ue_cash") if have("UE:" + k)]})
        for key, title in (("revenue", "Segment revenue"), ("operating_profit", "Segment profit")):
            page.append({"title": title, "charts": [chart(s.get("name") or label(s[key]), s[key]) for s in a.get("segments") or [] if have(s.get(key))][:4]})
        c["chart_page"] = [g for g in page if g["charts"]]
    c["revenue"] = refs.get("revenue")
    model["front_page"] = c
    named = list(refs.values()) + [f["ref"] for f in c["figures"] if f.get("ref") and not f.get("memo")]
    model["key_rows"] = list(dict.fromkeys(named))
    return c


def named_refs(c):
    for f in c.get("figures") or []:
        if f.get("expr"):
            yield from ((f"figure {f.get('label')}", x) for x in re.findall(r"\{([^{}]+)\}", f["expr"]))
        else:
            yield f"figure {f.get('label')}", f.get("ref")
        for k in ("growth", "margin"):
            if isinstance(f.get(k), str):
                yield f"figure {f.get('label')}, {k}", f[k]
    for ch in list(c.get("charts") or []) + [x for g in c.get("chart_page") or [] for x in g.get("charts") or []]:
        yield f"chart {ch.get('title')}", ch.get("ref")


def main():
    if len(sys.argv) != 3 or sys.argv[1] != "check":
        sys.exit(__doc__)
    root = Path(sys.argv[2])
    read = lambda p: json.loads(p.read_text(encoding="utf-8")) if p.is_file() else {}
    try:
        page = resolve(read(root / "model.json"), read(root / "raw" / "analysis_spec.json"), read(root / "raw" / "cover_spec.json"))
    except (ValueError, KeyError) as exc:
        sys.exit(f"COVER SPEC ERROR: {exc}")
    print(f"cover: {len(page['figures'])} figures, {len(page['charts'])} charts; Charts sheet: "
          f"{sum(len(g['charts']) for g in page['chart_page'])} charts in {len(page['chart_page'])} groups")


if __name__ == "__main__":
    main()
