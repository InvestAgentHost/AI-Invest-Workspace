#!/usr/bin/env python3
"""
Verify a model.json + built workbook before delivery.

Usage:
    python3 verify_model.py model.json output.xlsx

Two layers:
 1. NUMERIC — re-evaluates every formula row (subtotal / calc / growth_yoy /
    link / check) in pure Python from the JSON input values, then reports any
    'check' row whose absolute value exceeds 0.5 (half a million at $mm units)
    in any populated period. This proves the tie-outs BEFORE anyone opens
    Excel, since openpyxl cannot compute formulas.
 2. STRUCTURAL — opens the .xlsx and confirms: every sheet exists, the period
    header row matches annual + scrap + quarterly layout, inputs are numbers
    (not formulas), subtotals are formulas (not hardcodes), gridlines hidden,
    panes frozen.

Exit code 0 = all pass. Prints one PASS/FAIL line per check.
"""
import json
import ast
import math
import re
import sys

from openpyxl import load_workbook
from openpyxl.utils import get_column_letter
from build_workbook import (validate_row_options, period_expression,
                            resolve_definition_changes, crossing_indexes,
                            direct_definition_owner, lookback_crossing,
                            growth_value, growth_log_value, check_tolerance)

TOKEN_RE = re.compile(r"\{([A-Za-z0-9_]+:)?([A-Za-z0-9_]+)(@-\d+)?\}")
DATA_START_COL = 3
HDR_LABEL_ROW = 3

failures = []


def report(ok, msg):
    print(("PASS: " if ok else "FAIL: ") + msg)
    if not ok:
        failures.append(msg)


def span_covers(spec, label, annual_order, q_order):
    """Period-applicability spans with SEPARATE annual and interim sides.

    Worksheet column position (annual columns left, interim columns right)
    is NOT reporting-period order, so a single combined-order span cannot
    express "FY2024 and earlier, including 2024 quarters". Semantics —
    must match Layout.spec_in_span in build_workbook.py exactly:
      min_label / max_label — bound the ANNUAL columns; annual labels only.
      min_q / max_q         — bound the INTERIM columns; interim labels only.
    Interim columns with no min_q/max_q: included when the spec has no
    max_label (open-ended disclosure), EXCLUDED when max_label is present
    (annual-only notes; an era closed before the interim window).
    """
    if "applicable_periods" in spec and label not in spec["applicable_periods"]:
        return False
    mn, mx = spec.get("min_label"), spec.get("max_label")
    mnq, mxq = spec.get("min_q"), spec.get("max_q")
    for b, name in ((mn, "min_label"), (mx, "max_label")):
        if b is not None and b not in annual_order:
            raise ValueError(
                f"{name}={b!r} is not an annual label — annual spans take "
                f"annual labels; use min_q/max_q for interim bounds")
    for b, name in ((mnq, "min_q"), (mxq, "max_q")):
        if b is not None and b not in q_order:
            raise ValueError(f"{name}={b!r} is not an interim label")
    if label in annual_order:
        o = annual_order[label]
        if mn is not None and o < annual_order[mn]:
            return False
        if mx is not None and o > annual_order[mx]:
            return False
        return True
    o = q_order[label]
    if mnq is not None or mxq is not None:
        if mnq is not None and o < q_order[mnq]:
            return False
        if mxq is not None and o > q_order[mxq]:
            return False
        return True
    return mx is None


def displays_of(sheet):
    """Mirror of build_workbook.sheet_displays (independent
    implementation, same semantics). Identity is
    POSITION-INDEPENDENT — a block's classification never depends on
    where it sits, so assembly_order_checks can validate position
    honestly. Notes sheets (`"notes": true`, or the documented
    BS-Detail short "BSD") classify every block "schedule"; monthly
    blocks are always schedules; elsewhere an open filed block is
    the face and a closed filed block is an "era" when the sheet
    also carries a face, "schedule" when it does not."""
    notes_sheet = bool(sheet.get("notes")) or sheet.get("short") == "BSD"
    disp = []
    for b in sheet.get("blocks", []):
        d = b.get("display")
        if d is None:
            if b.get("months"):
                d = "schedule"
            elif notes_sheet or b.get("role", "filed") != "filed":
                d = "schedule"
            else:
                span = b.get("periods") or {}
                closed = (span.get("max_label") is not None
                          or span.get("max_q") is not None)
                d = "closed" if closed else "statement"
        disp.append(d)
    has_face = any(x == "statement" for x in disp)
    return [("era" if has_face else "schedule") if x == "closed" else x
            for x in disp]


def assembly_order_checks(model):
    """The primary statement must stay continuous and uninterrupted:
    on every statement sheet, block display ranks must be
    non-decreasing — statement (face) blocks first, then era blocks,
    then supporting schedules. Note-detail tables, non-GAAP bridges,
    and KPI collections never sit midway through the statement."""
    rank = {"statement": 0, "era": 1, "schedule": 2}
    for sheet in model["sheets"]:
        if sheet.get("kind") != "statement":
            continue
        disp = displays_of(sheet)
        rr = [rank[x] for x in disp]
        ok = all(a <= b for a, b in zip(rr, rr[1:]))
        report(ok,
               f'{sheet["name"]}: assembly order (statement -> eras -> '
               "supporting schedules"
               + ("" if ok else f") — got {disp}; move the interrupting "
                  "block below the primary statement") + (")" if ok
                                                          else ""))


class Evaluator:
    """Resolve every statement row to a {period_label: float|None} map."""

    def __init__(self, model):
        self.model = model
        p = model["periods"]
        self.annual = [x["label"] for x in p.get("annual", [])]
        self.quarterly = [x["label"] for x in p.get("quarterly", [])]
        self.interim_n = int(p.get("interim_per_year", 4))
        self.labels = self.annual + self.quarterly
        self.order = {lbl: i for i, lbl in enumerate(self.labels)}
        self.annual_order = {lbl: i for i, lbl in enumerate(self.annual)}
        self.q_order = {lbl: i for i, lbl in enumerate(self.quarterly)}
        self.rows = {}      # (short, id) -> row dict
        self.cache = {}     # (short, id, label) -> value
        self.short_of = {}
        for sheet in model["sheets"]:
            if sheet.get("kind") != "statement":
                continue
            for block in sheet.get("blocks", []):
                for row in block.get("rows", []):
                    validate_row_options(row, block.get("months") or self.labels)
                    if row.get("id"):
                        self.rows[(sheet["short"], row["id"])] = row

    def in_span(self, row, label):
        return span_covers(row, label, self.annual_order, self.q_order)

    def value(self, short, rid, label, stack=()):
        key = (short, rid, label)
        if key in self.cache:
            return self.cache[key]
        if key in stack:
            raise ValueError(f"circular reference at {short}:{rid}")
        if (short, rid) not in self.rows:
            raise ValueError(f"unknown row {short}:{rid}")
        row = self.rows[(short, rid)]
        if not self.in_span(row, label):
            self.cache[key] = None
            return None
        kind = row.get("type", "input")
        stack = stack + (key,)
        v = None
        if kind == "input" and label in (row.get("period_expr") or {}):
            expr = row["period_expr"][label]
            crossing = expr and not str((row.get("basis_override") or {}).get(label, "")).strip() \
                and lookback_crossing(self.rows, short, expr, label, self.annual, self.quarterly)
            v = self.eval_expr(expr, short, label, stack, "strict") if expr and not crossing else None
        elif kind == "input":
            v = row.get("values", {}).get(label)
            if not isinstance(v, (int, float)) or isinstance(v, bool):
                v = None  # ranges/bounds remain display text, never precise operands
        elif kind == "subtotal":
            vals = [self.value(short, k, label, stack)
                    for k in row.get("children", [])]
            nums = [x for x in vals if x is not None]
            v = sum(nums) if nums else None
        elif kind == "link":
            tgt = row.get("period_ref", {}).get(label, row.get("ref"))
            if tgt is None and label in row.get("period_ref", {}):
                self.cache[key] = None
                return None
            if not tgt:
                raise ValueError(f"link {short}:{rid} missing ref at {label}")
            s, r = tgt.split(":") if ":" in tgt else (short, tgt)
            v = self.value(s, r, label, stack)
        elif kind == "monthly_rollup":
            src = self.rows.get((short, row.get("of")))
            ms = (row.get("map") or {}).get(label)
            if src is not None and ms:
                vals = [src.get("values", {}).get(m) for m in ms]
                # ranges/approximations stay text: never precise operands
                vals = [x if isinstance(x, (int, float)) and not isinstance(x, bool) else None
                        for x in vals]
                if row.get("agg", "sum") == "eom":
                    v = vals[-1]  # period-end observation
                elif all(x is not None for x in vals):
                    v = sum(vals)  # additive flow: complete months only
        elif kind == "growth_yoy":
            seq = self.annual if label in self.annual else self.quarterly
            back = 1 if label in self.annual else self.interim_n
            i = seq.index(label)
            source = self.rows.get((short, row.get("of")), {})
            comparable = all(spec.get("comparable_prev", {}).get(label) is not False
                             for spec in (source, row))
            if i >= back and comparable:
                cur = self.value(short, row["of"], label, stack)
                prev = self.value(short, row["of"], seq[i - back], stack)
                # a comparison across a definition change uses the
                # first-reported value (both periods on the earlier
                # definition) or is not meaningful
                oshort, _o, changes = resolve_definition_changes(self.rows, short, source)
                ao = {l: k for k, l in enumerate(self.annual)}
                qo = {l: k for k, l in enumerate(self.quarterly)}
                cross = crossing_indexes(changes, label, seq[i - back], ao, qo)
                if cross:
                    ch = changes[cross[0]]
                    direct = direct_definition_owner(self.rows, short, source)
                    mrow = (self.rows.get((oshort, ch.get("old_basis_row")))
                            if len(cross) == 1 and direct is not None
                            and direct[1] is _o else None)
                    cur = (mrow.get("values") or {}).get(label) if mrow else None
                    if isinstance(cur, bool) or not isinstance(cur, (int, float)):
                        cur = None
                if row.get("mode") == "log":
                    gates = []
                    for t in row.get("gate") or []:
                        gs, gid = t.split(":") if ":" in t else (short, t)
                        gates += [self.value(gs, gid, label, stack), self.value(gs, gid, seq[i - back], stack)]
                    v = growth_log_value(cur, prev, bool(row.get("negate")), gates)
                else:
                    v = growth_value(cur, prev)
        elif kind in ("calc", "check"):
            expr = period_expression(row, label, self.quarterly)
            if expr is None and label in row.get("period_expr", {}):
                self.cache[key] = None
                return None
            if not expr:
                raise ValueError(f"{short}:{rid} missing expr at {label}")
            if not str((row.get("basis_override") or {}).get(label, "")).strip() and lookback_crossing(
                    self.rows, short, expr, label, self.annual, self.quarterly):
                v = None   # compares two definitions: "n.m." / not tested
            else:
                bases = []
                for t in row.get("positive") or []:
                    ps, pid = t.split(":") if ":" in t else (short, t)
                    bases.append(self.value(ps, pid, label, stack))
                if any(b is not None and b <= 0 for b in bases):
                    v = None   # a ratio over a zero or negative base: "n.m."
                else:
                    v = self.eval_expr(expr, short, label, stack, row.get("missing_policy", "zero"))
        if v is not None and not math.isfinite(v):
            raise ValueError(f"non-finite value at {short}:{rid} {label}")
        self.cache[key] = v
        return v

    def eval_expr(self, expr, short, label, stack, missing_policy="zero"):
        seq = self.annual if label in self.annual else self.quarterly
        idx = seq.index(label)
        resolved = []          # track token values; None -> 0.0 (Excel blank)

        def sub(m):
            s = m.group(1).rstrip(":") if m.group(1) else short
            rid = m.group(2)
            off = int(m.group(3)[2:]) if m.group(3) else 0
            lbl = label
            if off:
                if idx - off < 0:
                    resolved.append(None)
                    return "None"
                lbl = seq[idx - off]
            val = self.value(s, rid, lbl, stack)
            resolved.append(val)
            # Excel treats blank cells as 0 in arithmetic; mirror that so the
            # python re-computation matches what the sheet will show.
            return "0.0" if val is None else repr(float(val))

        py = TOKEN_RE.sub(sub, expr)
        if "None" in py:       # @-offset ran off the block edge
            return None
        if resolved and all(v is None for v in resolved):
            return None        # entirely-empty column: treat as not populated
        if missing_policy == "strict" and any(v is None for v in resolved):
            return None
        tree = ast.parse(py, mode="eval")
        allowed = (ast.Expression, ast.BinOp, ast.UnaryOp, ast.Constant,
                   ast.Add, ast.Sub, ast.Mult, ast.Div,
                   ast.UAdd, ast.USub)
        if any(not isinstance(node, allowed) for node in ast.walk(tree)):
            raise ValueError("expressions support numeric arithmetic only")
        # Do not turn arithmetic errors into unavailable results: ordinary
        # formula errors must fail numeric verification before engine QA.
        return eval(compile(tree, "<model-expression>", "eval"), {"__builtins__": {}}, {})


def span_consistency_checks(model):
    """Same rule as the builder's validate_value_spans, independently
    re-implemented: a value outside its row's (or its filed block's)
    period span is a contradiction and must FAIL — never be silently
    dropped, never let a period default to the latest era. Interim
    boundaries (min_q/max_q) come from the source disclosures, never
    from the annual bound."""
    p = model["periods"]
    annual_order = {x["label"]: i
                    for i, x in enumerate(p.get("annual", []))}
    q_order = {x["label"]: i
               for i, x in enumerate(p.get("quarterly", []))}
    grid = set(annual_order) | set(q_order)
    bad = []
    for sheet in model["sheets"]:
        if sheet.get("kind") != "statement":
            continue
        for block in sheet.get("blocks", []):
            months = block.get("months")
            if months:
                for row in block.get("rows", []):
                    name = f'{sheet["short"]}:' \
                           f'{row.get("id") or row.get("label", "?")}'
                    if row.get("type", "input") not in ("input", "label",
                                                        "spacer"):
                        bad.append(f"{name}: monthly blocks hold input "
                                   "rows only")
                    for lbl in (row.get("values") or {}):
                        if lbl not in months:
                            bad.append(f"{name} value keyed {lbl!r} not "
                                       "in the block's months list")
                continue
            bspan = block.get("periods")
            filed = block.get("role", "filed") == "filed"
            for row in block.get("rows", []):
                if row.get("type") == "monthly_rollup":
                    name = f'{sheet["short"]}:' \
                           f'{row.get("id") or row.get("label", "?")}'
                    for k in (row.get("map") or {}):
                        if k not in grid:
                            bad.append(f"{name}: monthly_rollup map "
                                       f"destination {k!r} is not on "
                                       "the fiscal grid")
                if row.get("type", "input") != "input":
                    continue
                name = f'{sheet["short"]}:' \
                       f'{row.get("id") or row.get("label", "?")}'
                for lbl in (row.get("values") or {}):
                    if lbl not in grid:
                        bad.append(f"{name} value keyed {lbl!r} cannot "
                                   "be rendered on the period grid — "
                                   "never silently discarded; use a "
                                   "monthly block or fix the label")
                        continue
                    if not span_covers(row, lbl, annual_order, q_order):
                        bad.append(f"{name} value at {lbl} outside the "
                                   "row's own span")
                    elif (filed and bspan
                          and row.get("role") != "analysis"
                          and not row.get("continuous")
                          and not span_covers(bspan, lbl, annual_order,
                                              q_order)):
                        bad.append(f"{name} value at {lbl} outside its "
                                   "filed block's 'periods' span")
    report(not bad,
           "no values outside their period spans (a missing min_q/max_q "
           "must be fixed from the source disclosures, never dropped)"
           + ("" if not bad else ": " + "; ".join(bad[:8])))


def window_and_coverage_checks(model):
    """Catch silently-narrowed scope: missing years, hollow period columns."""
    p = model["periods"]
    req = model.get("company", {}).get("requested_annual_years")
    if req:
        got = len(p.get("annual", []))
        report(got == int(req),
               f"annual window: {got} years present vs {req} requested")
    annual_labels = [x["label"] for x in p.get("annual", [])]
    q_labels = [x["label"] for x in p.get("quarterly", [])]
    labels = annual_labels + q_labels
    annual_order = {lbl: i for i, lbl in enumerate(annual_labels)}
    q_order = {lbl: i for i, lbl in enumerate(q_labels)}

    def in_span(row, label):
        return span_covers(row, label, annual_order, q_order)

    for sheet in model["sheets"]:
        if sheet.get("kind") != "statement":
            continue
        got = {L: 0 for L in labels}      # inputs populated at L
        exp = {L: 0 for L in labels}      # inputs in-span at L that hold >=1 value anywhere
        for block in sheet.get("blocks", []):
            if block.get("months"):
                continue  # monthly blocks live on their own month grid
            for row in block.get("rows", []):
                if row.get("type", "input") != "input":
                    continue
                vals = row.get("values") or {}
                if not vals:
                    continue
                for L in labels:
                    if in_span(row, L):
                        exp[L] += 1
                        if vals.get(L) is not None:
                            got[L] += 1
        hollow = [L for L in labels
                  if exp[L] > 0 and 0 < got[L] and got[L] / exp[L] < 0.5]
        empty = [L for L in labels if exp[L] > 0 and got[L] == 0]
        report(not hollow,
               f'{sheet["name"]}: period columns with <50% of in-span input coverage: '
               + (", ".join(hollow) if hollow else "none"))
        if empty:
            print(f'NOTE: {sheet["name"]}: no inputs at all in {", ".join(empty)} '
                  f"(fine for KPI-only sheets, a red flag for statements)")


def numeric_checks(model):
    ev = Evaluator(model)
    n_checks = 0
    for sheet in model["sheets"]:
        if sheet.get("kind") != "statement":
            continue
        for block in sheet.get("blocks", []):
            for row in block.get("rows", []):
                if (row.get("type", "input") in ("label", "spacer") or not row.get("id")
                        or (row.get("type", "input") == "input" and not row.get("period_expr"))):
                    continue
                computed, errors, unavailable = {}, [], []
                for label in ev.labels:
                    if not ev.in_span(row, label):
                        continue
                    try:
                        value = ev.value(sheet["short"], row["id"], label)
                        if value is None:
                            unavailable.append(label)
                        else:
                            computed[label] = value
                    except (ValueError, ArithmeticError, TypeError, SyntaxError) as error:
                        errors.append(f"{label}: {type(error).__name__}: {error}")
                report(not errors, f'formula {sheet["short"]}:{row["id"]}: '
                       + ("; ".join(errors) if errors else f"{len(computed)} evaluated, {len(unavailable)} unavailable"))
                if row.get("type") != "check":
                    continue
                if row.get("expect_nonzero"):
                    print(f'INFO: expected-non-zero check "{row.get("label")}" '
                          f'on {sheet["name"]} — styled amber, not enforced')
                    continue
                n_checks += 1
                tol = check_tolerance(row)
                bad = [f"{label}={v:,.4g}" for label, v in computed.items() if abs(v) > tol]
                # a check that must run wherever the row it tests has a value: an
                # unavailable period there is a FAILURE, never a silent pass
                req = row.get("required_where")
                if req:
                    rs, rr = req.split(":") if ":" in req else (sheet["short"], req)
                    report((rs, rr) in ev.rows, f'check "{row["label"]}" on {sheet["name"]}: required_where '
                           f'{req} is a row of the model')
                    gaps = [label for label in unavailable
                            if (rs, rr) in ev.rows and ev.value(rs, rr, label) is not None]
                    report(not gaps, f'check "{row["label"]}" on {sheet["name"]}: must run wherever '
                           f'{req} has a value; not evaluated in {", ".join(gaps)} (a value it needs is '
                           f'missing: fill it, or limit the row\'s span to the periods it exists)' if gaps else
                           f'check "{row["label"]}" on {sheet["name"]}: runs in every period where {req} has a value')
                report(bool(computed) and not bad and not errors,
                       f'check "{row["label"]}" on {sheet["name"]}: '
                       + (f"{len(computed)} evaluated periods tie; {len(unavailable)} unavailable (not checked)"
                          if computed and not bad else "OFF or UNVERIFIED: " + (", ".join(bad) or "no numeric result")))
    report(n_checks > 0, f"model defines {n_checks} tie-out check row(s)")
    return ev


def quarter_annual_checks(model, ev):
    """Quarterly-to-annual reconciliation for additive flows: on rows
    marked "measurement_type": "flow" (assemble copies it from the
    register) and not "period_basis": "ytd", the quarters of a fiscal
    year must sum to that year's value within rounding (4 x the row's
    check tolerance) whenever every quarter and the year are present and
    all sit on the same definition. A real difference needs a reason in
    "q_to_fy_exempt": {FY label: text} — a vintage alone is no reason."""
    from grid_audit import year_of, interim_no
    from build_workbook import old_basis_indexes
    ao = {l: k for k, l in enumerate(ev.annual)}
    qo = {l: k for k, l in enumerate(ev.quarterly)}
    q_by_year = {}
    for q in ev.quarterly:
        q_by_year.setdefault(year_of(q), {})[interim_no(q)] = q
    for sheet in model["sheets"]:
        if sheet.get("kind") != "statement":
            continue
        short = sheet["short"]
        for block in sheet.get("blocks", []):
            if block.get("months"):
                continue
            for row in block.get("rows", []):
                if (row.get("type", "input") != "input" or row.get("measurement_type") != "flow"
                        or row.get("period_basis") == "ytd" or not row.get("id")):
                    continue
                _o, _r, changes = resolve_definition_changes(ev.rows, short, row)
                tol = 4 * check_tolerance({"fmt": row.get("fmt", "num")})
                tested, bad = 0, []
                for fy in ev.annual:
                    qs = q_by_year.get(year_of(fy), {})
                    labels = [qs.get(k) for k in range(1, ev.interim_n + 1)]
                    if not all(labels):
                        continue
                    try:
                        fv = ev.value(short, row["id"], fy)
                        qv = [ev.value(short, row["id"], q) for q in labels]
                    except (ValueError, ArithmeticError, TypeError):
                        continue
                    if fv is None or any(v is None for v in qv):
                        continue
                    bases = {tuple(old_basis_indexes(changes, p, ao, qo)) for p in [fy] + labels}
                    if len(bases) > 1:
                        continue   # different definitions: not comparable
                    tested += 1
                    diff = sum(qv) - fv
                    if abs(diff) > tol and not str((row.get("q_to_fy_exempt") or {}).get(fy, "")).strip():
                        bad.append(f"{fy}: quarters {sum(qv):,.2f} vs year {fv:,.2f}")
                if tested:
                    report(not bad, f'quarters-to-year {short}:{row["id"]}: '
                           + ("; ".join(bad) + " — fix the data or record q_to_fy_exempt with the reason"
                              if bad else f"{tested} fiscal year(s) reconcile"))


def caption_gaps(block):
    """Gaps drawn above the captions of a section: one where a caption follows a row that is neither a caption nor a spacer."""
    n, after_figures = 0, False
    for row in block.get("rows", []):
        caption = row.get("type") == "label" and row.get("style", "category") == "category"
        n += caption and after_figures
        after_figures = not caption and row.get("type") != "spacer"
    return n


def structural_checks(model, xlsx_path):
    wb = load_workbook(xlsx_path)
    p = model["periods"]
    scrap_n = int(p.get("scrap_cols", 5))
    expected_hdr = ([x["label"] for x in p.get("annual", [])]
                    + [None] * scrap_n   # scratch columns: empty grey
                    + [x["label"] for x in p.get("quarterly", [])])
    for sheet in model["sheets"]:
        name = re.sub(r"[\[\]:*?/\\]", "-", sheet["name"])[:31]
        report(name in wb.sheetnames, f'sheet "{name}" exists')
        if name not in wb.sheetnames:
            continue
        ws = wb[name]
        if sheet.get("kind") != "statement":
            continue
        got = [ws.cell(row=HDR_LABEL_ROW, column=DATA_START_COL + i).value
               for i in range(len(expected_hdr))]
        report(got == expected_hdr,
               f'{name}: period header = annual + {scrap_n} scrap + quarterly'
               + ("" if got == expected_hdr else f" (got {got})"))
        report(not ws.sheet_view.showGridLines, f"{name}: gridlines hidden")
        report(bool(ws.freeze_panes), f"{name}: panes frozen")
        # inputs must be numbers, subtotals must be formulas
        a_labels = [x["label"] for x in p.get("annual", [])]
        i_labels = [x["label"] for x in p.get("quarterly", [])]
        a_order = {lbl: i for i, lbl in enumerate(a_labels)}
        i_order = {lbl: i for i, lbl in enumerate(i_labels)}

        def in_span(row, label):
            return span_covers(row, label, a_order, i_order)

        # mirror build_workbook's sheet plan (independent
        # implementation, same semantics): a contents index at the top
        # (a gap, the links in three columns, a gap), then every block
        # as one numbered section — a title-band row, its rows with a
        # gap above each caption that follows figures, and a blank row
        # after
        blocks = sheet.get("blocks", [])
        r = 6 + ((2 + (len(blocks) + 2) // 3) if sheet.get("contents") and blocks else 0)
        seen_input = seen_sub = ok_input = ok_sub = 0
        for block in blocks:
            r += 1  # section title band
            if block.get("months"):
                # month-header row + rows on the month grid: skip the
                # grid-cell content checks, keep the row arithmetic
                r += 1 + len(block.get("rows", [])) + 1 + caption_gaps(block)
                continue
            after_figures = False
            for row in block.get("rows", []):
                caption = row.get("type") == "label" and row.get("style", "category") == "category"
                r += caption and after_figures
                after_figures = not caption and row.get("type") != "spacer"
                first_label = (p.get("annual") or p.get("quarterly"))[0]["label"]
                cell = ws.cell(row=r, column=DATA_START_COL)
                if row.get("type", "input") == "input" and \
                        in_span(row, first_label) and \
                        row.get("values", {}).get(first_label) is not None:
                    seen_input += 1
                    expected = row["values"][first_label]
                    if isinstance(expected, str):
                        ok_input += cell.value == expected and not expected.startswith("=")
                    else:
                        ok_input += isinstance(cell.value, (int, float)) and not isinstance(cell.value, bool)
                if row.get("type") == "subtotal" and in_span(row, first_label):
                    seen_sub += 1
                    ok_sub += (isinstance(cell.value, str)
                               and cell.value.startswith("="))
                r += 1
            r += 1
        if seen_input:
            report(ok_input == seen_input,
                   f"{name}: {ok_input}/{seen_input} first-column inputs retain their declared numeric or text values")
        if seen_sub:
            report(ok_sub == seen_sub,
                   f"{name}: {ok_sub}/{seen_sub} subtotals are live formulas")


def main():
    if len(sys.argv) != 3:
        print(__doc__)
        sys.exit(1)
    with open(sys.argv[1]) as f:
        model = json.load(f)
    span_consistency_checks(model)
    assembly_order_checks(model)
    window_and_coverage_checks(model)
    ev = numeric_checks(model)
    quarter_annual_checks(model, ev)
    structural_checks(model, sys.argv[2])
    print()
    if failures:
        print(f"{len(failures)} FAILURE(S) — fix the model.json (or the source data) and rebuild.")
        sys.exit(2)
    print("All verification checks passed.")


if __name__ == "__main__":
    main()
