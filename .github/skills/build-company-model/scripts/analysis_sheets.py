#!/usr/bin/env python3
"""
analysis_sheets.py - formula-only analysis sheets on the model's own period grid (build-company-model v1.2).

From WORKSPACE/raw/analysis_spec.json (written by the host for each company) this adds up to four
statement-kind sheets to a model.json / layout.json, every cell a live formula over rows the model
already holds, on the same 11-year annual + quarterly window:

  Revenue Model   where one unit of currency (€1, $1) of revenue goes through the income statement, the cash-flow statement and
                  the balance sheet; the recurring share of revenue (company's own split)
  Cost Structure  every cost line as % of revenue, its growth, and growth minus revenue growth
  Unit Economics  revenue, AVERAGE cost (each cost line / units — never "the cost of one unit"),
                  operating profit and cash profit per unit           (only when a unit KPI is given)
  Algorithm       past EPS growth split into volume, price/mix, margin, non-operating, tax and share
                  count, in log points that add up exactly

These sheets hold no inputs: nothing new is sourced, the grid audit has nothing to audit, and the
builder, verify_model and workbook_check check every formula like any other calc row. Definition
changes flow through: link rows inherit the target's changes and calc rows carry `same_basis_as`, so
earlier-definition periods are shaded and growth/look-back cells across a change show "n.m.".

  python3 analysis_sheets.py apply MODEL_OR_LAYOUT.json SPEC.json [--out OUT.json]
  python3 analysis_sheets.py validate MODEL_OR_LAYOUT.json SPEC.json

model_pipeline.py assemble applies it automatically when WORKSPACE/raw/analysis_spec.json exists.

SPEC (row references are "SHORT:row_id" tokens of the model):
{
  "money_scale": 1000000,                # reporting-currency units per model unit ($ in millions -> 1e6)
  "shares_scale": 1000000,               # shares per model share unit (millions -> 1e6)
  "unit": {"row": "SEG:procedures", "name": "da Vinci procedures", "singular": "procedure",
           "scale": 1000,                # "per_unit_fmt": "num", "num1" or "ps" overrides the automatic decimals
           "revenue": ["IS:rev_ia"]} | null,     # optional: the revenue that belongs to one unit
  "revenue": "IS:rev",
  "recurring_revenue": ["IS:rev_ia", "IS:rev_services", "IS:rev_lease"],
  "recurring_basis": "<the company's OWN definition and where it is stated>",
  "recurring_reported": {"row": "SEG:recurring_pct", "kind": "pct"},   # optional check vs the company's figure
  "labels": {"IS:cogs_product": "Cost of revenue - product"},          # optional display labels
  "cost_lines": [{"row": "IS:cogs", "sign": -1}, ...],   # sign makes the cost POSITIVE (filed negative -> -1)
  "cost_lines_complete": true,           # the lines are every cost between revenue and operating income
  "operating_income": "IS:ebit", "pretax_income": "IS:pti", "net_income": "IS:ni",
  "eps_diluted": "IS:eps_dil", "shares_diluted": "IS:sh_dil", "eps_check": true,
  "shares_jump_reason": "<only when diluted shares really moved > 20% in a year: merger, spin, ...>",
  "cfo": "CF:cfo", "capex": ["CF:capex"],                 # capex rows keep filed signs; FCF = CFO + capex
  "balance": {"Receivables": "BS:ar", "Inventory": "BS:inv", "Payables": "BS:ap", "Net PP&E": "BS:ppe"},
  "working_capital": {"plus": ["BS:ar", "BS:inv"], "minus": ["BS:ap"]},
  "sheets": ["Revenue Model", "Cost Structure", "Unit Economics", "Algorithm"]      # optional subset
}
Every key except money_scale, revenue and cost_lines is optional; a sheet or block whose rows are not
given is left out (and listed in the result). A cost sign is checked against the filed values: the
signed value must be positive in most periods, or the spec is refused.

A cost line that exists only in some periods (a one-off settlement) carries its span on the statement
row (applicable_periods); outside its span it is left out of the cost totals and the completeness check
(the company did not present it), while a blank INSIDE its span stays missing. The completeness check and
the EPS check must run wherever operating income / reported EPS has a value (`required_where`), so a
missing value fails the build instead of passing silently.
"""
import argparse
import copy
import json
import math
import re
import sys
from pathlib import Path

SHEETS = {"Revenue Model": "RM", "Cost Structure": "CS", "Unit Economics": "UE", "Algorithm": "ALG"}
ORDER = ["Revenue Model", "Cost Structure", "Unit Economics", "Algorithm"]
TOKEN = re.compile(r"^[A-Za-z0-9_]+:[A-Za-z0-9_]+$")


class SpecError(ValueError):
    pass


def _rows_by_token(model):
    out = {}
    for sheet in model.get("sheets", []):
        if sheet.get("kind") != "statement":
            continue
        for block in sheet.get("blocks", []):
            if block.get("months"):
                continue
            for row in block.get("rows", []):
                if row.get("id"):
                    out[f'{sheet["short"]}:{row["id"]}'] = row
    return out


def _slug(token):
    return re.sub(r"[^A-Za-z0-9_]", "_", token.replace(":", "_")).lower()


SCALE_WORDS = {1: "", 1000: "thousands", 1000000: "millions", 1000000000: "billions"}


def _period_lists(model):
    p = model.get("periods", {})
    return [x["label"] for x in p.get("annual", [])], [x["label"] for x in p.get("quarterly", [])]


def _in_span(model, row, label):
    from verify_model import span_covers
    a, q = _period_lists(model)
    return span_covers(row, label, {x: i for i, x in enumerate(a)}, {x: i for i, x in enumerate(q)})


def _captions(model):
    """{token: caption} — the nearest label row above an indented row in its block ("Cost of revenue:")."""
    out = {}
    for sheet in model.get("sheets", []):
        if sheet.get("kind") != "statement":
            continue
        for block in sheet.get("blocks", []):
            cap = None
            for row in block.get("rows", []):
                if row.get("type") == "label":
                    cap = str(row.get("label", "")).strip().rstrip(":").strip() or None
                elif row.get("type") == "spacer":
                    cap = None
                elif row.get("id"):
                    if cap and int(row.get("indent", 0) or 0) >= 1 and row.get("type") != "subtotal":
                        out[f'{sheet["short"]}:{row["id"]}'] = cap
                    if row.get("type") == "subtotal" or int(row.get("indent", 0) or 0) == 0:
                        cap = None   # a total or an unindented row ends the caption's group
    return out


SPEC_KEYS = {"money_scale", "shares_scale", "unit", "revenue", "recurring_revenue", "recurring_basis",
             "recurring_reported", "labels", "cost_lines", "cost_lines_complete", "operating_income",
             "pretax_income", "tax", "net_income", "eps_diluted", "shares_diluted", "eps_check", "eps_tolerance",
             "shares_jump_reason", "cfo", "capex", "balance", "working_capital", "sheets", "currency",
             "fiscal_year_end", "interest_expense", "da", "sbc", "dividends", "buybacks", "segments", "ticker",
             "company_name", "guide_actuals", "guide_coverage", "guide_metric_order", "margin_decimals"}
UNIT_KEYS = {"row", "name", "singular", "scale", "per_unit_fmt", "revenue"}
ANALYSIS_KEYS = {"money_scale", "revenue", "cost_lines"}


def _evaluator(model):
    from verify_model import Evaluator
    try:
        return Evaluator(model)
    except (ValueError, KeyError):
        return None


def _evaluated(ev, rows, tok):
    """Every period value of a row: evaluated (subtotals and formulas too), else its stored values."""
    if ev is not None:
        sh, rid = tok.split(":")
        try:
            vals = [ev.value(sh, rid, p) for p in ev.labels]
            return [v for v in vals if isinstance(v, (int, float))]
        except (ValueError, ArithmeticError):
            pass
    return _numbers(rows[tok])


def _depends_on(rows, tok, _seen=None):
    """Tokens a row is built from: subtotal children, link targets and calc operands, recursively."""
    seen = set() if _seen is None else _seen
    row = rows.get(tok)
    if row is None or tok in seen:
        return set()
    seen.add(tok)
    sh = tok.split(":")[0]
    out = set()
    kids = list(row.get("children") or [])
    if row.get("type") == "link" and row.get("ref"):
        kids.append(row["ref"])
    if row.get("type") in ("calc", "subtotal") or row.get("expr"):
        kids += EXPR_TOKEN.findall(str(row.get("expr", "")))
    for k in kids:
        k = k if ":" in k else f"{sh}:{k}"
        out.add(k)
        out |= _depends_on(rows, k, seen)
    return out


def _numbers(row):
    return [v for v in (row.get("values") or {}).values()
            if isinstance(v, (int, float)) and not isinstance(v, bool)]


def validate(model, spec):
    """Return (normalized spec, notes). Raise SpecError on a wrong or inconsistent spec."""
    rows = _rows_by_token(model)
    bad, notes = [], []

    def need(tok, what):
        if not isinstance(tok, str) or not TOKEN.match(tok):
            bad.append(f"{what}: {tok!r} is not a 'SHORT:row_id' token")
            return None
        if tok not in rows:
            bad.append(f"{what}: {tok} is not a row of the model")
            return None
        if rows[tok].get("type") in ("label", "spacer", "check"):
            bad.append(f"{what}: {tok} is a {rows[tok].get('type')} row, not a value row")
        return tok

    s = copy.deepcopy(spec)
    unknown = sorted(k for k in s if k not in SPEC_KEYS and not str(k).startswith("_"))
    if unknown:
        bad.append(f"unknown key(s) {unknown}: check the spelling against data-schema.md L9/L10 "
                   "(keys starting with '_' are free comments)")
    if isinstance(s.get("unit"), dict):
        uk = sorted(k for k in s["unit"] if k not in UNIT_KEYS)
        if uk:
            bad.append(f"unknown unit key(s) {uk}")
    if not any(k in s for k in ANALYSIS_KEYS):
        if bad:
            raise SpecError("analysis_spec.json errors:\n  " + "\n  ".join(bad))
        s["sheets"] = []
        return s, ["no analysis keys (money_scale, revenue, cost_lines): the four analysis sheets are left out"]
    ev = _evaluator(model)
    for k in ("money_scale",):
        if not isinstance(s.get(k), (int, float)) or s[k] <= 0:
            bad.append(f"{k} must be a positive number (e.g. 1000000 for a model in millions)")
    need(s.get("revenue"), "revenue")
    cls = s.get("cost_lines")
    if not isinstance(cls, list) or not cls:
        bad.append("cost_lines lists every cost line to analyse: [{\"row\": \"IS:x\", \"sign\": -1}, ...]")
        cls = []
    norm = []
    for i, c in enumerate(cls):
        if not isinstance(c, dict) or c.get("sign") not in (-1, 1):
            bad.append(f"cost_lines[{i}] needs {{'row': token, 'sign': -1 or 1}} (sign makes the cost positive)")
            continue
        extra = sorted(k for k in c if k not in ("row", "sign", "kind"))
        if extra:
            bad.append(f"cost_lines[{i}]: unknown key(s) {extra}")
        kind = c.get("kind", "cost")
        if kind not in ("cost", "income", "mixed"):
            bad.append(f"cost_lines[{i}]: kind is cost (default), income (a gain inside operating income) or mixed")
        tok = need(c.get("row"), f"cost_lines[{i}]")
        if tok:
            vals = [v for v in _evaluated(ev, rows, tok) if v != 0]
            if vals and kind != "mixed":
                want = 1 if kind == "cost" else -1
                ok = sum(1 for v in vals if c["sign"] * v * want > 0)
                if ok * 2 <= len(vals):
                    what = "cost" if kind == "cost" else "income line (it should come out as a negative cost)"
                    bad.append(f"cost_lines[{i}] {tok}: with sign {c['sign']} the {what} has the wrong sign in "
                               f"{len(vals) - ok} of {len(vals)} periods with a nonzero value — check the filed "
                               "signs, or set kind income / mixed for a gain or a line that changes sign")
            norm.append({"row": tok, "sign": c["sign"], "kind": kind})
    s["cost_lines"] = norm
    if len({c["row"] for c in norm}) != len(norm):
        bad.append("cost_lines lists a row twice")
    listed = [c["row"] for c in norm]
    for t in listed:
        inside = _depends_on(rows, t) & set(listed)
        if inside:
            bad.append(f"cost_lines: {t} already contains {sorted(inside)} (a subtotal and its parts would be "
                       "counted twice); list the parts or the subtotal, not both")
    for k in ("operating_income", "pretax_income", "net_income", "eps_diluted", "shares_diluted", "cfo"):
        if s.get(k) is not None:
            need(s[k], k)
    for k in ("recurring_revenue", "capex"):
        if s.get(k) is not None:
            if not isinstance(s[k], list) or not s[k]:
                bad.append(f"{k} is a nonempty list of tokens")
            else:
                for i, t in enumerate(s[k]):
                    need(t, f"{k}[{i}]")
    # Interface fields read by other skills (company-market-data, company-deep-dive);
    # the four sheets do not use them, but a wrong token is refused here.
    if s.get("currency") is not None and not re.fullmatch(r"[A-Z]{3}", str(s["currency"])):
        bad.append("currency is the ISO code of the reporting currency, e.g. 'USD'")
    if s.get("fiscal_year_end") is not None and not re.fullmatch(r"(0[1-9]|1[0-2])-(0[1-9]|[12][0-9]|3[01])",
                                                                   str(s["fiscal_year_end"])):
        bad.append("fiscal_year_end is 'MM-DD' of the last day of the fiscal year, e.g. '12-31'")
    for k in ("interest_expense", "da", "sbc", "dividends", "buybacks"):
        v = s.get(k)
        if v is None:
            continue
        for i, t in enumerate(v if isinstance(v, list) else [v]):
            need(t, f"{k}[{i}]" if isinstance(v, list) else k)
    if s.get("segments") is not None:
        if not isinstance(s["segments"], list) or not s["segments"]:
            bad.append("segments is a nonempty list of {key, name, revenue[, operating_profit]}")
        else:
            keys = set()
            for i, g in enumerate(s["segments"]):
                if not isinstance(g, dict) or not g.get("key") or not g.get("name"):
                    bad.append(f"segments[{i}] needs key, name and revenue")
                    continue
                if g["key"] in keys:
                    bad.append(f"segments[{i}]: key {g['key']!r} appears twice")
                keys.add(g["key"])
                need(g.get("revenue"), f"segments[{i}].revenue")
                if g.get("operating_profit") is not None:
                    need(g["operating_profit"], f"segments[{i}].operating_profit")
    rr = s.get("recurring_reported")
    if rr is not None:
        if not isinstance(rr, dict) or rr.get("kind") not in ("pct", "amount"):
            bad.append("recurring_reported is {\"row\": token, \"kind\": \"pct\" | \"amount\"}")
        else:
            need(rr.get("row"), "recurring_reported.row")
            if not s.get("recurring_revenue"):
                bad.append("recurring_reported needs recurring_revenue")
    if s.get("labels") is not None:
        if not isinstance(s["labels"], dict) or any(not isinstance(v, str) or not v.strip()
                                                     for v in s["labels"].values()):
            bad.append("labels maps tokens to display labels")
        else:
            for t in s["labels"]:
                need(t, f"labels[{t}]")
    sh_tok = s.get("shares_diluted")
    if sh_tok and sh_tok in rows and not str(s.get("shares_jump_reason", "")).strip():
        vals = rows[sh_tok].get("values") or {}
        a_lbl, q_lbl = _period_lists(model)
        for seq, back in ((a_lbl, 1), (q_lbl, int(model.get("periods", {}).get("interim_per_year", 4)))):
            for i in range(back, len(seq)):
                cur, prev = vals.get(seq[i]), vals.get(seq[i - back])
                if all(isinstance(v, (int, float)) and not isinstance(v, bool) and v > 0 for v in (cur, prev)):
                    if abs(cur / prev - 1) > 0.2:
                        bad.append(f"shares_diluted {sh_tok} moves {cur / prev - 1:+.0%} from {seq[i - back]} to "
                                   f"{seq[i]}: if a stock split is not restated in the share series, restate it "
                                   "(check the company's split history); if the change is real (merger, spin-off), "
                                   "say so in shares_jump_reason")
                        break
    for i, t in enumerate(s.get("capex") or []):
        if isinstance(t, str) and t in rows:
            vals = [v for v in _evaluated(ev, rows, t) if v != 0]
            if vals and sum(1 for v in vals if v < 0) * 2 <= len(vals):
                bad.append(f"capex[{i}] {t} is positive in most periods: free cash flow = CFO + capex needs the "
                           "filed outflow sign (negative); use the cash-flow statement row as filed")
    if s.get("eps_tolerance") is not None and (not isinstance(s["eps_tolerance"], (int, float))
                                               or s["eps_tolerance"] <= 0):
        bad.append("eps_tolerance is a positive number of currency units per share (default 0.02)")
    if s.get("margin_decimals", 1) not in (1, 2):
        bad.append("margin_decimals is 1 (default) or 2 (margins near 1%)")
    elif "margin_decimals" not in s and s.get("operating_income") in rows and s.get("revenue") in rows:
        inc, rev = _evaluated(ev, rows, s["operating_income"]), _evaluated(ev, rows, s["revenue"])
        if inc and rev and 0 < sum(inc) / max(sum(rev), 1e-9) < 0.03:
            notes.append("operating margin is below 3%: set \"margin_decimals\": 2 in raw/analysis_spec.json, or changes in the margin "
                         "do not show")
    if s.get("recurring_revenue") and len(str(s.get("recurring_basis", "")).strip()) < 15:
        bad.append("recurring_basis must say whose split defines 'recurring' and where it is disclosed")
    if s.get("balance") is not None:
        if not isinstance(s["balance"], dict) or not s["balance"]:
            bad.append("balance maps display names to tokens")
        else:
            for name, t in s["balance"].items():
                need(t, f"balance[{name}]")
    wc = s.get("working_capital")
    if wc is not None:
        if not isinstance(wc, dict) or not wc.get("plus"):
            bad.append("working_capital needs 'plus' (and optional 'minus') token lists")
        else:
            for t in wc.get("plus", []) + wc.get("minus", []):
                need(t, "working_capital")
    u = s.get("unit")
    if u is not None:
        if not isinstance(u, dict) or not u.get("singular") or not u.get("name"):
            bad.append("unit needs row, name and singular (e.g. 'procedure')")
        else:
            need(u.get("row"), "unit.row")
            if not isinstance(u.get("scale", 1), (int, float)) or u.get("scale", 1) <= 0:
                bad.append("unit.scale is the count per model unit (1 for a plain count, 1000 for thousands)")
            if u.get("per_unit_fmt", "num") not in ("num", "num1", "ps"):
                bad.append("unit.per_unit_fmt is num, num1 or ps")
            sc = u.get("scale", 1)
            if sc not in SCALE_WORDS:
                bad.append("unit.scale is 1, 1000, 1000000 or 1000000000")
            src = str((rows.get(u.get("row")) or {}).get("label", "")).lower()
            for word, want in (("thousand", 1000), ("million", 1000000), ("billion", 1000000000)):
                if word in src and sc != want:
                    bad.append(f"unit.scale {sc} but the unit row's label says {word}s ({src!r}): set scale {want}")
            ur = u.get("revenue")
            if ur is not None:
                if not isinstance(ur, list) or not ur:
                    bad.append("unit.revenue is a nonempty list of tokens (the revenue that belongs to one unit)")
                else:
                    for i, t in enumerate(ur):
                        need(t, f"unit.revenue[{i}]")
    if (s.get("eps_diluted") or s.get("shares_diluted")) and s.get("shares_diluted") and \
            (not isinstance(s.get("shares_scale"), (int, float)) or s["shares_scale"] <= 0):
        bad.append("shares_scale must be a positive number when shares_diluted is given")
    want = s.get("sheets", ORDER)
    if not isinstance(want, list) or any(w not in SHEETS for w in want):
        bad.append(f"sheets is a subset of {ORDER}")
        want = ORDER
    s["sheets"] = [w for w in ORDER if w in want]
    used = {sh.get("short") for sh in model.get("sheets", [])} | {sh.get("name") for sh in model.get("sheets", [])}
    for name, short in SHEETS.items():
        if name in s["sheets"] and (short in used or name in used):
            bad.append(f"the model already has a sheet named {name!r} or short {short!r}")
    if bad:
        raise SpecError("analysis_spec.json errors:\n  " + "\n  ".join(bad))
    if u is None and "Unit Economics" in s["sheets"]:
        s["sheets"].remove("Unit Economics")
        notes.append("Unit Economics left out: no unit KPI in the spec")
    return s, notes


# ------------------------------------------------------------------ rows --
def _label(s, rows, tok):
    """The spec's label, else "Caption - row label" when the row sits under a caption, else the row label."""
    if (s.get("labels") or {}).get(tok):
        return s["labels"][tok]
    own = str(rows[tok].get("label", tok.split(":")[1])).strip()
    cap = (s.get("_captions") or {}).get(tok)
    return f"{cap} - {own}" if cap and cap.lower() not in own.lower() else own


def _span_sum(model, s, rows, make):
    """Cost-line form of _span_expr (kept for callers): make(list of cost-line dicts)."""
    by = {c["row"]: c for c in s["cost_lines"]}
    return _span_expr(model, rows, {"c": list(by)}, lambda live: make([by[t] for t in live["c"]]))


def _span_expr(model, rows, lists, make, make_q=None):
    """(expr, period_expr or None) for an expression over token lists. A row outside its span in a period
    was not presented then and is left out of that period's expression; a blank INSIDE its span stays
    missing (strict). A period where a nonempty list has no row in span is blank. make_q, when given,
    builds the quarterly form (e.g. balance / (quarterly revenue x 4))."""
    a, q = _period_lists(model)
    base = make({k: list(v) for k, v in lists.items()})
    pe = {}
    for label in a + q:
        live = {k: [t for t in v if _in_span(model, rows[t], label)] for k, v in lists.items()}
        if any(v and not live[k] for k, v in lists.items()):
            pe[label] = None
            continue
        e = (make_q if (make_q and label in q) else make)(live)
        if e != base:
            pe[label] = e
    return base, (pe or None)


def _unit_label(s):
    u = s["unit"]
    w = SCALE_WORDS.get(u.get("scale", 1), "")
    return f"{u['name']} ({w})" if w else u["name"]


EXPR_TOKEN = re.compile(r"\{((?:[A-Za-z0-9_]+:)?[A-Za-z0-9_]+)(?:@-\d+)?\}")
DENOMINATOR = re.compile(r"/\(?\{((?:[A-Za-z0-9_]+:)?[A-Za-z0-9_]+)\}")


def fine(s):
    """(format of cost and margin percentages, format of the amounts per one unit of revenue): one and three decimals, or
    two and four with `margin_decimals`: 2, for companies whose margins are near 1% (distributors, grocers)."""
    return ("pct2", "ps4") if s.get("margin_decimals") == 2 else ("pct", "ps3")


def link(rid, label, tok, fmt="num", **kw):
    return {"id": rid, "label": label, "type": "link", "ref": tok, "fmt": fmt, **kw}


def calc(rid, label, expr, fmt, period_expr=None, **kw):
    """A strict calc row. Its definition basis is EVERY row it reads (a ratio of two rows is on an earlier
    definition whenever either row is), and every row it divides by must be positive ("n.m." otherwise:
    a zero or negative base gives no meaningful ratio)."""
    r = {"id": rid, "label": label, "type": "calc", "expr": expr, "fmt": fmt, "missing_policy": "strict", **kw}
    toks = list(dict.fromkeys(EXPR_TOKEN.findall(expr)))
    if toks:
        r["same_basis_as"] = toks if len(toks) > 1 else toks[0]
    dens = list(dict.fromkeys(DENOMINATOR.findall(expr)))
    if dens:
        r["positive"] = dens
    if period_expr:
        r["period_expr"] = period_expr
    return r


def growth(rid, label, of, mode=None, negate=False, **kw):
    r = {"id": rid, "label": label, "type": "growth_yoy", "of": of, "fmt": "pct", "memo": True, "indent": 2, **kw}
    if mode:
        r["mode"] = mode
        if negate:
            r["negate"] = True
    return r


def lab(text):
    return {"type": "label", "label": text, "style": "memo"}


SPACER = {"type": "spacer"}


def _block(title, rows, basis=None):
    return {"title": title, **({"basis": basis} if basis is not None else {}), "role": "analysis", "rows": rows}


def _plus(toks):
    return "+".join(f"{{{t}}}" for t in toks)


CURRENCY_SYMBOLS = {"EUR": "€", "USD": "$", "GBP": "£", "JPY": "¥", "CNY": "¥"}


def currency_code(model, s):
    """ISO code of the reporting currency: the spec's `currency`, else the model's company.currency."""
    return str(s.get("currency") or (model.get("company") or {}).get("currency") or "").strip().upper()


def money_one(model, s):
    """"one unit of reporting currency" for labels: €1 for EUR, $1 for USD, else "1 <CCY>"."""
    ccy = currency_code(model, s)
    if ccy in ("EUR", "USD"):
        return CURRENCY_SYMBOLS[ccy] + "1"
    return f"1 {ccy}" if ccy else "$1"


def revenue_model(model, s, rows, notes):
    R = s["revenue"]
    one = money_one(model, s)
    blocks = []
    b = [link("rm_rev", "Revenue", R, style="subtotal"), growth("rm_rev_g", "% growth y/y", "rm_rev"),
         lab(f"Per {one} of revenue (costs shown as money going out)")]
    for c in s["cost_lines"]:
        t, sg = c["row"], c["sign"]
        b.append(calc(f"rm_{_slug(t)}", _label(s, rows, t), f"{-sg}*{{{t}}}/{{{R}}}", fine(s)[1], indent=1))
    oi = s.get("operating_income")
    if oi:
        b.append(calc("rm_ebit", _label(s, rows, oi), f"{{{oi}}}/{{{R}}}", fine(s)[1], style="subtotal"))
        if s.get("cost_lines_complete"):
            expr, pe = _span_sum(model, s, rows, lambda ls: f"{{{R}}}" + "".join(
                f"+{-c['sign']}*{{{c['row']}}}" for c in ls) + f"-{{{oi}}}")
            chk = {"id": "rm_chk_costs", "label": "check: revenue less the listed costs = operating income",
                   "type": "check", "expr": expr, "missing_policy": "strict", "required_where": oi}
            if pe:
                chk["period_expr"] = pe
            b.append(chk)
    elif s.get("cost_lines_complete"):
        notes.append("cost_lines_complete is set but operating_income is not: no completeness check")
    for k in ("pretax_income", "net_income"):
        if s.get(k):
            b.append(calc(f"rm_{k}", _label(s, rows, s[k]), f"{{{s[k]}}}/{{{R}}}", fine(s)[1],
                          style="total" if k == "net_income" else None))
    blocks.append(_block(f"Where {one} of revenue goes — income statement", b))
    rec_list = s.get("recurring_revenue")
    if rec_list:
        L = {"r": rec_list}
        e_rec, p_rec = _span_expr(model, rows, L, lambda l: _plus(l["r"]))
        e_sh, p_sh = _span_expr(model, rows, L, lambda l: f"({_plus(l['r'])})/{{{R}}}")
        e_ns, p_ns = _span_expr(model, rows, L, lambda l: f"1-({_plus(l['r'])})/{{{R}}}")
        b = [calc("rm_rec", "Recurring revenue", e_rec, "num", period_expr=p_rec),
             calc("rm_rec_share", "Recurring share of revenue", e_sh, "pct", period_expr=p_sh, style="subtotal"),
             calc("rm_nonrec_share", "Non-recurring share of revenue", e_ns, "pct", period_expr=p_ns, memo=True),
             lab("Recurring = " + s["recurring_basis"])]
        rr = s.get("recurring_reported")
        if rr:
            if rr["kind"] == "pct":
                b.append(link("rm_rec_rep", "Recurring share as the company states it", rr["row"], fmt="pct",
                              memo=True))
                e, p = _span_expr(model, rows, L, lambda l: f"({_plus(l['r'])})/{{{R}}}-{{rm_rec_rep}}")
                chk = {"id": "rm_chk_rec", "label": "check: recurring share = the company's own figure (±0.5 points)",
                       "type": "check", "fmt": "pct", "tolerance": 0.0051, "missing_policy": "strict", "expr": e,
                       "required_where": rr["row"]}
            else:
                b.append(link("rm_rec_rep", "Recurring revenue as the company states it", rr["row"], memo=True))
                e, p = _span_expr(model, rows, L, lambda l: f"({_plus(l['r'])})-{{rm_rec_rep}}")
                chk = {"id": "rm_chk_rec", "label": "check: recurring revenue = the company's own figure",
                       "type": "check", "missing_policy": "strict", "expr": e, "required_where": rr["row"]}
            if p:
                chk["period_expr"] = p
            b.append(chk)
        for t in rec_list:
            b.append(calc(f"rm_rec_{_slug(t)}", _label(s, rows, t) + " (% of revenue)", f"{{{t}}}/{{{R}}}", "pct",
                          indent=1, memo=True))
        blocks.append(_block("Recurring revenue", b))
    else:
        notes.append("Recurring revenue block left out: no recurring_revenue in the spec")
    cfo = s.get("cfo")
    if cfo:
        b = [calc("rm_cfo", f"Cash from operations (CFO) per {one} of revenue", f"{{{cfo}}}/{{{R}}}", fine(s)[1])]
        if s.get("capex"):
            L = {"k": s["capex"]}
            e, p = _span_expr(model, rows, L, lambda l: f"({_plus(l['k'])})/{{{R}}}")
            b.append(calc("rm_capex", f"Capex per {one} of revenue (filed sign)", e, fine(s)[1], period_expr=p))
            e, p = _span_expr(model, rows, L, lambda l: f"({{{cfo}}}+{_plus(l['k'])})/{{{R}}}")
            b.append(calc("rm_fcf", f"Free cash flow (CFO + capex) per {one} of revenue", e, fine(s)[1], period_expr=p,
                          style="subtotal"))
            if s.get("net_income"):
                ni = s["net_income"]
                e, p = _span_expr(model, rows, L, lambda l: f"({{{cfo}}}+{_plus(l['k'])})/{{{ni}}}")
                b.append(calc("rm_conv", "Free cash flow ÷ net income (n.m. when net income ≤ 0)", e, "pct",
                              period_expr=p, memo=True))
        blocks.append(_block(f"Cash from {one} of revenue — cash-flow statement", b))
    else:
        notes.append("Cash block left out: no cfo in the spec")
    if s.get("balance") or s.get("working_capital"):
        n = model["periods"].get("interim_per_year", 4) if model["periods"].get("quarterly") else 4
        b = [lab(f"Period-end balance ÷ revenue of the period (quarters: ÷ quarterly revenue × {n})")]
        for name, t in (s.get("balance") or {}).items():
            e, p = _span_expr(model, rows, {"t": [t]}, lambda l: f"{{{t}}}/{{{R}}}",
                              lambda l: f"{{{t}}}/({{{R}}}*{n})")
            b.append(calc(f"rm_bs_{_slug(t)}", f"{name} per {one} of revenue", e, fine(s)[1], period_expr=p, indent=1))
        wc = s.get("working_capital")
        if wc:
            L = {"p": wc["plus"], "m": wc.get("minus", [])}
            terms = lambda l: _plus(l["p"]) + "".join(f"-{{{t}}}" for t in l["m"])  # noqa: E731
            e, p = _span_expr(model, rows, L, lambda l: f"({terms(l)})/{{{R}}}",
                              lambda l: f"({terms(l)})/({{{R}}}*{n})")
            b.append(calc("rm_nwc", f"Net working capital per {one} of revenue", e, fine(s)[1], period_expr=p,
                          style="subtotal"))
        blocks.append(_block(f"Capital tied up per {one} of revenue — balance sheet", b))
    else:
        notes.append("Balance-sheet block left out: no balance or working_capital in the spec")
    return {"name": "Revenue Model", "short": "RM", "kind": "statement", "contents": True, "blocks": blocks}


def per_unit_factor(s):
    u = s["unit"]
    return f"*{s['money_scale']}/({{{u['row']}}}*{u.get('scale', 1)})"


def currency_symbol(model, s):
    ccy = currency_code(model, s)
    return CURRENCY_SYMBOLS.get(ccy, ccy)


def per_unit_tag(model, s):
    """Unit of the per-unit rows. They are computed in WHOLE reporting-currency units (x money_scale), not
    in the model's money unit: "€ per system"."""
    sym = currency_symbol(model, s)
    return f"{sym} per {s['unit']['singular']}" if sym else f"currency units per {s['unit']['singular']}"


def per_unit_units_line(model, s):
    """A label row that states the unit of the per-unit rows below it (V4 F3)."""
    sym, scale = currency_symbol(model, s), SCALE_WORDS.get(s.get("money_scale"))
    head = f"Values in {per_unit_tag(model, s)} (whole currency units"
    return head + (f", not {sym} {scale} like the statements)" if sym and scale else ")")


def per_unit_fmt(model, s, rows):
    """Number format of the per-unit rows: the spec's own, else two decimals while one unit brings in less than 1,000 of
    revenue ("$12.41 per ton") and none above it ("€71,204,118 per system")."""
    if s["unit"].get("per_unit_fmt"):
        return s["unit"]["per_unit_fmt"]
    from verify_model import Evaluator
    try:
        ev = Evaluator(model)
        (us, ur), (rs, rr) = s["unit"]["row"].split(":"), s["revenue"].split(":")
        pairs = [(ev.value(rs, rr, p), ev.value(us, ur, p)) for p in _period_lists(model)[0]]
        one = sorted(abs(r) * s["money_scale"] / (abs(u) * s["unit"].get("scale", 1)) for r, u in pairs if r and u)
    except (ValueError, KeyError, ArithmeticError, TypeError):
        return "num"
    return "ps" if one and one[len(one) // 2] < 1000 else "num"


def unit_row_fmt(s, rows):
    """The volume rows show the decimals of the row they link to (226.8 million tons, not 227)."""
    return (rows.get(s["unit"]["row"]) or {}).get("fmt", "num")


def unit_economics(model, s, rows, notes):
    R, u = s["revenue"], s["unit"]
    f, fmt, one = per_unit_factor(s), per_unit_fmt(model, s, rows), u["singular"]
    vol = [link("ue_units", _unit_label(s), u["row"], fmt=unit_row_fmt(s, rows), style="subtotal"),
           growth("ue_units_g", "% growth y/y", "ue_units")]
    gap = _unit_gaps(model, rows, s)
    if gap:
        vol.append(lab(gap))
    blocks = [_block("Volume", vol)]
    b = [lab(f"Average per {one}: each line ÷ {u['name']} — not the cost of one {one}"),
         lab(per_unit_units_line(model, s)),
         calc("ue_rev", f"Revenue per {one} (all revenue)", f"{{{R}}}{f}", fmt, style="subtotal"),
         growth("ue_rev_g", "% growth y/y", "ue_rev")]
    if u.get("revenue"):
        names = " + ".join(_label(s, rows, t) for t in u["revenue"])
        e, p = _span_expr(model, rows, {"u": u["revenue"]}, lambda l: f"({_plus(l['u'])}){f}")
        b += [calc("ue_rev_u", f"{names} per {one}", e, fmt, period_expr=p, indent=1),
              growth("ue_rev_u_g", "% growth y/y (price/mix of this revenue)", "ue_rev_u")]
    if s.get("recurring_revenue"):
        e, p = _span_expr(model, rows, {"r": s["recurring_revenue"]}, lambda l: f"({_plus(l['r'])}){f}")
        b.append(calc("ue_rec", f"Recurring revenue per {one}", e, fmt, period_expr=p, indent=1))
    for c in s["cost_lines"]:
        t, sg = c["row"], c["sign"]
        b.append(calc(f"ue_{_slug(t)}", _label(s, rows, t), f"{sg}*{{{t}}}{f}", fmt, indent=1))
    e, p = _span_sum(model, s, rows, lambda ls: "(" + "+".join(f"{c['sign']}*{{{c['row']}}}" for c in ls) + f"){f}")
    b.append(calc("ue_cost", "Listed costs (average)", e, fmt, period_expr=p, style="subtotal"))
    if s.get("operating_income"):
        b.append(calc("ue_ebit", f"Operating income per {one}", f"{{{s['operating_income']}}}{f}", fmt,
                      style="total"))
    blocks.append(_block(f"Revenue and average cost per {one}", b, per_unit_tag(model, s)))
    cfo = s.get("cfo")
    if cfo:
        b = [lab(per_unit_units_line(model, s)),
             calc("ue_cfo", f"Cash from operations per {one}", f"{{{cfo}}}{f}", fmt)]
        if s.get("capex"):
            L = {"k": s["capex"]}
            e, p = _span_expr(model, rows, L, lambda l: f"({_plus(l['k'])}){f}")
            b.append(calc("ue_capex", f"Capital expenditure per {one} (filed sign)", e, fmt, period_expr=p))
            e, p = _span_expr(model, rows, L, lambda l: f"({{{cfo}}}+{_plus(l['k'])}){f}")
            b.append(calc("ue_cash", f"Cash profit per {one} (CFO + capex)", e, fmt, period_expr=p, style="total"))
        blocks.append(_block(f"Cash per {one}", b, per_unit_tag(model, s)))
    units = (f"{per_unit_tag(model, s)} (whole currency units) except volume and % rows  |  volume: "
             f"{_unit_label(s)}")
    return {"name": "Unit Economics", "short": "UE", "kind": "statement", "contents": True, "units": units,
            "blocks": blocks}


def cost_structure(model, s, rows, notes):
    R = s["revenue"]
    b = [link("cs_rev", "Revenue", R, style="subtotal"), growth("cs_rev_g", "% growth y/y", "cs_rev"),
         lab("Each cost line as % of revenue")]
    for c in s["cost_lines"]:
        t, sg = c["row"], c["sign"]
        b.append(calc(f"cs_{_slug(t)}_pct", _label(s, rows, t), f"{sg}*{{{t}}}/{{{R}}}", fine(s)[0], indent=1))
    e, p = _span_sum(model, s, rows, lambda ls: "(" + "+".join(f"{c['sign']}*{{{c['row']}}}" for c in ls) + f")/{{{R}}}")
    b.append(calc("cs_cost_pct", "Total of the cost lines above", e, fine(s)[0], period_expr=p, style="subtotal"))
    if s.get("operating_income"):
        b.append(calc("cs_margin", "Operating margin", f"{{{s['operating_income']}}}/{{{R}}}", fine(s)[0], style="total"))
    blocks = [_block("Costs as % of revenue", b)]
    b = []
    for c in s["cost_lines"]:
        t, sl = c["row"], _slug(c["row"])
        b += [link(f"cs_{sl}", _label(s, rows, t), t),
              growth(f"cs_{sl}_g", "% growth y/y", f"cs_{sl}"),
              calc(f"cs_{sl}_lev", "growth minus revenue growth", f"{{cs_{sl}_g}}-{{cs_rev_g}}", "pct",
                   memo=True, indent=2)]
    blocks.append(_block("Cost growth against revenue growth", b))
    if s.get("unit") and "Unit Economics" in s["sheets"]:
        one = s["unit"]["singular"]
        b = [lab(f"Average per {one}: each line ÷ units, from the Unit Economics sheet — not the cost of one {one}"),
             lab(per_unit_units_line(model, s))]
        for c in s["cost_lines"]:
            sl = _slug(c["row"])
            b.append(link(f"cs_{sl}_pu", _label(s, rows, c["row"]), f"UE:ue_{sl}",
                          fmt=per_unit_fmt(model, s, rows), indent=1))
        blocks.append(_block(f"Average cost per {one}", b, per_unit_tag(model, s)))
    # a cost that falls is no bad news: growth below zero is not marked dark red on this sheet
    return {"name": "Cost Structure", "short": "CS", "kind": "statement", "contents": True, "plain_growth": True, "blocks": blocks}


def algorithm(model, s, rows, notes):
    R = s["revenue"]
    if not (s.get("operating_income") and s.get("pretax_income") and s.get("net_income") and s.get("shares_diluted")):
        return None
    ebit, pti, ni, sh = s["operating_income"], s["pretax_income"], s["net_income"], s["shares_diluted"]
    b = [link("alg_rev", "Revenue", R)]
    if s.get("unit"):
        f, one = per_unit_factor(s), s["unit"]["singular"]
        b += [link("alg_units", _unit_label(s), s["unit"]["row"], fmt=unit_row_fmt(s, rows), indent=1),
              calc("alg_rpu", f"Revenue per {one} (all revenue; {per_unit_tag(model, s)})", f"{{{R}}}{f}",
                   per_unit_fmt(model, s, rows),
                   indent=1)]
    b += [calc("alg_margin", "Operating margin", f"{{{ebit}}}/{{{R}}}", fine(s)[0]),
          calc("alg_nonop", "Pretax income ÷ operating income (n.m. when operating income ≤ 0)",
               f"{{{pti}}}/{{{ebit}}}", fine(s)[1]),
          calc("alg_taxetc", "Net income ÷ pretax income (n.m. when pretax income ≤ 0)", f"{{{ni}}}/{{{pti}}}", "pct"),
          link("alg_shares", "Diluted weighted-average shares", sh, fmt="num1"),
          calc("alg_eps", "EPS = net income ÷ diluted shares", f"{{{ni}}}*{s['money_scale']}/({{{sh}}}*{s['shares_scale']})",
               "ps", style="subtotal")]
    if s.get("eps_diluted"):
        b.append(link("alg_eps_rep", "Diluted EPS (reported; split-adjusted where restated)", s["eps_diluted"],
                      fmt="ps", memo=True))
        if s.get("eps_check", True):
            b.append({"id": "alg_chk_eps", "label": "check: computed EPS vs reported diluted EPS",
                      "type": "check", "fmt": "ps", "tolerance": s.get("eps_tolerance", 0.02),
                      "missing_policy": "strict", "expr": "{alg_eps}-{alg_eps_rep}", "required_where": s["eps_diluted"]})
    title = ("EPS = revenue (volume × revenue per unit) × margin × non-operating × tax ÷ shares" if s.get("unit")
             else "EPS = revenue × margin × non-operating × tax ÷ shares")
    blocks = [_block(title, b)]
    gate = ["alg_rev", "alg_margin", "alg_nonop", "alg_taxetc", "alg_shares"]
    g = [lab("Log points: ln(this year ÷ last year), shown as %. They add up exactly; for small changes they "
             "are close to % growth. Shown only where every factor is positive in both years (n.m. otherwise, "
             "e.g. a loss year)."),
         growth("alg_c_rev", "Revenue", "alg_rev", mode="log", memo=False, indent=1, gate=gate)]
    if s.get("unit"):
        g += [growth("alg_c_vol", "of which volume", "alg_units", mode="log", memo=True, indent=2, gate=gate),
              growth("alg_c_price", "of which revenue per unit (price, mix and other revenue)", "alg_rpu",
                     mode="log", memo=True, indent=2, gate=gate)]
    g += [growth("alg_c_margin", "Operating margin", "alg_margin", mode="log", memo=False, indent=1, gate=gate),
          growth("alg_c_nonop", "Non-operating items", "alg_nonop", mode="log", memo=False, indent=1, gate=gate),
          growth("alg_c_tax", "Tax and other", "alg_taxetc", mode="log", memo=False, indent=1, gate=gate),
          growth("alg_c_shares", "Share count (fewer shares add)", "alg_shares", mode="log", negate=True,
                 memo=False, indent=1, gate=gate)]
    parts = ["alg_c_rev", "alg_c_margin", "alg_c_nonop", "alg_c_tax", "alg_c_shares"]
    g += [calc("alg_c_sum", "EPS growth explained (sum)", "+".join(f"{{{p}}}" for p in parts), "pct", style="subtotal"),
          growth("alg_c_eps", "Cross-check: EPS growth in log points", "alg_eps", mode="log"),
          {"id": "alg_chk_sum", "label": "check: the parts add up to EPS growth", "type": "check", "fmt": "pct",
           "missing_policy": "strict", "expr": "{alg_c_sum}-{alg_c_eps}"}]
    blocks.append(_block("EPS growth explained, year on year (log points)", g))
    blocks.append(_block("For reference: simple growth", [growth("alg_eps_g", "EPS growth (% y/y)", "alg_eps")]))
    return {"name": "Algorithm", "short": "ALG", "kind": "statement", "contents": True, "blocks": blocks}


def _unit_gaps(model, rows, s):
    """A note naming the periods with revenue but no unit count (e.g. counts given for Q4 only)."""
    from verify_model import Evaluator
    try:
        ev = Evaluator(model)
        (us, ur), (rs, rr) = s["unit"]["row"].split(":"), s["revenue"].split(":")
        a, q = _period_lists(model)
        miss = [p for p in a + q if ev.value(rs, rr, p) is not None and ev.value(us, ur, p) is None]
    except (ValueError, KeyError, ArithmeticError):
        return None
    if not miss:
        return None
    return (f"No {s['unit']['name']} count disclosed for {', '.join(miss)}: per-{s['unit']['singular']} "
            "cells for those periods stay empty.")


BUILDERS = {"Revenue Model": revenue_model, "Cost Structure": cost_structure,
            "Unit Economics": unit_economics, "Algorithm": algorithm}


def apply(model, spec, skip_missing=False):
    """Return (model with analysis sheets, result dict). With skip_missing (checkpoints), a spec whose
    rows are not all in the scoped model is skipped with a note instead of refused."""
    try:
        s, notes = validate(model, spec)
    except SpecError as exc:
        lines = [x for x in str(exc).splitlines()[1:] if x.strip()]
        if skip_missing and lines and all("is not a row of the model" in x for x in lines):
            return model, {"added": [], "notes": ["analysis sheets deferred: rows not in this checkpoint scope"]}
        raise
    rows = _rows_by_token(model)
    s["_captions"] = _captions(model)
    out = copy.deepcopy(model)
    added = []
    new = []
    for name in s["sheets"]:
        sheet = BUILDERS[name](out, s, rows, notes)
        if sheet is None:
            notes.append(f"{name} left out: operating income, pretax income, net income and diluted shares are all needed")
            continue
        new.append(sheet)
        added.append(name)
    names = [sh.get("name") for sh in out["sheets"]]
    at = next((i for i, n in enumerate(names) if n in ("Guide History", "Blank Cell Audit", "Sources")), len(names))
    out["sheets"][at:at] = new
    return out, {"added": added, "notes": notes}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("command", choices=("apply", "validate"))
    ap.add_argument("model")
    ap.add_argument("spec")
    ap.add_argument("--out")
    a = ap.parse_args()
    model = json.loads(Path(a.model).read_text(encoding="utf-8"))
    spec = json.loads(Path(a.spec).read_text(encoding="utf-8"))
    try:
        if a.command == "validate":
            _s, notes = validate(model, spec)
            print(json.dumps({"valid": True, "notes": notes}, indent=1))
            return 0
        out, res = apply(model, spec)
    except SpecError as exc:
        print(f"SPEC ERROR: {exc}")
        return 2
    Path(a.out or a.model).write_text(json.dumps(out, indent=1, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(res, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
