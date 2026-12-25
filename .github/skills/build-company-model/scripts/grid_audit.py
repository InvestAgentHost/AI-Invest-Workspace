#!/usr/bin/env python3
"""Grid completeness audit: every blank source cell in the SAVED workbook must
carry a recorded reason backed by named documents.

The expected set is the workbook grid -- every `input` row on every statement
sheet x every period column of the model window (and every month column of a
monthly block). It is NOT the register's `applicable_periods`: a period the
build left out of a row's span is still a cell, and its blank still needs a
reason. Row-level reasons are allowed for bulk cases (an annual-only
disclosure, years before a metric existed). Cells that match a typical miss
pattern ("likely-miss flags") accept only the stronger reasons listed in
FLAG_OK, mostly at cell level, so a row-wide entry cannot wave them through.

Usage:
  grid_audit.py WORKBOOK.xlsx [--model model.json] [--register raw/metric_register.json]
      [--reasons raw/blank_cells.json] [--reasons-dir raw/blank_cells/]
      [--plan raw/document_plan.json] [--cell-map raw/workbook_cell_map.json]
      [--selected raw/selected_observations.json] [--out raw/grid_audit.json]
      [--worklist raw/blank_worklist.json] [--emit-sheet raw/blank_audit_sheet.json]

Without --model the audit reads only the saved workbook (hidden row map and
period header row), so it can scan any workbook this skill delivered. That
mode does not know legacy era spans (era-split sheets show extra blanks)
and cannot skip first-reported memo rows; pass --model when available.

Reasons: {"entries": [...]} in --reasons (host file) and one file per sweep
agent in --reasons-dir (the file name is the reviewer; reviewers declared inside
those files are ignored). Each entry names `sheet` + `row_id` (or `row_ids`, or
`label` in workbook-only mode), a selector -- `periods` (cell level) or `scope`
annual|quarterly|all with optional `from`/`to` (row level) -- a `reason`, the
plan `docs` checked (list), `reviewers` (list) and a `note`. See REASONS and
FLAG_OK below and shared-rules.md section 7 for the rules in words.
N/D, inaccessible and pending cells already recorded in the pipeline coverage
(--cell-map + --selected) are read from there; do not re-enter them.

Exit codes: 0 pass; 3 blocked (any unresolved cell or split row) or limited
(remaining blanks are inaccessible evidence only); 1 invalid reason entries;
2 unreadable input. Read the JSON status, not only the exit code.
"""
import argparse
import collections
import hashlib
import json
import re
import sys
from pathlib import Path

import openpyxl

HDR_LABEL_ROW, DATA_START_COL = 3, 3
ROW_MAP_SHEET = "_Model Row Map"
MONTH_RE = re.compile(r"^(\d{4})-(\d{2})M$")
ANNUAL_HDR_RE = re.compile(r"^(FY\s*'?\d{2,4}[A-Z]?|FY\d{1,2}/\d{4}|\d{4}[A-Z]?)$", re.I)
# interim number: "Q1"/"H1" (not preceded by a letter, not followed by a
# digit: "FY24 Q1", "2024 H1", "FY2024Q1") or "1Q"/"1H" (not preceded by a
# digit: "1Q24", "1H25", "3Q FY24"). A year's last digit next to a Q/H
# ("FY24 Q1") must never be read as the interim number.
INTERIM_NO_RES = (re.compile(r"(?<![A-Za-z])[QH]\s*([1-4])(?![0-9])", re.I),
                  re.compile(r"(?<![0-9])([1-4])\s*[QH]", re.I))
INTERIM_HDR_RE = re.compile(r"(?<![A-Za-z])[QH]\s*[1-4](?![0-9])|(?<![0-9])[1-4]\s*[QH]", re.I)

# reason: (min distinct docs per entry, min distinct reviewers per entry, required field)
REASONS = {
    "not_disclosed": (1, 1, None),            # cell level; >=2 docs and >=2 independent reviewers per CELL
    "not_disclosed_any_period": (2, 2, None),  # row kept empty on purpose; row must have no values. In the
                                               # host file one entry needs 2 docs and 2 reviewers; agent files
                                               # (one reviewer each) are combined per row, as for not_disclosed
    "cadence_not_disclosed": (2, 1, None),    # scope annual|quarterly; docs of the missing cadence
    "before_first_disclosure": (1, 1, "boundary"),
    "after_last_disclosure": (1, 1, "boundary"),
    "not_applicable": (1, 1, None),
    "no_item_this_period": (1, 1, None),
    "in_other_row": (1, 0, "other_row"),
    "inaccessible": (1, 0, None),
    "pending": (0, 0, "note"),
    "user_excluded": (0, 0, "note"),
}
ND_MIN_DOCS, ND_MIN_REVIEWERS = 2, 2
CELL_ONLY = {"not_disclosed"}
COVERS_PERIOD = {"not_disclosed", "no_item_this_period", "not_applicable", "inaccessible", "in_other_row"}
STATEMENT_SHEETS = {"income statement", "balance sheet", "cash flow", "bs detail"}
RELATIONS = {"ytd_as_filed", "derived", "old_definition", "new_definition", "same_metric_other_row"}
FLAG_OK = {
    "Q4_GAP": {"not_disclosed", "in_other_row", "inaccessible", "pending"},
    "FY_GAP": {"not_disclosed", "in_other_row", "inaccessible", "pending"},
    "INTERIOR_GAP": {"not_disclosed", "no_item_this_period", "in_other_row", "inaccessible", "pending"},
    "EDGE_PRIOR_YEAR": {"not_disclosed", "before_first_disclosure", "in_other_row", "inaccessible", "pending"},
    "EDGE_NEXT_YEAR": {"not_disclosed", "after_last_disclosure", "in_other_row", "inaccessible", "pending"},
    "CADENCE": {"cadence_not_disclosed", "before_first_disclosure", "after_last_disclosure", "not_disclosed",
                "in_other_row", "inaccessible", "pending"},
}
CELL_FLAGS = {"Q4_GAP", "FY_GAP", "INTERIOR_GAP"}     # need a cell-level entry
EDGE_FLAGS = {"EDGE_PRIOR_YEAR", "EDGE_NEXT_YEAR"}    # cell level, or before/after with comparative_checked
CADENCE_TOKENS = {"q", "a", "fy", "qtr", "quarter", "quarterly", "annual", "ann", "yr", "h", "half"}
CUMULATIVE_RE = re.compile(r"\b(ytd|[369]m|cumulative|year[- ]to[- ]date)\b|as filed", re.I)
VENUE_TOKENS = {"ar", "deck", "release", "rel", "supp", "supplement", "10k", "10q", "pr", "cmd", "call", "ir"}
UNRESOLVED = ("unexplained", "pending", "needs_cell_level_check", "needs_cadence_evidence",
              "needs_second_reader", "conflicting_reasons")
# explained, but reviewer independence rests on names typed in the host file (no agent files):
# a same-session or unproven second reading; allowed in a limited delivery only
LIMITED = ("not_disclosed_declared_reviewers",)


def year_of(label):
    d4 = re.findall(r"\d{4}", str(label))
    if d4:
        return int(d4[-1])
    d2 = re.findall(r"\d{2}", str(label))
    return 2000 + int(d2[-1]) if d2 else None


def interim_no(label):
    for rx in INTERIM_NO_RES:
        m = rx.search(str(label))
        if m:
            return int(m.group(1))
    return None


def is_blank(v):
    return v is None or (isinstance(v, str) and v.strip() == "")


def norm_label(text):
    t = str(text or "").lower()
    t = re.sub(r"\([^)]*\)", " ", t)
    t = re.sub(r"\b(quarterly|quarter|annual|year|fy|q)\b", " ", t)
    return re.sub(r"[^a-z0-9%]+", " ", t).strip()


def id_core(row_id):
    """Row id without cadence and venue tokens: 'units_q_arfi_units' -> 'units_arfi_units'."""
    return "_".join(t for t in str(row_id).lower().split("_") if t not in CADENCE_TOKENS | VENUE_TOKENS)


def as_list(value, where, field, invalid):
    if value is None:
        return []
    if not isinstance(value, list) or not all(isinstance(x, str) and x.strip() for x in value):
        invalid.append(f"{where}: '{field}' must be a list of non-empty strings")
        return None
    return value


class Grid:
    """Input rows of the saved workbook with their populated/blank cells."""

    def __init__(self, workbook, model=None, register=None):
        self.path = Path(workbook)
        self.sha256 = hashlib.sha256(self.path.read_bytes()).hexdigest()
        self.wb = openpyxl.load_workbook(workbook, data_only=False)
        if ROW_MAP_SHEET not in self.wb.sheetnames:
            raise ValueError(f"{workbook}: no {ROW_MAP_SHEET!r} sheet; not a workbook built by build_workbook.py")
        self.model, self.has_register = model, register is not None
        self.evaluator, self.short_of = None, {}
        mtype = {m.get("metric_id"): m.get("measurement_type") for m in (register or {}).get("metrics", [])}
        self.rows, self.any_rows = [], {}   # any_rows: (sheet,row_id) -> {"label", "cells"} for every mapped row
        self.unrecognised_headers = set()
        rowmap = list(self.wb[ROW_MAP_SHEET].iter_rows(values_only=True))[1:]
        by_sheet = collections.defaultdict(list)
        for sheet, row_id, wrow, block, rtype in rowmap:
            by_sheet[sheet].append((row_id, int(wrow), int(block) - 1, rtype))
        specs, layout = {}, None
        if model:
            sys.path.insert(0, str(Path(__file__).resolve().parent))
            from build_workbook import Layout, sanitize_sheet_name, sheet_displays
            layout = Layout(model["periods"])
            self.annual, self.interim = list(layout.annual_labels), list(layout.quarterly_labels)
            self.interim_n = int(model["periods"].get("interim_per_year", 4))
            for s in model.get("sheets", []):
                if s.get("kind") == "statement":
                    specs[sanitize_sheet_name(s["name"])] = (s, sheet_displays(s))
                    self.short_of[sanitize_sheet_name(s["name"])] = s.get("short")
            from verify_model import Evaluator
            self.evaluator = Evaluator(model)
        else:
            self.annual, self.interim, self.interim_n = [], [], 4
        self.months = []
        full = full_labels(self.wb)
        self.titles = {}
        if model:
            import look
            own = look.model_words(model)
            self.titles = {(sanitize_sheet_name(s["name"]), i): t for s in model["sheets"] if s.get("kind") == "statement"
                           for i, (t, _b) in enumerate(look.section_titles(s, own))}
        for sheet, entries in by_sheet.items():
            ws = self.wb[sheet]
            if model:
                cols = {l: layout.col_of[l] for l in layout.all_labels}
            else:
                cols = self._header_cols(ws)
            spec, displays = specs.get(sheet, (None, None))
            block_first = {}
            for _, wrow, block, _ in entries:
                block_first[block] = min(block_first.get(block, wrow), wrow)
            for row_id, wrow, block, rtype in entries:
                block_spec = spec["blocks"][block] if spec and block < len(spec.get("blocks", [])) else {}
                month_cols = self._month_cols(ws, block_spec, block, block_first, entries)
                use = month_cols if month_cols else cols
                label = full.get((sheet, wrow), ws.cell(row=wrow, column=1).value)
                cells = {p: not is_blank(ws.cell(row=wrow, column=c).value) for p, c in use.items()}
                self.any_rows[(sheet, row_id)] = {"label": str(label or ""), "cells": cells, "type": rtype}
                if rtype != "input":
                    continue
                if spec is not None and any(r.get("id") == row_id and (r.get("basis_memo_of") or r.get("printed_growth_of"))
                                            for r in block_spec.get("rows", [])):
                    # first-reported memo values (restated overlap periods only) and printed
                    # first-year growth rates are partial by design: not grid rows
                    continue
                if not month_cols and spec is not None:
                    cells = {p: v for p, v in cells.items() if self._in_presentation(spec, displays, block, p, layout)}
                fmt = next((ws.cell(row=wrow, column=use[p]).number_format for p, v in cells.items() if v), None)
                row_spec = next((r for r in block_spec.get("rows", []) if r.get("id") == row_id), {})
                mid = row_spec.get("metric_id") or (row_spec.get("metric_ids") or [None])[-1]
                if spec is not None:
                    statement_like = bool(spec.get("notes")) or spec.get("short") == "BSD" or \
                        displays[block] in ("statement", "era") and spec.get("short") in ("IS", "BS", "CF")
                else:
                    statement_like = sheet.lower() in STATEMENT_SHEETS
                self.rows.append({"sheet": sheet, "row_id": row_id, "label": str(label or ""), "block": block,
                                  "metric_id": mid, "cells": cells, "fmt": fmt, "monthly": bool(month_cols),
                                  "mtype": mtype.get(mid), "statement_like": statement_like,
                                  "wrow": wrow, "section": self._section(ws, block_spec, block, wrow)})
                for m in month_cols:
                    if m not in self.months:
                        self.months.append(m)
        if not self.rows and not self.annual and not self.interim:
            raise ValueError("no statement sheet with a period header row")
        self.periods = self.annual + self.interim
        self.order = {p: i for i, p in enumerate(self.periods + sorted(self.months))}

    def _header_cols(self, ws):
        cols = {}
        for c in range(DATA_START_COL, ws.max_column + 1):
            v = ws.cell(row=HDR_LABEL_ROW, column=c).value
            if not isinstance(v, str) or v.strip() in ("", "·"):
                continue
            v = v.strip()
            if ANNUAL_HDR_RE.match(v) and not INTERIM_HDR_RE.search(v):
                cols[v] = c
                if v not in self.annual:
                    self.annual.append(v)
            elif INTERIM_HDR_RE.search(v) and year_of(v):
                cols[v] = c
                if v not in self.interim:
                    self.interim.append(v)
                if re.search(r"H", v, re.I):
                    self.interim_n = 2
            else:
                self.unrecognised_headers.add(f"{ws.title}!{v}")
        return cols

    def _section(self, ws, block_spec, block, wrow):
        """The numbered section a row sits in, as its title bar reads ("3. Finance receivables")."""
        title = self.titles.get((ws.title, block)) if block_spec else ""
        if title:
            return f"{block + 1}. {title}"
        for r in range(wrow - 1, HDR_LABEL_ROW, -1):   # workbook-only: the nearest numbered bar above
            v = ws.cell(row=r, column=1).value
            if isinstance(v, str) and re.match(r"^\d+\. ", v.strip()):
                return v.strip()
        return ""

    def _month_cols(self, ws, block_spec, block, block_first, entries):
        """Month label -> column for a monthly block; {} otherwise."""
        if block_spec.get("months"):
            return {m: DATA_START_COL + i for i, m in enumerate(block_spec["months"])}
        if self.model:
            return {}
        first = block_first[block]
        prev_end = max([w for _, w, b, _ in entries if b < block] or [0])
        for r in range(first - 1, max(prev_end, HDR_LABEL_ROW), -1):
            v = ws.cell(row=r, column=DATA_START_COL).value
            if isinstance(v, str) and MONTH_RE.match(v.strip()):
                out, c = {}, DATA_START_COL
                while isinstance(ws.cell(row=r, column=c).value, str) and MONTH_RE.match(ws.cell(row=r, column=c).value.strip()):
                    out[ws.cell(row=r, column=c).value.strip()] = c
                    c += 1
                return out
        return {}

    @staticmethod
    def _in_presentation(spec, displays, block, period, layout):
        """A period belongs to exactly one filed presentation block: an era owns
        its span; the face owns the rest. Schedules own every period."""
        disp = displays[block]
        blocks = spec.get("blocks", [])
        eras = [b for b, d in zip(blocks, displays) if d == "era" and b.get("periods")]
        if disp == "era":
            span = blocks[block].get("periods")
            return layout.spec_in_span(span, period) if span else True
        if disp == "statement" and eras:
            if any(layout.spec_in_span(e["periods"], period) for e in eras):
                span = blocks[block].get("periods")
                return bool(span) and layout.spec_in_span(span, period)
        return True

    def computed(self, sheet, row_id, period):
        """Numeric value of a mapped row at a period, or None. Input rows: the saved
        literal. Formula rows: recomputed from model.json with strict missing-value
        semantics (every operand present), never from the formula text."""
        row = self.any_rows.get((sheet, row_id))
        if row is None or period not in row["cells"]:
            return None
        if row.get("type", "input") == "input":
            return True if row["cells"][period] else None
        if self.evaluator is None:
            return None
        ev, short = self.evaluator, self.short_of.get(sheet)
        spec = ev.rows.get((short, row_id))
        if spec is None:
            return None
        try:
            kind = spec.get("type", "input")
            if kind in ("calc", "check"):
                from build_workbook import period_expression
                if not ev.in_span(spec, period):
                    return None
                expr = period_expression(spec, period, ev.quarterly)
                return ev.eval_expr(expr, short, period, (), "strict") if expr else None
            if kind == "subtotal":
                vals = [ev.value(short, c, period) for c in spec.get("children", [])]
                return sum(vals) if vals and all(v is not None for v in vals) else None
            return ev.value(short, row_id, period)
        except (ValueError, ZeroDivisionError, KeyError, IndexError):
            return None

    def kind(self, p):
        if p in self.annual:
            return "annual"
        if p in self.interim:
            return "interim"
        if MONTH_RE.match(str(p)):
            return "month"
        return "interim" if INTERIM_HDR_RE.search(str(p)) else "annual"


def likely_miss_flags(grid):
    """{(sheet, row_id, period): set(flags)} for blank cells that look like misses."""
    flags = collections.defaultdict(set)
    n = grid.interim_n
    by_sheet_label = collections.defaultdict(list)
    block_both = collections.defaultdict(lambda: [0, 0])
    for r in grid.rows:
        if r["monthly"]:
            continue
        if norm_label(r["label"]):
            by_sheet_label[(r["sheet"], norm_label(r["label"]))].append(r)
        has_a = any(r["cells"].get(a) for a in grid.annual)
        has_q = any(r["cells"].get(q) for q in grid.interim)
        if has_a or has_q:
            block_both[(r["sheet"], r["block"])][0] += 1
            block_both[(r["sheet"], r["block"])][1] += has_a and has_q
    for r in grid.rows:
        c, key = r["cells"], (r["sheet"], r["row_id"])
        if r["monthly"]:
            seq = sorted(c)
            filled = [i for i, m in enumerate(seq) if c[m]]
            if filled:
                for i in range(filled[0], filled[-1] + 1):
                    if not c[seq[i]]:
                        flags[key + (seq[i],)].add("INTERIOR_GAP")
            continue
        A = [p for p in grid.annual if p in c]
        Q = [p for p in grid.interim if p in c]
        q_by_year = collections.defaultdict(dict)
        for q in Q:
            if year_of(q) and interim_no(q):
                q_by_year[year_of(q)][interim_no(q)] = q
        a_by_year = {year_of(a): a for a in A if year_of(a)}
        uses_interim = any(c.get(q) for q in Q)
        # year-end balances: the FY value is also the 4Q observation. Rates (margins, mixes) only
        # when the row is already used on the interim grid; unknown types with a register count as stocks
        stockish = r["mtype"] == "stock" or (grid.has_register and r["mtype"] not in ("flow", "rate"))
        for y in set(a_by_year) | set(q_by_year):
            qs, fy = q_by_year.get(y, {}), a_by_year.get(y)
            last = qs.get(n)
            earlier = [qs.get(k) for k in range(1, n)]
            earlier_filled = bool(earlier) and all(q and c.get(q) for q in earlier)
            if last and not c[last]:
                if (fy and c.get(fy) and (uses_interim or stockish)) or earlier_filled:
                    flags[key + (last,)].add("Q4_GAP")
            if fy and not c[fy] and earlier_filled:
                flags[key + (fy,)].add("FY_GAP")
        for seq in (A, Q):
            filled = [i for i, p in enumerate(seq) if c[p]]
            if filled:
                for i in range(filled[0], filled[-1] + 1):
                    if not c[seq[i]]:
                        flags[key + (seq[i],)].add("INTERIOR_GAP")
        fa = [i for i, p in enumerate(A) if c[p]]
        if fa and fa[0] > 0:
            flags[key + (A[fa[0] - 1],)].add("EDGE_PRIOR_YEAR")
        if fa and fa[-1] < len(A) - 1:
            flags[key + (A[fa[-1] + 1],)].add("EDGE_NEXT_YEAR")
        has_a, has_q = bool(fa), uses_interim
        total, both = block_both[(r["sheet"], r["block"])]
        sibling = has_a != has_q and any(
            o is not r and any(o["cells"].get(p) for p in (grid.interim if has_a else grid.annual))
            for o in by_sheet_label.get((r["sheet"], norm_label(r["label"])), []))
        if has_a != has_q and ((total >= 2 and both * 2 >= total) or sibling):
            for p in (Q if has_a else A):
                if not c[p]:
                    flags[key + (p,)].add("CADENCE")
    return flags


def split_rows(grid):
    """Pairs of input rows on one sheet that look like ONE metric split across
    two rows (by venue or cadence): the same row id once cadence/venue tokens
    are removed, or the same normalised label and number format within one
    block or with complementary cadence; and their filled periods barely
    overlap, so each row covers only part of the grid."""
    rows = [r for r in grid.rows if not r["monthly"] and any(r["cells"].values())]
    out = []
    for i, a in enumerate(rows):
        for b in rows[i + 1:]:
            if a["sheet"] != b["sheet"]:
                continue
            same_id = bool(id_core(a["row_id"])) and id_core(a["row_id"]) == id_core(b["row_id"])
            fa = {p for p, v in a["cells"].items() if v}
            fb = {p for p, v in b["cells"].items() if v}
            cad = lambda f: ("annual" if f <= set(grid.annual) else "interim" if f <= set(grid.interim) else "both")
            # a shared caption alone ("Balance at end of year") repeats across notes and units; it signals
            # a split only when one row is annual-only and the other interim-only, the unit token of the
            # row ids agrees, and neither row is a cumulative (YTD / 9M as filed) supporting row
            tail = lambda r: str(r["row_id"]).rsplit("_", 1)[-1] if "_" in str(r["row_id"]) else None
            same_label = (bool(norm_label(a["label"])) and norm_label(a["label"]) == norm_label(b["label"])
                          and a["fmt"] == b["fmt"] and {cad(fa), cad(fb)} == {"annual", "interim"}
                          and tail(a) == tail(b)
                          and not CUMULATIVE_RE.search(a["label"] + " " + b["label"]))
            if not (same_id or same_label):
                continue
            if len(fa & fb) <= max(1, min(len(fa), len(fb)) // 10) and (fa - fb) and (fb - fa):
                out.append((a["sheet"], a["row_id"], b["row_id"], a["label"]))
    return out


def load_plan(path):
    if not path or not Path(path).exists():
        return None
    plan = json.loads(Path(path).read_text(encoding="utf-8"))
    return {d["id"]: d for d in plan.get("documents", []) if isinstance(d, dict) and "id" in d}


def doc_periods(doc):
    p = doc.get("periods")
    if isinstance(p, str):
        return [p]
    return [x for x in p if isinstance(x, str)] if isinstance(p, list) else None


def label_kind(label):
    if MONTH_RE.match(label):
        return "month"
    return "interim" if INTERIM_HDR_RE.search(label) else "annual"


def doc_covers(grid, doc, period):
    """True when the document could print `period`: its own period, the next
    year's comparative column, the annual report for a year-end interim cell,
    or the Q4 report for a full-year cell. None when the plan gives no periods."""
    periods = doc_periods(doc)
    if not periods:
        return None
    if period in periods:
        return True
    y, k = year_of(period), grid.kind(period)
    for dp in periods:
        dy, dk = year_of(dp), label_kind(dp)
        if dy is None or y is None or dy not in (y, y + 1):
            continue
        if k == "month" or (dk == k == "annual"):
            return True
        if dk == k == "interim" and interim_no(dp) == interim_no(period):
            return True
        if k == "interim" and interim_no(period) == grid.interim_n and dk == "annual" and dy == y:
            return True
        if k == "annual" and dk == "interim" and interim_no(dp) == grid.interim_n:
            return True
    return False


def load_entries(args):
    """[(source, entry)] from the host file, the per-agent directory and the
    pipeline coverage (N/D, inaccessible, pending already recorded there)."""
    entries = []
    if args.reasons and Path(args.reasons).exists():
        for e in json.loads(Path(args.reasons).read_text(encoding="utf-8")).get("entries", []):
            entries.append(("main", e))
    agents = set()
    if args.reasons_dir and Path(args.reasons_dir).is_dir():
        for f in sorted(Path(args.reasons_dir).glob("*.json")):
            agents.add(f.stem)
            for e in json.loads(f.read_text(encoding="utf-8")).get("entries", []):
                entries.append((f"agent:{f.stem}", {**e, "reviewers": [f.stem]} if isinstance(e, dict) else e))
    if args.cell_map and Path(args.cell_map).exists():
        selected = {}
        if args.selected and Path(args.selected).exists():
            for c in json.loads(Path(args.selected).read_text(encoding="utf-8")).get("cells", []):
                selected[(c.get("metric_id"), c.get("period"))] = c
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        from build_workbook import sanitize_sheet_name
        for m in json.loads(Path(args.cell_map).read_text(encoding="utf-8")).get("cells", []):
            st = m.get("status")
            if st not in ("ndisclosed", "inaccessible", "pending"):
                continue
            c = selected.get((m.get("metric_id"), m.get("period")), {})
            base = {"sheet": sanitize_sheet_name(m["sheet"]), "row_id": m["row_id"], "periods": [m["period"]]}
            if st == "ndisclosed":
                checks = c.get("checks") or []
                entries.append(("coverage", {**base, "reason": "not_disclosed",
                                             "docs": [x["doc_id"] for x in checks if isinstance(x, dict) and x.get("doc_id")],
                                             "reviewers": [x["by"] for x in checks if isinstance(x, dict) and x.get("by")],
                                             "note": "from pipeline coverage"}))
            elif st == "inaccessible":
                doc = c.get("doc_id") or (c.get("source") or {}).get("doc_id")
                entries.append(("coverage", {**base, "reason": "inaccessible", "docs": [doc] if doc else [],
                                             "note": "from pipeline coverage"}))
            else:
                entries.append(("coverage", {**base, "reason": "pending",
                                             "note": c.get("reason") or "pending in pipeline coverage"}))
    return entries, agents


def check_docs(plan, docs, reason):
    if plan is None or not docs:
        return None
    missing = [d for d in docs if d not in plan]
    if missing:
        return f"documents not in the document plan: {missing}"
    if reason == "inaccessible":
        return None if any(plan[d].get("status") == "inaccessible" for d in docs) else \
            "inaccessible needs a plan document marked inaccessible"
    unrev = [d for d in docs if plan[d].get("status") != "reviewed"]
    return f"documents not reviewed in the plan: {unrev}" if unrev else None


def other_key(e, key):
    other = str(e.get("other_row", ""))
    return tuple(other.split(":", 1)) if ":" in other else (key[0], other)


def resolve_other(e, key, grid):
    return grid.any_rows.get(other_key(e, key))


def check_reason(grid, row, reason, e, docs, periods, level, plan):
    """Reason-specific validation; returns an error message or None."""
    if row["monthly"] and e.get("scope") in ("annual", "quarterly"):
        return "a monthly row takes scope 'all' or explicit month periods"
    if reason == "not_disclosed_any_period" and any(row["cells"].values()):
        return "not_disclosed_any_period is for a row with no values; this row has values"
    if reason in ("before_first_disclosure", "after_last_disclosure"):
        b = str(e["boundary"])
        by = year_of(b)
        if by is None:
            return f"boundary {b!r} is not a period label"
        before = reason == "before_first_disclosure"
        if b not in row["cells"]:
            return f"boundary {b!r} is not a period column of this row; it must be the first/last period the row shows"
        same = [x for x in row["cells"] if grid.kind(x) == grid.kind(b) and row["cells"][x]]
        edge = (same[0] if before else same[-1]) if same else None
        if row["cells"][b] and b != edge:
            return (f"boundary {b} is not the row's {'first' if before else 'last'} populated "
                    f"{grid.kind(b)} period ({edge})")
        for p in periods:
            if b in row["cells"] and grid.kind(p) == grid.kind(b):
                seq = [x for x in row["cells"] if grid.kind(x) == grid.kind(b)]
                ok = seq.index(p) < seq.index(b) if before else seq.index(p) > seq.index(b)
            else:
                py = year_of(p)
                ok = py is not None and (py < by if before else py > by)
            if not ok:
                return f"{p} is not {'before' if before else 'after'} boundary {b}"
        if b in row["cells"] and not row["cells"][b]:
            return f"boundary {b} is blank on this row; the boundary is the first/last period the row shows"
        cross = [p for p in periods if grid.kind(p) != (grid.kind(b) if b in grid.order else label_kind(b))]
        if cross:
            # e.g. a quarter-only row whose annual cells are called "before 1Q24": the quarterly
            # start says nothing about annual disclosure, so an annual-cadence document must be cited
            if b in grid.interim and grid.interim and b == grid.interim[0]:
                return f"boundary {b} is only the first quarterly column of the window; it cannot bound {cross[0]}"
            kinds = {label_kind(dp) for d in docs for dp in (doc_periods((plan or {}).get(d, {})) or [])}
            if plan is None or grid.kind(cross[0]) not in kinds:
                return f"{cross[0]} has a different cadence from boundary {b}; cite a {grid.kind(cross[0])} document"
        cc = e.get("comparative_checked")
        if cc is None:
            return (f"{reason} needs 'comparative_checked': the document at the boundary whose "
                    "comparative column was read")
        if cc is not None:
            if cc not in docs:
                return "comparative_checked must be one of the entry's docs"
            if plan is not None and cc in plan and doc_covers(grid, plan[cc], b) is False:
                return f"comparative_checked {cc!r} does not cover boundary {b}"
    if reason == "cadence_not_disclosed" and plan is not None:
        want = "interim" if e.get("scope") == "quarterly" else "annual"
        of_cadence = [d for d in set(docs) if any(label_kind(dp) == want for dp in (doc_periods(plan.get(d, {})) or []))]
        if len(of_cadence) < 2:
            return f"cadence_not_disclosed for the {want} cadence must cite 2 documents of that cadence"
    # in_other_row is proven cell by cell (the other row's value), so its
    # documents must cover every cell even when written at row level
    if reason in COVERS_PERIOD and (level == "cell" or reason == "in_other_row") \
            and plan is not None and docs:
        if all(not doc_periods(plan.get(d, {})) for d in docs):
            return "cited documents have no 'periods' in the plan, so their coverage of the cell cannot be checked"
        for p in periods:
            verdicts = [doc_covers(grid, plan[d], p) for d in docs if d in plan]
            if not any(v is True for v in verdicts):
                return f"none of the cited documents covers {p}"
    if reason == "in_other_row":
        other = resolve_other(e, (row["sheet"], row["row_id"]), grid)
        if other is None:
            return f"other_row {e.get('other_row')!r} is not a mapped row"
        if other.get("type", "input") != "input" and grid.evaluator is None:
            return "other_row is a formula row; run with --model so its computed values can be checked"
        oid = str(e["other_row"]).split(":")[-1]
        related = (bool(id_core(oid)) and id_core(oid) == id_core(row["row_id"])) or \
            (bool(norm_label(other["label"])) and norm_label(other["label"]) == norm_label(row["label"]))
        if not related and e.get("relation") not in RELATIONS:
            return f"other_row is not the same metric; give 'relation' as one of {sorted(RELATIONS)}"
        if not related and e.get("relation") == "same_metric_other_row" \
                and len(str(e.get("note", "")).strip()) < 15:
            return "other_row is a different row: add a 'note' saying how it holds this value"
        if e.get("relation") in ("derived", "ytd_as_filed") and row.get("mtype") in ("stock", "rate"):
            return (f"relation {e['relation']!r} derives a value from other periods; that is valid only "
                    "for additive flows, never balances, per-share figures, share counts or ratios")
    return None


def audit(grid, entries, plan):
    rows = {(r["sheet"], r["row_id"]): r for r in grid.rows}
    by_label = collections.defaultdict(list)
    for r in grid.rows:
        by_label[(r["sheet"], r["label"].strip())].append(r)
    invalid, stale, acks, warnings = [], [], set(), []
    cover = collections.defaultdict(list)   # cell -> [(source, level, reason, entry_no, entry, comparative_ok)]
    expanded = []
    for i, (src, e) in enumerate(entries):
        if not isinstance(e, dict):
            invalid.append(f"entry {i} ({src}): not an object")
            continue
        if isinstance(e.get("row_ids"), list):
            for rid in e["row_ids"]:
                expanded.append((i, src, {**{k: v for k, v in e.items() if k != "row_ids"}, "row_id": rid}))
        else:
            expanded.append((i, src, e))
    for i, src, e in expanded:
        where = f"entry {i} ({src} {e.get('sheet')}:{e.get('row_id') or e.get('label')})"
        # a pipeline-coverage claim the grid cannot place is reported, not treated as a bad
        # reasons file: the cell stays unresolved and blocks on its own
        sink = warnings if src == "coverage" else invalid
        if e.get("row_id") is not None:
            key = (e.get("sheet"), e["row_id"])
            if key not in rows:
                sink.append(f"{where}: no input row with that sheet/row_id in the saved workbook")
                continue
        elif e.get("label") is not None:
            hits = by_label.get((e.get("sheet"), str(e["label"]).strip()), [])
            if len(hits) != 1:
                sink.append(f"{where}: label matches {len(hits)} input rows; use row_id")
                continue
            key = (hits[0]["sheet"], hits[0]["row_id"])
        else:
            sink.append(f"{where}: needs row_id or label")
            continue
        row = rows[key]
        docs = as_list(e.get("docs"), where, "docs", sink)
        reviewers = as_list(e.get("reviewers"), where, "reviewers", sink)
        if docs is None or reviewers is None:
            continue
        bad = check_docs(plan, docs, e.get("reason"))
        if bad:
            sink.append(f"{where}: {bad}")
            continue
        if "distinct_from" in e:
            other = (key[0], e["distinct_from"])
            if other not in rows:
                sink.append(f"{where}: distinct_from {e['distinct_from']!r} is not an input row on {key[0]}")
            elif not e.get("note") or len(set(docs)) < 2:
                sink.append(f"{where}: distinct_from needs a note on how the series differ and 2 documents")
            else:
                acks.add(frozenset((key, other)))
            if "reason" not in e:
                continue
        reason = e.get("reason")
        if reason not in REASONS:
            sink.append(f"{where}: unknown reason {reason!r}; use one of {sorted(REASONS)}")
            continue
        min_docs, min_rev, extra = REASONS[reason]
        if reason == "not_disclosed_any_period" and str(src).startswith("agent:"):
            min_docs, min_rev = 1, 1   # an agent file is one reader; the row-level combine below needs two
        if len(set(docs)) < min_docs or len(set(reviewers)) < min_rev:
            sink.append(f"{where}: {reason} needs at least {min_docs} document(s) and {min_rev} reviewer(s)")
            continue
        if extra and not e.get(extra):
            sink.append(f"{where}: {reason} needs '{extra}'")
            continue
        if "periods" in e:
            periods = e["periods"] if isinstance(e["periods"], list) else None
            if periods is None or any(p not in row["cells"] for p in periods):
                sink.append(f"{where}: 'periods' must list period columns of this row")
                continue
            level = "cell"
        else:
            if reason in CELL_ONLY:
                sink.append(f"{where}: {reason} must list its periods explicitly")
                continue
            scope = e.get("scope", "all")
            if row["monthly"] and scope != "all":
                sink.append(f"{where}: a monthly row takes scope 'all' or explicit month periods")
                continue
            if scope not in ("annual", "quarterly", "all"):
                sink.append(f"{where}: scope must be annual, quarterly or all")
                continue
            if reason == "cadence_not_disclosed" and scope == "all":
                sink.append(f"{where}: cadence_not_disclosed needs scope annual or quarterly")
                continue
            seq = [p for p in (grid.annual if scope == "annual" else grid.interim if scope == "quarterly"
                               else list(row["cells"])) if p in row["cells"]]
            frm, to = e.get("from"), e.get("to")
            if (frm and frm not in seq) or (to and to not in seq):
                sink.append(f"{where}: from/to must be labels of the {scope} sequence")
                continue
            lo, hi = (seq.index(frm) if frm else 0), (seq.index(to) if to else len(seq) - 1)
            if lo > hi:
                sink.append(f"{where}: 'from' comes after 'to'")
                continue
            periods, level = seq[lo:hi + 1], "row"
        msg = check_reason(grid, row, reason, e, docs, periods, level, plan)
        if msg:
            sink.append(f"{where}: {msg}")
            continue
        comparative_ok = reason in ("before_first_disclosure", "after_last_disclosure") and bool(e.get("comparative_checked"))
        okey = other_key(e, key) if reason == "in_other_row" else None
        for p in periods:
            if row["cells"][p]:
                if level == "cell":
                    stale.append(f"{where}: {p} is populated; reason no longer needed")
                continue
            lv = level
            if reason == "in_other_row":
                if grid.computed(okey[0], okey[1], p) is None:
                    if level == "cell":
                        sink.append(f"{where}: other_row has no computed value at {p}")
                    continue
                lv = "cell"  # proven per cell: the other row holds (or computes) the value
            cover[key + (p,)].append((src, lv, reason, i, e, comparative_ok))
    return cover, invalid, stale, acks, warnings


def resolve_cells(grid, cover, flags, agents):
    """Status of every blank cell: (status, chosen cover item or None, flags)."""
    out = {}
    for r in grid.rows:
        for p, filled in r["cells"].items():
            if filled:
                continue
            k = (r["sheet"], r["row_id"], p)
            f = sorted(flags.get(k, ()))
            items = cover.get(k, [])
            if not items:
                out[k] = ("unexplained", None, f)
                continue
            pend = [x for x in items if x[2] == "pending"]
            if pend:
                out[k] = ("pending", pend[0], f)
                continue
            groups = [[x for x in items if x[1] == "cell" and x[0] in ("main", "coverage")],
                      [x for x in items if x[1] == "cell" and x[0].startswith("agent:")],
                      [x for x in items if x[1] == "row" and x[0] == "main"],
                      [x for x in items if x[1] == "row"]]
            group = next(g for g in groups if g)
            agent_cell = {x[2] for x in groups[1]}
            agent_row = {x[2] for x in groups[3] if x[0].startswith("agent:")}
            overridden = (group is groups[0] and agent_cell - {x[2] for x in group}
                          or group is groups[2] and agent_row - {x[2] for x in group}) and \
                not all(x[4].get("override_note") for x in group if x[0] == "main")
            if len({x[2] for x in group}) > 1 or overridden:
                out[k] = ("conflicting_reasons", group[0], f)
                continue
            chosen = group[0]
            reason = chosen[2]
            if reason == "not_disclosed_any_period":
                # whole-row "never disclosed": at least 2 documents and 2 readers across the entries
                # for this row, whether one host entry names both or each reader wrote its own file
                na = [x for x in items if x[2] == "not_disclosed_any_period"]
                na_docs = {d for x in na for d in (x[4].get("docs") or [])}
                na_revs = {rv for x in na for rv in (x[4].get("reviewers") or [])}
                if len(na_docs) < 2 or len(na_revs) < 2:
                    out[k] = ("needs_second_reader", chosen, f)
                    continue
            if reason == "not_disclosed":
                nd = [x for x in items if x[2] == "not_disclosed" and x[1] == "cell"]
                docs = {d for x in nd for d in (x[4].get("docs") or [])}
                proven, declared = set(), set()
                for x in nd:
                    for rv in x[4].get("reviewers") or []:
                        if x[0] != "main":
                            proven.add(rv)   # an agent's own file, or the pipeline coverage checks
                        elif any(y[0] == f"agent:{rv}" and y[2] == "not_disclosed" for y in items):
                            proven.add(rv)
                        elif not agents:
                            declared.add(rv)  # names typed in the host file, nothing to check them against
                if len(docs) < ND_MIN_DOCS or len(proven | declared) < ND_MIN_REVIEWERS:
                    out[k] = ("needs_second_reader", chosen, f)
                    continue
                if len(proven) < ND_MIN_REVIEWERS:
                    out[k] = ("not_disclosed_declared_reviewers", chosen, f)
                    continue
            status = "explained"
            for fl in f:
                ok = reason in FLAG_OK[fl]
                if fl == "INTERIOR_GAP" and reason == "no_item_this_period" and not r["statement_like"]:
                    ok = False  # a gap inside a KPI series is a not-disclosed question: two readers
                if fl == "Q4_GAP" and reason == "cadence_not_disclosed" and r["mtype"] == "rate" \
                        and not any(r["cells"].get(q) for q in grid.interim):
                    ok = True   # an annual-only ratio: the FY value is not a 4Q value
                if fl in CELL_FLAGS and chosen[1] != "cell":
                    ok = False
                if fl in EDGE_FLAGS and chosen[1] != "cell" and not chosen[5]:
                    ok = False
                if not ok:
                    status = "needs_cadence_evidence" if fl == "CADENCE" else "needs_cell_level_check"
                    break
            out[k] = (status, chosen, f)
    return out


def run(args):
    model = json.loads(Path(args.model).read_text(encoding="utf-8")) if args.model else None
    register = json.loads(Path(args.register).read_text(encoding="utf-8")) \
        if args.register and Path(args.register).exists() else None
    grid = Grid(args.workbook, model, register)
    plan = load_plan(args.plan)
    entries, agents = load_entries(args)
    flags = likely_miss_flags(grid)
    cover, invalid, stale, acks, warnings = audit(grid, entries, plan)
    splits = [s for s in split_rows(grid) if frozenset(((s[0], s[1]), (s[0], s[2]))) not in acks]
    cells = resolve_cells(grid, cover, flags, agents)
    counts = collections.Counter(st for st, _, _ in cells.values())
    by_reason = collections.Counter(ch[2] for st, ch, _ in cells.values() if st == "explained")
    grid_cells = sum(len(r["cells"]) for r in grid.rows)
    populated = sum(1 for r in grid.rows for v in r["cells"].values() if v)
    unresolved = sum(counts[s] for s in UNRESOLVED)
    if invalid:
        status, code = "fail", 1
    elif unresolved or splits:
        status, code = "blocked", 3
    elif by_reason.get("inaccessible") or any(counts[s] for s in LIMITED):
        status, code = "limited", 3
    else:
        status, code = "pass", 0
    flagged_total = collections.Counter(fl for fs in flags.values() for fl in fs)
    no_periods = sorted(d for d, doc in (plan or {}).items() if not doc_periods(doc))
    result = {
        "status": status, "workbook": str(grid.path), "workbook_sha256": grid.sha256,
        "mode": "model" if model else "workbook_only",
        "grid_cells": grid_cells, "populated": populated, "blank": grid_cells - populated,
        "explained": counts["explained"], "explained_by_reason": dict(sorted(by_reason.items())),
        **{s: counts[s] for s in UNRESOLVED}, "unresolved_total": unresolved,
        **{s: counts[s] for s in LIMITED},
        "likely_miss_flags": dict(sorted(flagged_total.items())),
        "split_rows_unacknowledged": [{"sheet": s, "row_a": a, "row_b": b, "label": l} for s, a, b, l in splits],
        "invalid_entries": invalid, "stale_entries": stale, "coverage_warnings": warnings,
        "reviewer_check": "agent files" if agents else "declared names only (no per-agent reason files)",
        "document_checks": "skipped: no document plan" if plan is None else
                           (f"partial: {len(no_periods)} plan documents have no 'periods'" if no_periods else "on"),
        "unrecognised_period_headers": sorted(grid.unrecognised_headers),
        "monthly_cells": sum(len(r["cells"]) for r in grid.rows if r["monthly"]),
        "numeric_fill": f"{populated}/{grid_cells}",
    }
    if args.out:
        Path(args.out).write_text(json.dumps(result, indent=1, ensure_ascii=False), encoding="utf-8")
    labels = {(r["sheet"], r["row_id"]): (r["label"], r["metric_id"], r.get("section", ""), r.get("wrow"))
              for r in grid.rows}
    if args.worklist:
        by_period = collections.defaultdict(list)
        for (sheet, rid, p), (st, ch, f) in cells.items():
            if st in UNRESOLVED or st in LIMITED:
                by_period[p].append({"sheet": sheet, "row_id": rid, "label": labels[(sheet, rid)][0],
                                     "metric_id": labels[(sheet, rid)][1], "status": st, "flags": f})
        ordered = {p: by_period[p] for p in sorted(by_period, key=lambda x: grid.order.get(x, 10 ** 6))}
        Path(args.worklist).write_text(json.dumps(
            {"note": "Unresolved blank cells grouped by period. Give each period's documents to one sweep agent; "
                     "it reads each document once against every listed row (research-and-verify.md section 5A).",
             "periods": ordered, "split_rows": result["split_rows_unacknowledged"]},
            indent=1, ensure_ascii=False), encoding="utf-8")
    if args.emit_sheet:
        Path(args.emit_sheet).write_text(json.dumps(audit_sheet(grid, cells, labels, result, plan), indent=1,
                                                    ensure_ascii=False), encoding="utf-8")
    return result, code


def compress(periods, order):
    idx = sorted(order.get(p, 10 ** 6) for p in periods)
    inv = {v: k for k, v in order.items()}
    out, run_ = [], []
    for i in idx + [None]:
        if run_ and i is not None and i == run_[-1] + 1:
            run_.append(i)
            continue
        if run_:
            out.append(inv.get(run_[0], "?") if len(run_) == 1 else f"{inv.get(run_[0], '?')}–{inv.get(run_[-1], '?')}")
        run_ = [i] if i is not None else []
    return "; ".join(out)


LABELS_SHEET = "_Model Labels"       # veryHidden sheet of the builder: full label of each row whose shown label is shorter


def full_labels(wb):
    """{(sheet, worksheet row): full label} of a saved workbook; empty for workbooks built before v1.8."""
    if LABELS_SHEET not in wb.sheetnames:
        return {}
    return {(s, r): t for s, r, t in wb[LABELS_SHEET].iter_rows(min_row=2, max_col=3, values_only=True)}


AUDIT_COLS = ["Sheet", "Row", "Empty periods", "Why", "Section", "Documents checked", "What the documents show"]
AUDIT_WIDTHS = [24, 58, 30, 42, 36, 46, 150]
# the summary at the top: the reasons a reader would check first stand beside the total
REASON_GROUPS = (("Least certain: not printed (searched twice), or the document could not be read",
                  ("not_disclosed", "not_disclosed_any_period", "inaccessible")),
                 ("Outside the years in which the company printed the line", ("before_first_disclosure", "after_last_disclosure", "not_applicable")),
                 ("Printed only once a year or only by quarter", ("cadence_not_disclosed",)),
                 ("No such line in that period, or the figure is on another row", ("no_item_this_period", "in_other_row")),
                 ("Still being checked, or left out at the analyst's request", ("pending", "user_excluded")))
WHY = {
    "not_disclosed": "Not printed for this period (searched twice)",
    "not_disclosed_any_period": "Not printed in any period (searched twice)",
    "cadence_not_disclosed": "Printed only once a year or only by quarter",
    "before_first_disclosure": "Before the company first printed it",
    "after_last_disclosure": "After the company last printed it",
    "not_applicable": "The item did not exist",
    "no_item_this_period": "The statement or note has no such line in this period",
    "in_other_row": "The figure stands on another row",
    "inaccessible": "The document could not be read",
    "pending": "Not yet checked",
    "user_excluded": "Left out at the analyst's request",
}


def _plain(note):
    """Notes in the reader's words: no script talk, no double full stop after U.S."""
    note = note.replace("Script search", "Text search").replace("script search", "text search")
    return re.sub(r"(?<!\.)\.\.(?!\.)", ".", note)


def person_names(reviewers):
    """Reviewers that are people: 'analyst' or 'person:<name>'. Every other name is an agent or a script."""
    return sorted({"the analyst" if str(r).strip().lower() == "analyst" else str(r).split(":", 1)[1].strip()
                   for r in reviewers if re.match(r"\s*(?:analyst\s*$|person:\s*\S)", str(r), re.I)})


def audit_sheet(grid, cells, labels, result, plan=None):
    """Table sheet for model.json: why each blank is blank, grouped by row, reason and evidence, in the reader's words.
    The row name links to the row; ids, reviewer names and flags stay in raw/grid_audit.json."""
    import doc_names
    known = doc_names.names({"documents": [{**d, "id": i} for i, d in (plan or {}).items()]})
    grouped, people, by_person = collections.defaultdict(list), set(), set()
    counts = collections.defaultdict(collections.Counter)
    where = {reason: i for i, (_t, reasons) in enumerate(REASON_GROUPS) for reason in reasons}
    for (sheet, rid, p), (st, ch, f) in cells.items():
        e = ch[4] if ch else {}
        reason = ch[2] if ch else ""
        key = (sheet, rid, st, reason, tuple(e.get("docs") or []), str(e.get("note", "")), str(e.get("other_row") or ""))
        grouped[key].append(p)
        counts[sheet][where.get(reason, len(REASON_GROUPS) - 1) if st == "explained" or st in LIMITED else len(REASON_GROUPS) - 1] += 1
        named = person_names(e.get("reviewers") or [])
        if named:
            people.update(named)
            by_person.add(key)
    checked = (f"{len(by_person):,} of the {len(grouped):,} lines were checked by a person ({', '.join(sorted(people))}); the others by "
               "automated readings only" if people else "no person has checked these lines")
    left = result["unresolved_total"]
    order = list(dict.fromkeys(r["sheet"] for r in grid.rows))
    order += [s for s in counts if s not in order]
    used = [i for i in range(len(REASON_GROUPS)) if i < len(REASON_GROUPS) - 1 or any(c[i] for c in counts.values())]
    table = [[{"text": "Empty cells by sheet and reason", "row": "band"}],
             [{"text": "Sheet", "row": "head", "wrap": True}, {"text": "All empty cells", "num": True, "wrap": True}]
             + [{"text": REASON_GROUPS[i][0], "num": True, "wrap": True} for i in used]]
    listed = [s for s in order if counts.get(s)]
    for s in listed:
        table.append([{"text": s, "rule": "hair", "url": f"#'{s}'!A1"}, {"value": sum(counts[s].values()), "fmt": "num", "style": "plain"}]
                     + [{"value": counts[s][i], "fmt": "num", "style": "warn_number" if i == 0 and counts[s][i] else "plain"} for i in used])
    if listed:
        a, z = 6, 5 + len(listed)            # worksheet rows of the sheets (the table starts in row 4)
        table.append([{"text": "All sheets", "row": "key"}]
                     + [{"value": f"=SUM({chr(66 + k)}{a}:{chr(66 + k)}{z})", "fmt": "num"} for k in range(len(used) + 1)])
    table += [[], [{"text": "Every empty cell", "row": "band"},
                   {"text": 'Click a row name to open the row. "Searched twice" means two separate automated readings of the documents; '
                            + checked + "."}],
              [{"text": h, "row": "head" if i == 0 else None} for i, h in enumerate(AUDIT_COLS)]]
    filter_row = 3 + len(table)

    def info(k):
        return labels.get(k[:2], (k[1], None, "", None))

    before = None
    for key in sorted(grouped, key=lambda k: (k[2] == "explained", order.index(k[0]), info(k)[3] or 0, info(k)[0], k[3])):
        sheet, rid, st, reason, docs, note, other = key
        label, _mid, section, wrow = info(key)
        why = WHY.get(reason, "") if st == "explained" else "Still being checked"
        if reason == "in_other_row" and other:
            o = other.split(":")[-1]
            home = other.split(":")[0] if ":" in other else sheet
            why += f": {labels.get((home, o), (o,))[0]}" if (home, o) in labels else ""
        table.append([{"text": sheet, "rule": "hair" if sheet == before else "memo", "bold": sheet != before},
                      {"text": label, **({"url": f"#'{sheet}'!A{wrow}"} if wrow else {})},
                      {"text": compress(grouped[key], grid.order), "style": "small"}, {"text": why, "style": "small"},
                      {"text": re.sub(r"^\d+\.\s*", "", section or ""), "style": "memo"},
                      {"text": ", ".join(dict.fromkeys(doc_names.words(d, known) for d in docs)), "style": "memo"},
                      {"text": _plain(note), "style": "memo"}])
        before = sheet
    units = (f"The model grid has {result['grid_cells']:,} input cells (rows times periods). {result['populated']:,} hold a figure. "
             f"{result['explained']:,} are empty for a reason given below." + (f" {left:,} are still being checked." if left else ""))
    return {"name": "Blank Cell Audit", "kind": "table", "col_widths": list(AUDIT_WIDTHS), "table": table, "filter_row": filter_row,
            "units": units, "stats": {"empty": sum(sum(c.values()) for c in counts.values()), "open": left,
                                      "least_certain": sum(c[0] for c in counts.values())}}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("workbook", type=Path)
    ap.add_argument("--model", type=Path)
    ap.add_argument("--register", type=Path)
    ap.add_argument("--reasons", type=Path)
    ap.add_argument("--reasons-dir", type=Path)
    ap.add_argument("--plan", type=Path)
    ap.add_argument("--cell-map", type=Path)
    ap.add_argument("--selected", type=Path)
    ap.add_argument("--out", type=Path)
    ap.add_argument("--worklist", type=Path)
    ap.add_argument("--emit-sheet", type=Path)
    args = ap.parse_args(argv)
    try:
        result, code = run(args)
    except Exception as exc:  # unreadable or malformed input is never a pass
        print(json.dumps({"status": "error", "error": f"{type(exc).__name__}: {exc}"}))
        return 2
    keys = ("status", "mode", "grid_cells", "populated", "blank", "explained", "unresolved_total") + UNRESOLVED
    summary = {k: result[k] for k in keys}
    summary["likely_miss_flags"] = result["likely_miss_flags"]
    summary["split_rows_unacknowledged"] = len(result["split_rows_unacknowledged"])
    summary["invalid_entries"] = result["invalid_entries"][:20]
    print(json.dumps(summary, ensure_ascii=False))
    return code


if __name__ == "__main__":
    sys.exit(main())
