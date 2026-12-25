#!/usr/bin/env python3
"""
Build a Canalyst-style historical financial model workbook from a model.json spec.

Usage:
    python3 build_workbook.py model.json output.xlsx

The JSON schema is documented in ../references/data-schema.md. In short:
  - company:  identity, currency, units, fiscal-calendar note, model date
  - periods:  annual labels (left block), scrap_cols (blank scratch columns),
              quarterly labels (right block)
  - sheets:   kind "statement" (blocks of typed rows sharing the period column
              layout) or kind "table" (Cover, Sources — free-form grids)

Row types on statement sheets:
  input       hardcoded value per period (blue font = "as filed")
  subtotal    =SUM of child rows (black formula, accounting rule)
  calc        arbitrary expression over row ids, e.g. "{gp}/{total_rev}"
              optional "expr_q" overrides the expression in quarterly columns
  growth_yoy  y/y growth of another row (prior annual col / interim_per_year back)
  link        green cross-sheet reference to another sheet's row
  check       expression that should be ~0 (grouped + collapsed); grey when passing,
              red when |value| > 0.5 (set "expect_nonzero": true for
              reconciliations that legitimately carry a value — amber, exempt)
  label       filed caption row (e.g. "Revenues:") — column A only
  spacer      blank row
  monthly_rollup  "of" (monthly-block row id, same sheet), "agg"
              ("sum" for additive flows / "eom" for period-end stock
              observations), "map" {grid label: [month labels]} —
              live formulas into the monthly block's cells

A block with "months": [ordered month labels] is a MONTHLY block: its
rows' values key on those months, rendered on the block's own
month-column grid under its own header row (never the fiscal grid);
always a schedule. Off-grid period keys on ordinary rows are INPUT
ERRORS — disclosed values are never silently discarded.

DEFINITION CHANGES (continuous rows). A line whose definition changes
stays on ONE row. "definition_changes" (oldest first) lists each change:
{"old_basis_through": last annual label on the earlier definition | "all"
| null, "old_basis_through_q": same for interim labels, "old": earlier
definition, "new": definition after the change, "source": where it was
disclosed, optional "old_basis_row": id of a collapsed memo row holding
the first-reported (earlier-definition) values for restated overlap
periods}. Cells on an earlier definition are shaded; the label and the
first cell after each change carry comments; the Cover lists every
change. "same_basis_as" copies another row's changes (margins, dependent
subtotals); growth_yoy rows inherit their source's changes, and single-
ref links inherit their target's. A y/y growth cell that compares two
definitions uses the memo row's first-reported value when one exists
(both periods on the earlier definition) and shows "n.m." otherwise.
Memo rows carry "basis_memo_of": <row id> and are grouped and collapsed.

CHECK ROWS are grouped and collapsed under the subtotal they test. Row 5
of every statement sheet (inside the frozen header) carries a visible
pass/fail summary that turns red when any check fails; the Cover repeats
it by sheet. "collapsed": true groups and collapses any other row (e.g.
former line items).

Any row may carry "style" — the DISPLAY role, independent of the calc
type: detail (regular), category (bold caption), subtotal (bold + thin
rule), total (bold + thin top / double bottom rule), memo (grey italic).
A reported total stored as an input still LOOKS like a total. Also
"note" (source/basis text, collapsed column B) and "group": true
(collapsible detail via row outline).

Every top-level block renders as ONE numbered section (title band +
rows). The face statement is exactly one section holding the COMPLETE
continuous statement — revenue through net income in one accounting
sequence, stages expressed with label rows, indentation, bold totals
and rules, never separate sections. (Legacy models only: earlier-
presentation eras render as dated sections with outline-grouped rows;
new builds keep one continuous statement and mark definition changes.)
per-share data, bridges, ratios and KPI groups are their own sections
after the statement. "contents": true adds a compact clickable index
of the sections at the top, in three columns.

THE LOOK (colours, fonts, widths, title rules) lives in look.py. A block's
"title" is short and in normal case; its unit or source goes into "basis" and
stands beside the title in small pale text (an older title that holds both is
split by rule). "key": true marks a key total: a light fill across label and
figures, at most six per section; without any "key" on a sheet, rows with style
"total" and the rows named in model["key_rows"] get it. The latest year and the
latest quarter are tinted from top to bottom. A bracket that most labels of a
section share moves into the section band, and a label too long for its column
loses its bracket to the hover note; the full labels are on the veryHidden sheet
"_Model Labels". model["front_page"] fills the Cover and the Charts sheet
(front_page.py). Values are expected in millions of the reporting currency
(per-share rows excepted).
"""
import collections
import copy
import json
import re
import sys
import zipfile
from pathlib import Path

from openpyxl import Workbook
from openpyxl.comments import Comment
from openpyxl.formatting.rule import CellIsRule, FormulaRule
from openpyxl.styles import Alignment, Border
from openpyxl.worksheet.properties import PageSetupProperties

sys.path.insert(0, str(Path(__file__).resolve().parent))
import look  # noqa: E402

from openpyxl.utils import get_column_letter, quote_sheetname  # noqa: E402

# ---------------------------------------------------------------- style ----
Font = look.font
FILL_TITLE = look.fill(look.INK)
FILL_KEY = look.fill(look.KEY)
FILL_LATE = look.fill(look.LATE)
FILL_KEY_LATE = look.fill(look.KEY_LATE)

F_SECTION = Font(bold=True, color="FFFFFF")
F_BASIS = Font(look.SMALL, look.PALE)
F_INPUT, F_INPUT_BOLD = Font(color=look.BLUE), Font(color=look.BLUE, bold=True)
F_FORMULA, F_FORMULA_BOLD = Font(), Font(bold=True)
F_LINK, F_LINK_BOLD = Font(color=look.GREEN), Font(color=look.GREEN, bold=True)
F_MEMO = Font(look.SMALL, look.MEMO)
F_CAPTION = Font(color=look.INK, bold=True)
F_HDR = Font(color=look.INK, bold=True)
F_DATE = Font(look.TINY, look.MEMO)
F_HEAD = Font(look.SMALL, look.INK, bold=True)       # column headers of tables
F_CHECK_RED = look.mark("FF0000", True)
F_CHECK_OK = Font(look.TINY, look.MEMO)
F_CHECK_AMBER = Font(look.TINY, "BF8F00", italic=True)
F_CONTENTS = Font(look.SMALL, look.INK, underline="single")
F_SUMMARY_OK = Font(look.SMALL, look.OK, bold=True)
F_SUMMARY_FAIL = look.mark("9C0006", True)
F_DOWN = look.mark(look.DOWN)
RIGHT = Alignment(horizontal="right", vertical="center")
LEFT = Alignment(horizontal="left", vertical="center")
FILL_SUMMARY_FAIL = look.mark_fill("FFC7CE")
# periods on an EARLIER definition of a continuous row
OLD_BASIS = look.OLD_BASIS
FILL_OLD_BASIS = look.fill(OLD_BASIS)
NM_TEXT = "n.m."
SUMMARY_ROW = 5          # inside the frozen header: always visible


def derived_words(expr, label):
    """A derived cell in words for the reader, never the formula code with row ids."""
    q = re.match(r"([1-4])Q", str(label))
    body = str(expr).replace(" ", "")
    if re.fullmatch(r"\{[^{}@]+\}", body):
        return None          # the filed three months: nothing to explain
    m = re.fullmatch(r"\{([^{}@]+)\}-\{\1@-1\}", body)
    if m and q:
        n = int(q.group(1))
        big, small = {2: ("Six months", "three months"), 3: ("Nine months", "six months"),
                      4: ("Full year", "nine months")}.get(n, ("Year to date", "the earlier period"))
        return f"Calculated: {big.lower() if big != 'Full year' else 'full year'} less {small}, both as filed."
    return "Calculated from printed figures on this sheet (see the formula)."


CHECKS_SHEET = "_Model Checks"   # veryHidden: one row per tested check row
# default check tolerance by number format: a check fails when
# |value| > tolerance. $m rows 0.5; one-decimal rows 0.05; per-share
# 0.005; percentages 0.0005 (0.05 points); multiples 0.05.
DEFAULT_TOLERANCE = {"num": 0.5, "num1": 0.05, "ps": 0.005, "ps3": 0.0005, "ps4": 0.00005, "pct": 0.0005, "pct2": 0.00005,
                     "x": 0.05}


def check_tolerance(row):
    t = row.get("tolerance")
    if t is not None:
        return float(t)
    return DEFAULT_TOLERANCE.get(row.get("fmt", "num"), 0.5)


def growth_value(cur, prev):
    """Python mirror of the workbook growth formula: unavailable when
    either value is missing; not meaningful (None, shown "n.m.") when
    the prior is zero or the sign changes; otherwise cur/prev - 1 (two
    negative values give the change in size, e.g. a cost line)."""
    if cur is None or prev is None:
        return None
    if prev == 0 or cur * prev < 0:
        return None
    return cur / prev - 1


def growth_formula(cur, prev, row=None, gates=()):
    if row is not None and row.get("mode") == "log":
        # log change: the contributions of a product (EPS = units x price x
        # margin x ... / shares) add up exactly in logs; a non-positive value
        # on either side has no log -> "n.m.". gates = (current, prior) cells
        # of the other factors: a blank gate leaves the cell blank, a gate
        # that is not a positive number makes it "n.m." (no partial bridge)
        sign = "-" if row.get("negate") else ""
        g = [c for pair in gates for c in pair]
        blank = "".join(f',{c}=""' for c in g)
        bad = "".join(f",NOT(ISNUMBER({c})),{c}<=0" for c in g)
        # blank on either side stays blank; text ("n.m.") is not a number: "n.m."
        return (f'=IF(OR({cur}="",{prev}=""{blank}),"",'
                f'IF(OR(NOT(ISNUMBER({cur})),NOT(ISNUMBER({prev})),{cur}<=0,{prev}<=0{bad}),'
                f'"{NM_TEXT}",{sign}LN({cur}/{prev})))')
    return (f'=IF(OR(COUNT({cur})=0,COUNT({prev})=0),"",'
            f'IF(OR({prev}=0,{cur}*{prev}<0),"{NM_TEXT}",{cur}/{prev}-1))')


def growth_log_value(cur, prev, negate=False, gates=()):
    """Python mirror of the log-mode growth formula (gates: values of the
    other factors in both periods; any missing or non-positive -> None)."""
    import math
    if cur is None or prev is None or cur <= 0 or prev <= 0:
        return None
    if any(g is None or g <= 0 for g in gates):
        return None
    v = math.log(cur / prev)
    return -v if negate else v

THIN_TOP, KEY_RULE, TOTAL_RULE = look.THIN_TOP, look.KEY_RULE, look.TOTAL_RULE

# Display styles — presentation semantics, SEPARATE from calculation
# type. A reported total stored as an input must still LOOK like a
# total; a formula-built profit line must still look like a profit
# line. "detail" regular; "category" restrained bold caption inside
# the same statement; "subtotal" bold + thin accounting rule;
# "total" bold + thin top and double bottom rule (major totals, final
# profit/cash/balance lines); "memo" grey italic secondary.
ROW_STYLES = {"detail", "category", "subtotal", "total", "memo"}


class OffsetUnavailable(Exception):
    """An @-n reference has no predecessor INSIDE the same annual or
    interim sequence for this column. The referencing cell is left
    unavailable (blank) — never resolved by walking physical columns
    into the label/notes columns, the scratch columns, or the other
    period block."""

# the space of a closing bracket after positive figures keeps the decimals in one line; zero is a dash
FMT = {
    "num": '#,##0_);(#,##0);"–"_)',
    "num1": '#,##0.0_);(#,##0.0);"–"_)',
    "ps": '#,##0.00_);(#,##0.00);"–"_)',
    "ps3": '#,##0.000_);(#,##0.000);"–"_)',
    "ps4": '#,##0.0000_);(#,##0.0000);"–"_)',
    "pct": '0.0%_);(0.0%);"–"_)',
    "pct2": '0.00%_);(0.00%);"–"_)',   # thin-margin companies: margins as the company prints them (1.16%)
    "x": '0.0"x"_);(0.0"x");"–"_)',
    "txt": "@",
}
GROWTH_FMT = {"pct": '[>=10]">999%"_);[<0](0.0%);0.0%_)', "pct2": '[>=10]">999%"_);[<0](0.00%);0.00%_)'}
DECIMALS = {"num": 0, "num1": 1, "ps": 2, "ps3": 3, "ps4": 4, "pct": 1, "pct2": 2, "x": 1}

LABEL_COL = 1        # A
SPACER_COL = 2       # B
DATA_START_COL = 3   # C — annual block starts here (Canalyst convention)
CONTENTS_COLS = (1, DATA_START_COL, DATA_START_COL + 5)      # contents links stand in three columns
LABELS_SHEET = "_Model Labels"      # veryHidden: full label of every row whose shown label is shorter
KEYS_PER_BLOCK = 6
TABLE_FIRST_ROW = 4                 # tables start here

CELL_FONTS = {
    "link": F_LINK, "memo": F_MEMO, "small": Font(look.SMALL), "plain": F_FORMULA, "input": F_INPUT, "head": F_HEAD,
    "strong": F_HDR, "caption": F_CAPTION, "faint": Font(look.TINY, look.FAINT), "growth": F_MEMO,
    "ok": Font(look.SMALL, look.OK), "warn": Font(look.SMALL, look.WARN), "warn_number": Font(look.SIZE, look.WARN, bold=True),
    "tile_label": Font(look.TINY, look.MEMO, bold=True), "tile": Font(16, look.INK, bold=True),
    "tile_ok": Font(16, look.OK, bold=True), "tiny": F_DATE, "down": Font(look.SMALL, look.DOWN),
}
RESULT_FILLS = {"above": look.ABOVE, "within": look.WITHIN, "below": look.BELOW, "problem": look.PROBLEM, "flag": look.FLAG}
OLD_FILLS = {"FFF2CC": look.FLAG, "FCE4D6": look.PROBLEM}      # tables written for the look before v1.8


def table_roles(rows):
    """Look of every row of a table. A table that says nothing itself (an agent's list of sources, a register) still gets
    its headers: a line of three or more short words that opens the table or follows a bold title or a gap; the bold
    title above it becomes the sub-heading."""
    out = [row_role(r) for r in rows]
    if any(isinstance(c, dict) and c.get("row") for r in rows for c in r[:1]):
        return out
    for i, r in enumerate(rows):
        words = [c for c in r if c not in (None, "")]
        title = i and len(rows[i - 1]) == 1 and isinstance(rows[i - 1][0], dict) and rows[i - 1][0].get("bold")
        opens = not i or not rows[i - 1] or title
        if not out[i] and opens and i + 1 < len(rows) and len(rows[i + 1]) > 1 and len(words) >= 3 and all(
                isinstance(c, str) and len(c) <= 40 and not re.search(r"\d", c) for c in words):
            out[i] = "head"
            if title and not out[i - 1]:
                out[i - 1] = "group"
    return out


def row_role(trow):
    """Look of a whole table row, from its first cell ("row"), or from the fill colours of older tables."""
    if not trow or not isinstance(trow[0], dict):
        return ""
    first = trow[0]
    if first.get("row"):
        return first["row"]
    text = str(first.get("text") or "")
    if first.get("fill") == "D9E1F2" or first.get("section"):
        return "band" if re.match(r"^\d+\.? ", text) or first.get("section") else "group"
    cells = [c for c in trow if not (c is None or c == "" or isinstance(c, dict) and not (c.get("text") or "value" in c))]
    if cells and all(isinstance(c, dict) and c.get("fill") == "F2F2F2" for c in cells):
        return "head"
    return ""


HDR_LABEL_ROW = 3    # period labels
HDR_DATE_ROW = 4     # period end dates
DATA_START_ROW = 6

TOKEN_RE = re.compile(r"\{([A-Za-z0-9_]+:)?([A-Za-z0-9_]+)(@-\d+)?\}")
ROW_MAP_SHEET = "_Model Row Map"


def validate_row_options(row, labels):
    """Reject typos in optional per-period controls before building."""
    name = row.get("id", row.get("label", "?"))
    if "applicable_periods" in row:
        app = row["applicable_periods"]
        if not isinstance(app, list) or len(app) != len(set(app)) or any(k not in labels for k in app):
            raise ValueError(f"{name}: applicable_periods must be unique model period labels")
    for field in ("comparable_prev", "comparability_reasons", "period_expr",
                  "period_ref"):
        values = row.get(field, {})
        if not isinstance(values, dict) or any(k not in labels for k in values):
            raise ValueError(f"{name}: {field} must map model period labels")
    for label, flag in row.get("comparable_prev", {}).items():
        if type(flag) is not bool:
            raise ValueError(f"{name}: comparable_prev[{label}] must be boolean")
        reason = row.get("comparability_reasons", {}).get(label)
        if not flag and (not isinstance(reason, str) or not reason.strip()):
            raise ValueError(f"{name}: non-comparable {label} requires comparability_reasons")
    if "basis_override" in row:
        bo = row["basis_override"]
        if not isinstance(bo, dict) or any(k not in labels or not isinstance(v, str) or len(v.strip()) < 15
                                           for k, v in bo.items()):
            raise ValueError(f"{name}: basis_override maps period labels to a written reason (15+ characters)")
    if "mode" in row and (row.get("type") != "growth_yoy" or row["mode"] not in ("pct", "log")):
        raise ValueError(f"{name}: mode is 'pct' (default) or 'log' on growth_yoy rows")
    tok_re = r"([A-Za-z0-9_]+:)?[A-Za-z0-9_]+"
    if "positive" in row:
        pv = row["positive"]
        if row.get("type") != "calc" or not isinstance(pv, list) or not pv or \
                any(not isinstance(t, str) or not re.fullmatch(tok_re, t) for t in pv):
            raise ValueError(f"{name}: positive is a list of row tokens on calc rows (the bases a ratio needs > 0)")
        used = {(m.group(1) or "") + m.group(2) for m in TOKEN_RE.finditer(str(row.get("expr", "")))}
        if any(t not in used for t in pv):
            raise ValueError(f"{name}: every positive token must appear in the row's expr")
    if "gate" in row:
        gv = row["gate"]
        if row.get("mode") != "log" or not isinstance(gv, list) or not gv or \
                any(not isinstance(t, str) or not re.fullmatch(tok_re, t) for t in gv):
            raise ValueError(f"{name}: gate is a list of row tokens on log-mode growth rows")
    if "same_basis_as" in row and isinstance(row["same_basis_as"], list) and (
            not row["same_basis_as"] or any(not isinstance(t, str) or not re.fullmatch(tok_re, t)
                                            for t in row["same_basis_as"])):
        raise ValueError(f"{name}: same_basis_as is a row token or a nonempty list of row tokens")
    if "negate" in row and (row.get("mode") != "log" or type(row["negate"]) is not bool):
        raise ValueError(f"{name}: negate (true/false) applies to log-mode growth rows")
    if "tolerance" in row:
        t = row["tolerance"]
        if row.get("type") != "check" or isinstance(t, bool) or not isinstance(t, (int, float)) or t <= 0:
            raise ValueError(f"{name}: tolerance is a positive number on check rows")
    if "required_where" in row and (row.get("type") != "check" or not isinstance(row["required_where"], str)
                                    or not re.fullmatch(r"([A-Za-z0-9_]+:)?[A-Za-z0-9_]+", row["required_where"])):
        raise ValueError(f"{name}: required_where is a row token ('SHORT:row_id' or 'row_id') on check rows")
    if row.get("type", "input") == "input" and row.get("period_expr"):
        clash = set(row["period_expr"]) & set((row.get("values") or {}))
        if clash:
            raise ValueError(f"{name}: period_expr and values both set at {sorted(clash)}")
    for field, kind in (("period_expr", ("calc", "check", "input")),
                        ("period_ref", ("link",))):
        if row.get(field) and row.get("type") not in kind:
            raise ValueError(f"{name}: {field} is only valid for {kind}")
        for value in row.get(field, {}).values():
            if value is not None and (not isinstance(value, str) or not value.strip()):
                raise ValueError(f"{name}: {field} values must be nonempty strings or null")
    if row.get("missing_policy", "zero") not in ("strict", "zero"):
        raise ValueError(f"{name}: missing_policy must be strict or zero")


def period_expression(row, label, interim_labels):
    default = row.get("expr_q") if label in interim_labels and row.get("expr_q") else row.get("expr")
    return row.get("period_expr", {}).get(label, default)


def on_old_basis(change, label, annual_order, q_order):
    """True when `label` sits on the definition BEFORE this change."""
    if label in annual_order:
        t, order = change.get("old_basis_through"), annual_order
    elif label in q_order:
        t, order = change.get("old_basis_through_q"), q_order
    else:
        return False
    if t is None:
        return False
    if t == "all":
        return True
    return order[label] <= order[t]


def old_basis_indexes(changes, label, annual_order, q_order):
    return [k for k, ch in enumerate(changes or [])
            if on_old_basis(ch, label, annual_order, q_order)]


def crossing_indexes(changes, label, prev_label, annual_order, q_order):
    """Changes that fall BETWEEN prev_label and label (prev on the
    earlier definition, label on the later one)."""
    return [k for k, ch in enumerate(changes or [])
            if on_old_basis(ch, prev_label, annual_order, q_order)
            and not on_old_basis(ch, label, annual_order, q_order)]


def resolve_definition_changes(rows, short, row, _seen=None):
    """(owner_short, owner_row, changes) for a row: its own
    definition_changes; else the row named by same_basis_as; else, for
    growth_yoy, the source row; else, for a single-ref link, the
    target. (None, None, []) when the row has none."""
    seen = set() if _seen is None else _seen
    key = (short, row.get("id"))
    if key in seen:
        raise ValueError(f"definition-change reference cycle at {short}:{row.get('id')}")
    seen.add(key)
    if row.get("definition_changes"):
        return short, row, row["definition_changes"]
    target = None
    if isinstance(row.get("same_basis_as"), list):
        # a ratio or product of several rows: every operand's definition
        # changes apply (union); no single owner, so no first-reported memo
        union, ids = [], set()
        for t in row["same_basis_as"]:
            ts, tid = t.split(":") if ":" in t else (short, t)
            trow = rows.get((ts, tid))
            if trow is None:
                raise ValueError(f"{short}:{row.get('id')}: basis reference {t!r} is not a row")
            for c in resolve_definition_changes(rows, ts, trow, set(seen))[2]:
                if id(c) not in ids:
                    ids.add(id(c))
                    union.append(c)
        return None, None, union
    if row.get("same_basis_as"):
        target = row["same_basis_as"]
    elif row.get("type") == "growth_yoy" and row.get("of"):
        target = row["of"]
    elif row.get("type") == "link" and row.get("ref") and not row.get("period_ref"):
        target = row["ref"]
    if not target:
        return None, None, []
    tshort, tid = target.split(":") if ":" in target else (short, target)
    trow = rows.get((tshort, tid))
    if trow is None:
        raise ValueError(f"{short}:{row.get('id')}: basis reference {target!r} is not a row")
    return resolve_definition_changes(rows, tshort, trow, seen)


def direct_definition_owner(rows, short, row, _seen=None):
    """(short, row) owning the changes when they come from the row
    itself or through single-ref links only; None otherwise. Only then
    is the owner's first-reported memo the same quantity as this row."""
    seen = set() if _seen is None else _seen
    if (short, row.get("id")) in seen:
        return None
    seen.add((short, row.get("id")))
    if row.get("definition_changes"):
        return short, row
    if (row.get("type") == "link" and row.get("ref") and not row.get("period_ref")
            and not row.get("same_basis_as")):
        t = row["ref"]
        ts, tid = t.split(":") if ":" in t else (short, t)
        trow = rows.get((ts, tid))
        return direct_definition_owner(rows, ts, trow, seen) if trow else None
    return None


def lookback_crossing(rows, short, expr, label, annual, quarterly):
    """Changes crossed by an @-n token: the token reads a row whose
    definition differs between `label` and the period it looks back
    to. Returns (row label, change) or None."""
    ao = {l: i for i, l in enumerate(annual)}
    qo = {l: i for i, l in enumerate(quarterly)}
    seq = annual if label in ao else quarterly
    if label not in seq:
        return None
    idx = seq.index(label)
    for m in TOKEN_RE.finditer(expr or ""):
        off = int(m.group(3)[2:]) if m.group(3) else 0
        if not off or idx - off < 0:
            continue
        ts = m.group(1).rstrip(":") if m.group(1) else short
        trow = rows.get((ts, m.group(2)))
        if trow is None:
            continue
        _o, _r, changes = resolve_definition_changes(rows, ts, trow)
        cross = crossing_indexes(changes, label, seq[idx - off], ao, qo)
        if cross:
            return trow.get("label", trow.get("id")), changes[cross[-1]]
    return None


def basis_periods_text(change):
    parts = []
    t = change.get("old_basis_through")
    if t == "all":
        parts.append("all annual columns")
    elif t:
        parts.append(f"{t} and earlier")
    tq = change.get("old_basis_through_q")
    if tq == "all":
        parts.append("all interim columns")
    elif tq:
        parts.append(f"interim columns through {tq}")
    return "; ".join(parts)


def sanitize_sheet_name(name):
    name = re.sub(r"[\[\]:*?/\\]", "-", name)
    return name[:31]


class Layout:
    """Shared column layout for every statement sheet."""

    def __init__(self, periods):
        self.annual = periods.get("annual", [])
        self.quarterly = periods.get("quarterly", [])
        self.scrap_n = int(periods.get("scrap_cols", 5))
        # interim periods per fiscal year in the quarterly block:
        # 4 (quarters, default) or 2 (semiannual halves). Drives y/y
        # growth comparisons so a half compares to the prior-year half.
        self.interim_n = int(periods.get("interim_per_year", 4))
        self.col_of = {}
        c = DATA_START_COL
        for p in self.annual:
            self.col_of[p["label"]] = c
            c += 1
        self.scrap_cols = list(range(c, c + self.scrap_n))
        c += self.scrap_n
        for p in self.quarterly:
            self.col_of[p["label"]] = c
            c += 1
        self.last_col = c - 1
        self.annual_labels = [p["label"] for p in self.annual]
        self.quarterly_labels = [p["label"] for p in self.quarterly]
        self.all_labels = self.annual_labels + self.quarterly_labels
        self.order = {lbl: i for i, lbl in enumerate(self.all_labels)}
        self.annual_order = {l: i for i, l in enumerate(self.annual_labels)}
        self.q_order = {l: i for i, l in enumerate(self.quarterly_labels)}
        self.label_at_col = {c: l for l, c in self.col_of.items()}

    def col_back(self, col, n):
        """Resolve an @-n offset WITHIN the column's own period
        sequence: annual columns walk earlier annual columns, interim
        columns walk earlier interim columns. Physical column
        arithmetic is forbidden — one column left of the first annual
        column is the notes column, and one column left of the first
        interim column is a scratch column, and a reference into
        either produces an Excel error or a plausible but wrong
        number. When the sequence has no such predecessor, raise
        OffsetUnavailable so the referencing cell stays blank."""
        label = self.label_at_col.get(col)
        if label is None:
            raise OffsetUnavailable(f"column {col} is not a period column")
        if label in self.annual_order:
            i = self.annual_order[label] - n
            if i < 0:
                raise OffsetUnavailable(
                    f"{label} has no @-{n} predecessor in the annual "
                    "sequence")
            return self.col_of[self.annual_labels[i]]
        j = self.q_order[label] - n
        if j < 0:
            raise OffsetUnavailable(
                f"{label} has no @-{n} predecessor in the interim "
                "sequence")
        return self.col_of[self.quarterly_labels[j]]

    def spec_in_span(self, spec, label):
        """Period-applicability spans with SEPARATE annual and interim
        sides — worksheet column position (annual-left, quarterly-right)
        is NOT reporting-period order, so a single column-ordered span
        cannot express an era break that falls inside the interim window.

        Keys on a row or a block's 'periods':
          min_label / max_label — bound the ANNUAL columns; must be
              annual labels.
          min_q / max_q         — bound the INTERIM (quarterly/half)
              columns; must be interim labels.
        Interim columns with NO min_q/max_q: included when the spec has
        no max_label (open-ended disclosure), EXCLUDED when max_label is
        present (annual-only notes; an era closed before the interim
        window). An era whose break falls inside the interim window
        states its interim side explicitly (e.g. earlier era
        max_label FY2024 + max_q 2Q24; latest era min_label FY2025 +
        min_q 1Q25) — membership comes from the documented source
        presentations, never from column position or a calendar guess.
        """
        if "applicable_periods" in spec and label not in spec["applicable_periods"]:
            return False
        mn, mx = spec.get("min_label"), spec.get("max_label")
        mnq, mxq = spec.get("min_q"), spec.get("max_q")
        for b, name in ((mn, "min_label"), (mx, "max_label")):
            if b is not None and b not in self.annual_order:
                raise ValueError(
                    f"{name}={b!r} is not an annual label — annual-side "
                    "bounds take annual labels; use min_q/max_q for the "
                    "interim side")
        for b, name in ((mnq, "min_q"), (mxq, "max_q")):
            if b is not None and b not in self.q_order:
                raise ValueError(
                    f"{name}={b!r} is not an interim label")
        if label in self.annual_order:
            o = self.annual_order[label]
            if mn is not None and o < self.annual_order[mn]:
                return False
            if mx is not None and o > self.annual_order[mx]:
                return False
            return True
        o = self.q_order[label]
        if mnq is not None or mxq is not None:
            if mnq is not None and o < self.q_order[mnq]:
                return False
            if mxq is not None and o > self.q_order[mxq]:
                return False
            return True
        return mx is None

    def in_span(self, row, label):
        return self.spec_in_span(row, label)

    def end_of(self, label):
        for p in self.annual + self.quarterly:
            if p["label"] == label:
                return p.get("end", "")
        return ""


def sheet_displays(sheet):
    """Resolve each block's DISPLAY role. Every top-level block renders
    as ONE numbered section (title band + rows) — the roles govern
    what a block MAY contain, its position, and its behavior, not
    whether it gets a band:
      * "statement" (role "filed", open span): the face — one section
        holding the COMPLETE continuous statement, its internal stages
        expressed as label/indent/style rows, never separate sections.
      * "era" (role "filed", closed span, on a sheet that also has a
        face): a clearly dated earlier-presentation section below the
        face; its rows are outline-grouped (collapsible).
      * "schedule" (role "analysis"; or closed filed blocks on sheets
        with no face, such as BS Detail note tables): a supporting
        section — per-share data, bridges, ratios, KPI groups — always
        OUTSIDE the statement, after it.
    Explicit "display" overrides the derivation. IDENTITY IS
    POSITION-INDEPENDENT: a block's classification never depends on
    where it currently sits, so the assembly-order check can then
    validate position honestly (position must never launder
    identity). A sheet that carries only supporting note schedules —
    `"notes": true`, or the documented BS-Detail short "BSD" —
    classifies EVERY block "schedule", whatever its disclosure
    frequency or period cutoffs: that is the only place the
    era/statement inference is switched off, and it is switched off
    by the sheet's declared PURPOSE, never by block order. Monthly
    blocks (a "months" grid of their own) are always schedules. On
    ordinary statement sheets the repair-7 semantics hold: an open
    filed block is the face ("statement"); a closed filed block is
    an "era" when the sheet also carries a face, and a "schedule"
    when it does not."""
    blocks = sheet.get("blocks", [])
    notes_sheet = bool(sheet.get("notes")) or sheet.get("short") == "BSD"
    disp = []
    for b in blocks:
        d = b.get("display")
        if d is not None:
            if d not in ("statement", "era", "schedule"):
                raise ValueError(f"unknown block display {d!r} — use "
                                 "statement, era, or schedule")
            disp.append(d)
            continue
        if b.get("months"):
            disp.append("schedule")
            continue
        if notes_sheet or b.get("role", "filed") != "filed":
            disp.append("schedule")
            continue
        span = b.get("periods") or {}
        closed = (span.get("max_label") is not None
                  or span.get("max_q") is not None)
        disp.append("closed_filed" if closed else "statement")
    has_face = any(x == "statement" for x in disp)
    return [("era" if has_face else "schedule") if x == "closed_filed"
            else x for x in disp]


def row_style(row):
    """Display style of a row (see Builder.style_of)."""
    kind, s = row.get("type", "input"), row.get("style")
    if s is not None:
        if s not in ROW_STYLES:
            raise ValueError(f"unknown row style {s!r} — use one of " + ", ".join(sorted(ROW_STYLES)))
        return s
    if kind == "subtotal":
        return "subtotal"
    if kind == "label":
        return "category"
    return "memo" if row.get("memo") else "detail"


def hidden_row(row):
    return (row.get("type") == "check" or bool(row.get("basis_memo_of"))
            or bool(row.get("collapsed")))


def is_caption(row):
    """A bold caption inside a section ("Income tax"); a memo sentence is none."""
    return row.get("type") == "label" and row_style(row) == "category"


def sheet_plan(sheet):
    """SINGLE AUTHORITY for statement-sheet row placement — used by
    build_registry (references), write_statement (rendering), and
    imported by workbook_check.walk_rows (verification), so the three
    can never disagree about where a row sits.

    Layout (the HWM reference hierarchy): an opt-in compact contents
    index at the top (three columns of links), then every top-level
    block as ONE numbered section — a single title band followed by its
    rows. The face statement is exactly one such section holding the
    COMPLETE continuous statement (its internal stages are
    label/indent/style rows, never separate sections); each
    earlier-presentation era and each supporting schedule (per-share,
    bridges, ratios, KPI groups) is its own numbered section. One blank
    row follows every block, and a 10 pt gap stands above a caption
    that follows figures.

    Returns (ops, displays, anchor, end_row): ops are
    ("contents", row, [all block indexes], links per column),
    ("gap", row, block_index or None, hidden),
    ("bar", row, block_index, section_number), ("mhdr", row, block_index)
    and ("row", row, block_index, row_dict); anchor[i] is block i's
    title-band row."""
    blocks = sheet.get("blocks", [])
    displays = sheet_displays(sheet)
    ops = []
    anchor = [None] * len(blocks)
    r = DATA_START_ROW
    if sheet.get("contents") and blocks:
        per = -(-len(blocks) // len(CONTENTS_COLS))
        ops.append(("gap", r, None, False))
        ops.append(("contents", r + 1, list(range(len(blocks))), per))
        r += per + 2
    for bi, block in enumerate(blocks):
        ops.append(("bar", r, bi, bi + 1))
        anchor[bi] = r
        r += 1
        if block.get("months"):
            ops.append(("mhdr", r, bi))  # month-column header row
            r += 1
        before = "bar"
        for row in block.get("rows", []):
            if is_caption(row) and before == "row":
                ops.append(("gap", r, bi, hidden_row(row)))
                r += 1
            ops.append(("row", r, bi, row))
            r += 1
            before = ("spacer" if row.get("type") == "spacer" else
                      "caption" if is_caption(row) else "row")
        r += 1  # blank row after each block
    return ops, displays, anchor, r


BRACKET = re.compile(r"^(.*?\S)\s*\(([^()]*(?:\([^()]*\)[^()]*)*)\)$")


def label_look(row):
    """(font size, bold) of a row's label."""
    if row.get("type") == "check":
        return look.TINY, False
    style = row_style(row)
    return (look.SMALL if style == "memo" else look.SIZE,
            style in ("category", "subtotal", "total") or bool(row.get("bold") or row.get("key")))


def shown_labels(sheet):
    """What column A shows: ({worksheet row: label}, {block index: bracket moved to the band}).

    1. A bracket that at least three rows and 75% of a section share ("(people)", "(% of total revenues)") moves to
       the section band. 2. A label more than 12% too long for column A keeps only the first part of its bracket, or
    loses the bracket — only when the label stays unique on the sheet and no unit is lost ("per ton", "$", "% y/y").
    The full label stays in model.json, in the hover note and on the LABELS_SHEET."""
    blocks = sheet.get("blocks", [])
    per_block = collections.defaultdict(list)
    for op in sheet_plan(sheet)[0]:
        if op[0] == "row" and op[3].get("type", "input") not in ("spacer", "label"):
            per_block[op[2]].append((op[1], op[3]))
    labels, shared = {}, {}
    for bi, rows in per_block.items():
        full = [str(row.get("label") or "") for _r, row in rows]
        new = list(full)
        ends = collections.Counter(m[2] for m in map(BRACKET.match, full) if m)
        if ends and not blocks[bi].get("months"):
            text, n = ends.most_common(1)[0]
            if n >= 3 and n >= .75 * len(rows):
                new = [BRACKET.match(t)[1] if t.endswith(f"({text})") and BRACKET.match(t) else t for t in full]
                if len(set(new)) == len(set(full)):
                    shared[bi] = text
                else:
                    new = list(full)
        labels.update({r: t for (r, _row), t in zip(rows, new)})
    count = collections.Counter(labels.values())
    for rows in per_block.values():
        for r, row in rows:
            t = labels[r]
            size, bold = label_look(row)
            space = look.room(look.LABEL_WIDTH) - 9 * int(row.get("indent") or 0)
            m = BRACKET.match(t)
            if not m or look.px(t, size, bold) <= space * 1.12:
                continue
            first = re.split(r"[;,] ", m[2])[0].strip()
            short = f"{m[1]} ({first})" if first != m[2] else None
            if short and look.px(short, size, bold) <= space * 1.12 and not count[short]:
                new = short
            elif not count[m[1]] and not re.search(r"\bper \w|\$|€|£|% y/y", m[2]):
                new = m[1]
            else:
                continue
            count[t] -= 1
            count[new] += 1
            labels[r] = new
    return labels, shared


def build_registry(model):
    """Pass 1: assign a worksheet row number to every statement row id, so
    formulas can reference rows on sheets defined later in the file."""
    registry = {}       # short -> {row_id: row_number}
    sheet_names = {}    # short -> final sheet name
    block_rows = {}     # short -> anchor row of each block
    for sheet in model["sheets"]:
        if sheet.get("kind") != "statement":
            continue
        short = sheet["short"]
        registry[short] = {}
        sheet_names[short] = sanitize_sheet_name(sheet["name"])
        ops, _displays, anchor, _end = sheet_plan(sheet)
        block_rows[short] = anchor
        for op in ops:
            if op[0] != "row":
                continue
            rid = op[3].get("id")
            if rid:
                if rid in registry[short]:
                    raise ValueError(f"duplicate row id '{short}:{rid}'")
                registry[short][rid] = op[1]
    return registry, sheet_names, block_rows


class Builder:
    def __init__(self, model):
        self.model = model
        self.layout = Layout(model["periods"])
        self.registry, self.sheet_names, self.block_rows = build_registry(model)
        self.rows = {(s["short"], row["id"]): row
                     for s in model["sheets"] if s.get("kind") == "statement"
                     for block in s.get("blocks", []) for row in block.get("rows", [])
                     if row.get("id")}
        if any(sanitize_sheet_name(s["name"]) in (ROW_MAP_SHEET, CHECKS_SHEET) for s in model["sheets"]):
            raise ValueError(f"reserved worksheet names: {ROW_MAP_SHEET!r}, {CHECKS_SHEET!r}")
        self._check_plan, self._table_rows = None, {}
        for s in model["sheets"]:
            if s.get("kind") == "table":
                if "rows" in s:
                    raise ValueError(f"{s['name']}: table sheets use 'table', not 'rows'; move the table rows into the 'table' list")
                if not isinstance(s.get("table"), list):
                    raise ValueError(f"{s['name']}: kind 'table' requires a 'table' list")
            for block in s.get("blocks", []):
                for row in block.get("rows", []):
                    validate_row_options(row, block.get("months") or self.layout.all_labels)
        # monthly blocks: (short, row_id) -> (ordered month labels,
        # worksheet row). Monthly rows live on their OWN month-column
        # grid; only "monthly_rollup" rows may read them.
        self.monthly_rows = {}
        for sheet in model["sheets"]:
            if sheet.get("kind") != "statement":
                continue
            for block in sheet.get("blocks", []):
                months = block.get("months")
                if not months:
                    continue
                if len(months) != len(set(months)):
                    raise ValueError(
                        f'duplicate month labels in block '
                        f'{block.get("title", "?")!r}')
                for row in block.get("rows", []):
                    if row.get("id"):
                        self.monthly_rows[(sheet["short"], row["id"])] = (
                            months,
                            self.registry[sheet["short"]][row["id"]])
        self.validate_value_spans()
        self.validate_definition_changes()
        self.wb = Workbook()
        look.default_font(self.wb)
        self.wb.remove(self.wb.active)
        own = look.model_words(model)
        self.block_text, self.shown, self.keys = {}, {}, {}
        for s in model["sheets"]:
            if s.get("kind") != "statement":
                continue
            labels, shared = shown_labels(s)
            self.shown[s["short"]] = labels
            self.keys[s["short"]] = self.key_ids(s)
            for bi, (block, (title, basis)) in enumerate(zip(s.get("blocks", []), look.section_titles(s, own))):
                parts = [x.strip() for x in shared.get(bi, "").split(";") if x.strip() and x.strip().lower() not in basis.lower()]
                if parts and not title.lower().startswith("year-to-date"):
                    basis = "; ".join([basis] * bool(basis) + parts)
                self.block_text[id(block)] = (title, basis[:1].upper() + basis[1:])
        import front_page
        self.sheets = front_page.all_sheets(self)      # the model's sheets, the Charts and the Definition Changes

    def key_ids(self, sheet):
        """Row ids of the key totals of a sheet: rows marked "key"; without any mark, rows with style "total" and the
        rows named in model["key_rows"] (at most KEYS_PER_BLOCK per section)."""
        rows = [(bi, row) for bi, b in enumerate(sheet.get("blocks", [])) for row in b.get("rows", []) if row.get("id")]
        if any(row.get("key") for _bi, row in rows):
            return {row["id"] for _bi, row in rows if row.get("key")}
        named = {t.split(":", 1)[1] for t in self.model.get("key_rows") or [] if t.startswith(sheet["short"] + ":")}
        out, n = set(), collections.Counter()
        for bi, row in rows:
            if (row["id"] in named or row_style(row) == "total") and not hidden_row(row) and n[bi] < KEYS_PER_BLOCK:
                out.add(row["id"])
                n[bi] += 1
        return out

    def label_of(self, short, r, row):
        """The label column A shows for a row (see shown_labels)."""
        return self.shown.get(short, {}).get(r, row.get("label", "") or "")

    def validate_value_spans(self):
        """A transcribed value outside its row's (or its filed block's)
        period span is a contradiction: the span says the line does not
        exist in that period, the value says it was filed there. Refuse
        to build instead of silently dropping the value — the silent
        drop is exactly how an era's old quarters vanish and interim
        periods default to the latest era when max_q/min_q is missing.
        The interim boundary comes from the source disclosures (the
        first interim filing under the new presentation), never from
        the annual bound."""
        L = self.layout
        bad = []
        for sheet in self.model["sheets"]:
            if sheet.get("kind") != "statement":
                continue
            for block in sheet.get("blocks", []):
                months = block.get("months")
                if months:
                    # monthly blocks: values keyed by the block's own
                    # month labels; input/label/spacer rows only —
                    # roll-ups and ratios live on the fiscal grid
                    for row in block.get("rows", []):
                        name = f'{sheet["short"]}:' \
                               f'{row.get("id") or row.get("label", "?")}'
                        if row.get("type", "input") not in (
                                "input", "label", "spacer"):
                            bad.append(f"{name}: monthly blocks hold "
                                       "input rows (plus label/spacer) "
                                       "only — build monthly_rollup and "
                                       "ratio rows on the fiscal grid")
                        for lbl in (row.get("values") or {}):
                            if lbl not in months:
                                bad.append(
                                    f"{name} has a value keyed "
                                    f"{lbl!r} that is not in the "
                                    "block's 'months' list — never "
                                    "silently discarded")
                    continue
                bspan = block.get("periods")
                filed = block.get("role", "filed") == "filed"
                for row in block.get("rows", []):
                    if row.get("type") == "monthly_rollup":
                        name = f'{sheet["short"]}:' \
                               f'{row.get("id") or row.get("label", "?")}'
                        for k in (row.get("map") or {}):
                            if k not in L.col_of:
                                bad.append(
                                    f"{name}: monthly_rollup map "
                                    f"destination {k!r} is not a "
                                    "fiscal-period label on this "
                                    "model's grid — unknown keys are "
                                    "never silently ignored; use the "
                                    "grid's own label (e.g. '1Q25', "
                                    "not '1Q2025')")
                    if row.get("type") == "label" and row.get("values"):
                        bad.append(
                            f'{sheet["short"]}:{row.get("label", "?")} is '
                            "a label (caption) row but carries values — "
                            "captions never hold numbers")
                    if row.get("type", "input") != "input":
                        continue
                    name = f'{sheet["short"]}:' \
                           f'{row.get("id") or row.get("label", "?")}'
                    for lbl in (row.get("values") or {}):
                        if lbl not in L.col_of:
                            bad.append(
                                f"{name} has a value keyed {lbl!r} that "
                                "cannot be rendered on the period grid "
                                "— off-grid data (monthly KPIs, "
                                "out-of-window periods) is never "
                                "silently discarded: use a monthly "
                                "block, a table sheet, or fix the "
                                "label")
                            continue
                        if not L.in_span(row, lbl):
                            bad.append(f"{name} has a value at {lbl} "
                                       "outside the row's own span")
                        elif (filed and bspan
                              and row.get("role") != "analysis"
                              and not row.get("continuous")
                              and not L.spec_in_span(bspan, lbl)):
                            bad.append(
                                f"{name} has a value at {lbl} outside its "
                                f"filed block's 'periods' span "
                                f"({block.get('title', 'untitled block')!r})")
        if bad:
            raise ValueError(
                "value(s) recorded outside their period span — a value is "
                "never silently dropped and a period must never default "
                "to the latest era. Fix the span, not the data: if the "
                "era filed these interim periods, set min_q/max_q at the "
                "boundary established from the source disclosures.\n  "
                + "\n  ".join(bad))

    def validate_definition_changes(self):
        """Definition changes are presentation facts with sources: every
        entry names its earlier and current definitions, the periods on
        the earlier one, and where it was disclosed. Memo rows for
        first-reported values hold only restated overlap periods."""
        L = self.layout
        ao, qo = L.annual_order, L.q_order
        memo_owner, named = {}, set()
        bad = []
        for sheet in self.model["sheets"]:
            if sheet.get("kind") != "statement":
                continue
            short = sheet["short"]
            for block in sheet.get("blocks", []):
                for row in block.get("rows", []):
                    name = f'{short}:{row.get("id") or row.get("label", "?")}'
                    kind = row.get("type", "input")
                    if block.get("months") and (row.get("definition_changes") or row.get("same_basis_as")):
                        bad.append(f"{name}: definition changes are not supported in monthly blocks; "
                                   "mark the monthly_rollup or ratio row on the fiscal grid")
                    if kind == "growth_yoy" and (row.get("definition_changes") or row.get("same_basis_as")):
                        bad.append(f"{name}: growth rows inherit their source row's changes; "
                                   "do not set definition_changes/same_basis_as on them")
                    if kind == "input" and row.get("period_expr"):
                        for lbl in row["period_expr"]:
                            if lbl in L.col_of and not L.in_span(row, lbl):
                                bad.append(f"{name}: period_expr at {lbl} is outside the row's span")
                    if "collapsed" in row and type(row["collapsed"]) is not bool:
                        bad.append(f"{name}: collapsed must be true/false")
                    if row.get("printed_growth_of"):
                        g = self.rows.get((short, row["printed_growth_of"]))
                        if kind != "input" or g is None or g.get("type") != "growth_yoy":
                            bad.append(f"{name}: printed_growth_of names the calculated growth_yoy row; "
                                       "the printed row is an input row")
                    if row.get("basis_memo_of"):
                        if kind != "input":
                            bad.append(f"{name}: a basis memo row must be an input row")
                        if (short, row["basis_memo_of"]) not in self.rows:
                            bad.append(f"{name}: basis_memo_of names no row on this sheet")
                        memo_owner[(short, row.get("id"))] = row["basis_memo_of"]
                    if row.get("same_basis_as"):
                        sba = row["same_basis_as"]
                        for t in (sba if isinstance(sba, list) else [sba]):
                            ts, tid = t.split(":") if ":" in t else (short, t)
                            if (ts, tid) not in self.rows:
                                bad.append(f"{name}: same_basis_as {t!r} is not a row")
                        if row.get("definition_changes"):
                            bad.append(f"{name}: use definition_changes OR same_basis_as, not both")
                    for opt in ("positive", "gate"):
                        for t in row.get(opt) or []:
                            ts, tid = t.split(":") if ":" in t else (short, t)
                            if (ts, tid) not in self.rows:
                                bad.append(f"{name}: {opt} {t!r} is not a row")
                    changes = row.get("definition_changes")
                    if changes is None:
                        continue
                    if kind in ("label", "spacer", "check", "monthly_rollup"):
                        bad.append(f"{name}: definition_changes are for value rows")
                        continue
                    if not isinstance(changes, list) or not changes:
                        bad.append(f"{name}: definition_changes must be a nonempty list")
                        continue
                    prev = {"a": -1, "q": -1}
                    for k, ch in enumerate(changes):
                        tag = f"{name} change {k + 1}"
                        if not isinstance(ch, dict):
                            bad.append(f"{tag}: must be an object")
                            continue
                        for f in ("old", "new", "source"):
                            if not isinstance(ch.get(f), str) or not ch[f].strip():
                                bad.append(f"{tag}: '{f}' must be nonempty text")
                        for f in ("old_basis_through", "old_basis_through_q"):
                            if f not in ch:
                                bad.append(f"{tag}: '{f}' is required (a label, \"all\", or null)")
                        a, q = ch.get("old_basis_through"), ch.get("old_basis_through_q")
                        if a not in (None, "all") and a not in ao:
                            bad.append(f"{tag}: old_basis_through {a!r} is not an annual label")
                            continue
                        if q not in (None, "all") and q not in qo:
                            bad.append(f"{tag}: old_basis_through_q {q!r} is not an interim label")
                            continue
                        if a is None and q is None:
                            bad.append(f"{tag}: no column is on the earlier definition — "
                                       "a change before the window needs no entry")
                        na = -1 if a is None else (10 ** 6 if a == "all" else ao[a])
                        nq = -1 if q is None else (10 ** 6 if q == "all" else qo[q])
                        if na < prev["a"] or nq < prev["q"]:
                            bad.append(f"{tag}: list changes oldest first (earlier-definition "
                                       "spans must not shrink)")
                        prev = {"a": na, "q": nq}
                        mid = ch.get("old_basis_row")
                        if mid is None:
                            continue
                        mrow = self.rows.get((short, mid))
                        if mrow is None or mrow.get("basis_memo_of") != row.get("id"):
                            bad.append(f"{tag}: old_basis_row {mid!r} must be an input row on this "
                                       f"sheet with basis_memo_of = {row.get('id')!r}")
                            continue
                        if (short, mid) in named:
                            bad.append(f"{tag}: old_basis_row {mid!r} is already used by another "
                                       "change — use one memo row per change")
                        named.add((short, mid))
                        for lbl in (mrow.get("values") or {}):
                            if lbl in L.col_of and on_old_basis(ch, lbl, ao, qo):
                                bad.append(f"{short}:{mid}: value at {lbl} — that period is already "
                                           "on the earlier definition in the main row; memo rows "
                                           "hold first-reported values only for restated periods")
        for (short, mid), owner in memo_owner.items():
            if (short, mid) in named:
                continue
            bad.append(f"{short}:{mid}: basis memo row is not named by any "
                       f"definition change on {owner!r}")
        if bad:
            raise ValueError("definition-change errors:\n  " + "\n  ".join(bad))

    def changes_for(self, short, row):
        return resolve_definition_changes(self.rows, short, row)

    def growth_break(self, short, row, label):
        """For a growth_yoy cell whose comparison crosses a definition
        change: ("old", owner_short, memo_id) when the first-reported
        value at `label` exists (both periods then on the earlier
        definition), ("nm", change) when it does not, None when the
        comparison does not cross a change."""
        L = self.layout
        if label in L.annual_labels:
            i = L.annual_labels.index(label)
            if i == 0:
                return None
            prev = L.annual_labels[i - 1]
        else:
            j = L.quarterly_labels.index(label)
            if j < L.interim_n:
                return None
            prev = L.quarterly_labels[j - L.interim_n]
        source = self.rows.get((short, row.get("of")))
        if source is None:
            return None
        oshort, orow, changes = self.changes_for(short, source)
        cross = crossing_indexes(changes, label, prev, L.annual_order, L.q_order)
        if not cross:
            return None
        direct = direct_definition_owner(self.rows, short, source)
        if len(cross) == 1 and direct is not None and direct[1] is orow:
            # the memo holds first-reported values of THIS quantity only
            # when the growth source is the changed row itself (or a
            # plain link to it) — never a same_basis_as dependant
            ch = changes[cross[0]]
            mid = ch.get("old_basis_row")
            if mid and (self.rows[(oshort, mid)].get("values") or {}).get(label) is not None:
                return ("old", oshort, mid, prev, ch)
        return ("nm", prev, changes[cross[-1]])

    def lookback_note(self, short, row, label):
        """(row label, change) when a calc/check cell's @-n token crosses
        a definition change and no explicit period_expr handles it."""
        if str((row.get("basis_override") or {}).get(label, "")).strip():
            return None   # a deliberate, explained comparison across the change
        if row.get("type", "input") == "input":
            expr = (row.get("period_expr") or {}).get(label)
        else:
            expr = period_expression(row, label, self.layout.quarterly_labels)
        return lookback_crossing(self.rows, short, expr, label,
                                 self.layout.annual_labels, self.layout.quarterly_labels)

    # ----------------------------------------------------------- helpers --
    def ref(self, cur_short, token_sheet, row_id, col, offset=0):
        short = (token_sheet or cur_short).rstrip(":") if token_sheet else cur_short
        if short not in self.registry or row_id not in self.registry[short]:
            raise ValueError(f"unknown row reference '{short}:{row_id}'")
        if (short, row_id) in self.monthly_rows:
            raise ValueError(
                f"'{short}:{row_id}' is a monthly-block row — its "
                "columns are month columns, not the period grid; read "
                "it through a monthly_rollup row, never a {{token}}")
        r = self.registry[short][row_id]
        if offset:
            # @-n stays INSIDE the same annual or interim sequence
            # (raises OffsetUnavailable at the sequence edge) — never
            # physical column arithmetic, which crosses into the notes
            # or scratch columns. Same semantics as verify_model's
            # Evaluator.eval_expr.
            col = self.layout.col_back(col, offset)
        cell = f"{get_column_letter(col)}{r}"
        if short != cur_short:
            # quote_sheetname doubles any apostrophe in the sheet name
            # ("Women's Health" -> 'Women''s Health') — hand-built
            # quoting silently produced #VALUE! references
            return f"{quote_sheetname(self.sheet_names[short])}!{cell}"
        return cell

    def translate(self, expr, cur_short, col):
        def sub(m):
            sheet_tok, rid, off = m.group(1), m.group(2), m.group(3)
            offset = int(off[2:]) if off else 0
            return self.ref(cur_short, sheet_tok, rid, col, offset)
        return "=" + TOKEN_RE.sub(sub, expr)

    @staticmethod
    def style_of(row, kind):
        """Display style — presentation semantics, decoupled from the
        calculation type. Defaults keep untyped rows looking right:
        subtotal rows read as subtotals, label rows as category
        captions, memo rows as memos."""
        return row_style(row if kind == row.get("type", "input") else dict(row, type=kind))

    def font_for(self, row, kind, style="detail", key=False):
        if kind == "check":
            return F_CHECK_AMBER if row.get("expect_nonzero") else F_CHECK_OK
        if style == "memo" or row.get("memo"):
            return F_MEMO
        bold = key or style in ("subtotal", "total") or row.get("bold", False)
        if kind == "input":
            return F_INPUT_BOLD if bold else F_INPUT
        if kind == "link":
            return F_LINK_BOLD if bold else F_LINK
        return F_FORMULA_BOLD if bold else F_FORMULA

    # ------------------------------------------------------ sheet header --
    def has_cover(self):
        return any(self.is_cover(s) for s in self.model["sheets"])

    def sheet_header(self, ws, sheet, last, units=None):
        """Rows 1 and 2 and the way back to the Cover."""
        co = self.model["company"]
        right = "  |  ".join(x for x in (co.get("name", ""), f'Model date {co["model_date"]}' if co.get("model_date") else "") if x)
        look.title_band(ws, sheet["name"], last, right)
        units = units if units is not None else co.get("units", "$ in millions except per-share data")
        first, *rest = [x.strip() for x in str(units).split("  |  ")]
        c2 = ws.cell(row=2, column=1, value=first)
        c2.font = F_MEMO
        if rest:
            c2.comment = Comment("\n".join(rest), "Model", width=320, height=80)
        if self.has_cover():
            statement = sheet.get("kind") == "statement"
            back = ws.cell(row=SUMMARY_ROW if statement else 3, column=DATA_START_COL + 1 if statement else 1, value="Back to Cover")
            back.hyperlink = "#'Cover'!A1"
            back.font = F_CONTENTS

    def latest_cols(self):
        """Columns of the latest fiscal year and the latest interim period."""
        L = self.layout
        return {L.col_of[x[-1]] for x in (L.annual_labels, L.quarterly_labels) if x}

    def year_starts(self):
        """Interim columns that open a fiscal year (a hairline stands left of them)."""
        L = self.layout
        return {L.col_of[l] for i, l in enumerate(L.quarterly_labels) if i and re.match(r"1[QH]", l)}

    def period_headers(self, ws):
        L = self.layout
        late = self.latest_cols()
        for labels, words in ((L.annual_labels, "FISCAL YEARS"), (L.quarterly_labels, "HALF-YEARS" if L.interim_n == 2 else "QUARTERS")):
            if labels:
                ws.cell(row=2, column=L.col_of[labels[0]], value=words).font = Font(look.TINY, look.MEMO, bold=True)
        if L.scrap_cols:
            ws.cell(row=2, column=L.scrap_cols[0], value="SCRATCH").font = Font(look.TINY, look.FAINT, bold=True)
        for p in L.annual + L.quarterly:
            c = L.col_of[p["label"]]
            for r, v, f in ((HDR_LABEL_ROW, p["label"], F_HDR), (HDR_DATE_ROW, p.get("end", ""), F_DATE)):
                h = ws.cell(row=r, column=c, value=v)
                h.font, h.number_format = f, "@_)"
                h.alignment = Alignment(horizontal="right")
                if c in late:
                    h.fill = FILL_KEY_LATE
            h.border = look.HEAD_RULE

    # -------------------------------------------------- statement sheets --
    def write_statement(self, sheet):
        L = self.layout
        short = sheet["short"]
        ws = self.wb.create_sheet(self.sheet_names[short])
        # a sheet may state its own units line (per-unit analysis sheets)
        self.sheet_header(ws, sheet, L.last_col, units=sheet.get("units"))
        self.period_headers(ws)
        ws.sheet_format.defaultRowHeight = 15  # house standard: 15 pt rows

        ws.column_dimensions["A"].width = look.LABEL_WIDTH
        width = self.number_width(sheet)
        for c in range(DATA_START_COL, L.last_col + 1):
            ws.column_dimensions[get_column_letter(c)].width = look.SCRATCH_WIDTH if c in L.scrap_cols else width

        blocks = sheet.get("blocks", [])
        ops, displays, anchor, end_row = sheet_plan(sheet)
        self.has_notes = False
        self._open_group_rows = {op[1] for op in ops if op[0] == "row"
                                 and not blocks[op[2]].get("months")
                                 and op[3].get("group") and not self.is_hidden_row(op[3])}
        self._late, self._starts = self.latest_cols(), self.year_starts()
        self._down, self._plain_growth = [], bool(sheet.get("plain_growth"))
        monthly_span = set()  # worksheet rows on a month-column grid
        bars = set()
        for op in ops:
            if op[0] == "contents":
                _, r, listed, per = op
                for k, bi in enumerate(listed):
                    row_, col_, formula = self.contents_link(short, r, per, k, bi, blocks[bi], anchor[bi])
                    cell = ws.cell(row=row_, column=col_, value=formula)
                    cell.font = F_CONTENTS
                    cell.alignment = Alignment(horizontal="left")
            elif op[0] == "gap":
                _, r, bi, hide = op
                d = ws.row_dimensions[r]
                d.height = 10
                era = 1 if bi is not None and displays[bi] == "era" else 0
                if hide or era:
                    d.outlineLevel, d.hidden = era + (1 if hide else 0), hide
            elif op[0] == "bar":
                _, r, bi, n = op
                bars.add(r)
                ws.row_dimensions[r - 1].height = 10  # air above the bar
                ws.row_dimensions[r].height = 15  # section bars: 15 pt
                for c in range(1, L.last_col + 1):
                    ws.cell(row=r, column=c).fill = FILL_TITLE
                t = ws.cell(row=r, column=1, value=self.block_title(n, blocks[bi]))
                t.font = F_SECTION
                basis = self.block_basis(blocks[bi])
                if basis:
                    ws.cell(row=r, column=DATA_START_COL, value=basis).font = F_BASIS
            elif op[0] == "mhdr":
                _, r, bi = op
                # a monthly block's OWN column header — these columns
                # are months, never the fiscal-year grid, and the
                # header row makes that unmistakable
                monthly_span.add(r)
                for i, m in enumerate(blocks[bi]["months"]):
                    h = ws.cell(row=r, column=DATA_START_COL + i, value=m)
                    h.font, h.number_format, h.border = F_HDR, "@_)", look.HEAD_RULE
                    h.alignment = Alignment(horizontal="right")
            else:
                _, r, bi, row = op
                if blocks[bi].get("months"):
                    monthly_span.add(r)
                    self.write_monthly_row(ws, r, row,
                                           blocks[bi]["months"])
                else:
                    self.write_row(ws, short, r, row,
                                   in_era=(displays[bi] == "era"))
        # the latest year and quarter are tinted from the first section to the last row, gaps included
        for r in range(min(bars, default=end_row) + 1, end_row - 1):
            if r not in bars and r not in monthly_span:
                for c in self._late:
                    cell = ws.cell(row=r, column=c)
                    if cell.fill.fill_type is None:
                        cell.fill = FILL_LATE
        if self._down:
            ws.conditional_formatting.add(" ".join(self._down), CellIsRule(operator="lessThan", formula=["0"], font=F_DOWN))
        self.write_check_summary(ws, sheet, ops)
        # source/basis note column: collapsed by default, expandable at will
        if self.has_notes:
            ws.column_dimensions["B"].width = 34
            ws.column_dimensions.group("B", "B", outline_level=1, hidden=True)
        else:
            ws.column_dimensions["B"].width, ws.column_dimensions["B"].hidden = 2, True
        self.print_setup(ws, end_row - 1)
        self.finish_sheet(ws, sheet)

    def contents_link(self, short, r, per, k, bi, block, target):
        """(row, column, formula) of the k-th contents link: three columns, read downwards."""
        tgt = f"#{quote_sheetname(self.sheet_names[short])}!A{target}"
        safe = self.block_title(bi + 1, block).replace('"', '""')
        return r + k % per, CONTENTS_COLS[k // per], f'=HYPERLINK("{tgt}","{safe}")'

    def print_setup(self, ws, last_row):
        """Years on one page, interim periods on the next, labels and header on both."""
        L = self.layout
        parts = [f"{a}1:{get_column_letter(L.col_of[x[-1]])}{last_row}" for a, x in
                 (("A", L.annual_labels), (get_column_letter(L.col_of[L.quarterly_labels[0]]) if L.annual_labels and L.quarterly_labels else "A",
                                           L.quarterly_labels)) if x]
        ws.print_area = parts
        ws.print_title_rows, ws.print_title_cols = f"1:{HDR_DATE_ROW}", "A:A"
        used = 5 + 7 * look.LABEL_WIDTH + max(sum(5 + 7 * (ws.column_dimensions[get_column_letter(L.col_of[l])].width or 9) for l in x)
                                              for x in (L.annual_labels, L.quarterly_labels) if x)
        ws.page_setup.orientation = "landscape"
        ws.page_setup.scale = max(40, min(100, int(100 * 10.3 * 96 / used)))
        self.page_margins(ws)

    def page_margins(self, ws):
        m = ws.page_margins
        m.left = m.right = .35
        m.top, m.bottom, m.footer = .4, .55, .25
        ws.oddFooter.left.text = self.model["company"].get("name", "").replace("&", "&&")
        ws.oddFooter.center.text, ws.oddFooter.right.text = "&A", "&P / &N"

    def values_of(self):
        """verify_model's evaluator over this model, or None (a model with an error is reported by verify_model)."""
        if not hasattr(self, "_values"):
            try:
                from verify_model import Evaluator
                self._values = Evaluator(self.model)
            except Exception:  # noqa: BLE001
                self._values = None
        return self._values

    def value_at(self, short, rid, label):
        ev = self.values_of()
        try:
            v = ev.value(short, rid, label) if ev else None
        except Exception:  # noqa: BLE001
            return None
        return v if isinstance(v, (int, float)) and not isinstance(v, bool) and v == v and abs(v) != float("inf") else None

    def number_width(self, sheet):
        """Period columns as wide as the longest figure needs (never ###), at least look.NUMBER_WIDTH."""
        need, short = 0, sheet["short"]
        for block in sheet.get("blocks", []):
            for row in block.get("rows", []):
                fmt = row.get("fmt", "num")
                if row.get("type") in ("label", "spacer") or not row.get("id") and row.get("type", "input") != "input":
                    continue
                size, bold = label_look(row)
                known = row.get("values") or {}
                for l in block.get("months") or self.layout.all_labels:
                    v = known.get(l)
                    if v is None and row.get("id") and not block.get("months"):
                        v = self.value_at(short, row["id"], l)
                    if isinstance(v, str) and not v.startswith("="):
                        need = max(need, look.px(v, size, bold))
                    if not isinstance(v, (int, float)) or isinstance(v, bool):
                        continue
                    if fmt.startswith("pct") and abs(v) >= 10 and self.is_growth(row):
                        continue                                   # shown as ">999%"
                    text = f'{abs(v) * (100 if fmt.startswith("pct") else 1):,.{DECIMALS.get(fmt, 0)}f}'
                    need = max(need, look.px(text + ("()" if v < 0 else ")") + ("%" if fmt.startswith("pct") else ""), size, bold))
        return max(look.NUMBER_WIDTH, round((need + 6) / 7, 1))

    @staticmethod
    def is_growth(row):
        """A growth rate: shown as ">999%" from ten times on, dark red below zero (not on a sheet marked plain_growth)."""
        return str(row.get("fmt", "num")).startswith("pct") and (
            row.get("type") == "growth_yoy" or bool(row.get("memo")) and "growth" in str(row.get("label", "")).lower())

    def check_rows(self, sheet):
        """([(worksheet row, row dict)] of TESTED check rows, expected-non-zero count)."""
        ops, _d, _a, _e = sheet_plan(sheet)
        blocks = sheet.get("blocks", [])
        tested, exempt = [], 0
        for op in ops:
            if op[0] != "row" or blocks[op[2]].get("months"):
                continue
            row = op[3]
            if row.get("type") != "check":
                continue
            if row.get("expect_nonzero"):
                exempt += 1
            else:
                tested.append((op[1], row))
        return tested, exempt

    def check_sheet_plan(self):
        """Rows of the veryHidden CHECKS_SHEET: one per tested check row,
        grouped by statement sheet in model order. Returns (rows,
        {short: (first, last) sheet-row span or None})."""
        rows, spans, n = [["sheet", "row_id", "failing", "errors", "tested"]], {}, 2
        for sheet in self.model["sheets"]:
            if sheet.get("kind") != "statement":
                continue
            short = sheet["short"]
            q = quote_sheetname(self.sheet_names[short]) + "!"
            tested, _ex = self.check_rows(sheet)
            first = n
            for r, row in tested:
                tol = repr(check_tolerance(row))
                rngs = self.period_ranges(r, q)
                fail = "+".join(f'COUNTIF({g},">"&{tol})+COUNTIF({g},"<"&-{tol})' for g in rngs)
                err = "+".join(f"SUMPRODUCT(--ISERROR({g}))" for g in rngs)
                cnt = "+".join(f"COUNT({g})" for g in rngs)
                rows.append([self.sheet_names[short], row.get("id", ""),
                             "=" + (fail or "0"), "=" + (err or "0"), "=" + (cnt or "0")])
                n += 1
            spans[short] = (first, n - 1) if n > first else None
        return rows, spans

    def summary_refs(self, short, prefix=True):
        """(failing, errors, tested) expressions for one statement sheet,
        or None when it has no tested check rows."""
        if self._check_plan is None:
            self._check_plan = self.check_sheet_plan()
        _rows, spans = self._check_plan
        span = spans.get(short)
        if not span:
            return None
        q = quote_sheetname(CHECKS_SHEET) + "!"
        a, b = span
        return tuple(f"SUM({q}{col}{a}:{col}{b})" for col in ("C", "D", "E"))

    def summary_formula(self, sheet):
        """Row SUMMARY_ROW text of a statement sheet (workbook_check reads
        this same method). Counts check CELLS; an error value counts as
        a failure."""
        refs = self.summary_refs(sheet["short"])
        _t, exempt = self.check_rows(sheet)
        suffix = (f'&"  ·  {exempt} {"row differs" if exempt == 1 else "rows differ"} as expected"'
                  if exempt else "")
        if not refs:
            return '="Checks: none on this sheet"' + suffix
        F, E, T = refs
        return (f'=IF(AND({T}=0,{E}=0),"Checks: no values to test yet",'
                f'IF({F}+{E}=0,"Checks: all "&{T}&" check cells pass",'
                f'"Checks: "&({T}-{F})&" pass, "&{F}&" FAIL"&IF({E}>0,", "&{E}&" ERROR","")'
                f'&" — open the grouped rows (+) to find them"))' + suffix)

    def write_check_summary(self, ws, sheet, ops):
        """Check rows are collapsed, so a failure must be visible
        elsewhere: a summary in row SUMMARY_ROW (inside the frozen
        header) counts tested check cells, failures (|x| > the row's
        tolerance) and error values, and turns red on any failure or
        error. The counts live on the veryHidden CHECKS_SHEET."""
        c = ws.cell(row=SUMMARY_ROW, column=1, value=self.summary_formula(sheet))
        c.font = F_SUMMARY_OK
        ws.conditional_formatting.add(
            f"A{SUMMARY_ROW}",
            FormulaRule(formula=[f'OR(ISNUMBER(FIND("FAIL",A{SUMMARY_ROW})),'
                                 f'ISNUMBER(FIND("ERROR",A{SUMMARY_ROW})))'],
                        font=F_SUMMARY_FAIL, fill=FILL_SUMMARY_FAIL))

    def expected_hidden_rows(self, sheet):
        ops, _d, _a, _e = sheet_plan(sheet)
        blocks = sheet.get("blocks", [])
        return ({op[1] for op in ops if op[0] == "row" and not blocks[op[2]].get("months")
                 and op[3].get("type", "input") != "spacer" and self.is_hidden_row(op[3])}
                | {op[1] for op in ops if op[0] == "gap" and op[3]})

    def is_cover(self, sheet):
        return sheet.get("kind") != "statement" and (
            sheet.get("cover") is True
            or (sheet.get("cover") is None and sanitize_sheet_name(sheet["name"]).lower() == "cover"))

    def checked_tables(self):
        return [s for s in self.model["sheets"] if s.get("kind") == "table" and s.get("check_summary")]

    def table_rows(self, sheet):
        """Rows written to a table sheet from row TABLE_FIRST_ROW on: the model's own table, or for a generated sheet
        (Cover, Charts, Definition Changes) the rows of front_page.py. workbook_check reads this same method."""
        key = id(sheet)
        if key not in self._table_rows:
            import front_page
            self._table_rows[key] = front_page.rows(self, sheet)
        return self._table_rows[key]

    def is_folded(self, block):
        rows_ = [x for x in block.get("rows", []) if x.get("type", "input") != "spacer"]
        return bool(rows_) and all(self.is_hidden_row(x) for x in rows_)

    def block_title(self, n, block):
        return f"{n}. {self.block_text[id(block)][0]}"

    def block_basis(self, block):
        """Unit and source of a section, shown beside its title."""
        basis = self.block_text[id(block)][1]
        return basis + ("   (folded: open with + at the left)" if self.is_folded(block) else "")

    def row_label(self, ws, short, r, row, style, kind, key=False):
        """Column A of a row: the label, its indent, and the full name in the hover note when it is shortened."""
        full, text = row.get("label", "") or "", self.label_of(short, r, row)
        lab = ws.cell(row=r, column=1, value=text)
        if kind == "check":
            lab.font = F_CHECK_AMBER if row.get("expect_nonzero") else F_CHECK_OK
        elif style == "category":
            lab.font = F_CAPTION
        elif style == "memo":
            lab.font = F_MEMO
        else:
            lab.font = F_FORMULA_BOLD if key or style in ("subtotal", "total") or row.get("bold") else F_FORMULA
        indent = int(row.get("indent") or 0)
        # indent and shrink only render with a horizontal alignment
        tight = kind != "label" and look.px(text, lab.font.sz, lab.font.b) > look.room(look.LABEL_WIDTH) - 9 * indent
        lab.alignment = Alignment(horizontal="left", vertical="center", indent=indent, shrink_to_fit=tight or None)
        if row.get("note"):
            nb = ws.cell(row=r, column=SPACER_COL, value=str(row["note"]))
            nb.font = F_DATE
            nb.alignment = Alignment(wrap_text=True, vertical="top")
            self.has_notes = True
        self._names = f"Full name: {full}" if text != full else ""
        return lab

    def write_row(self, ws, short, r, row, in_era=False):
        L = self.layout
        kind = row.get("type", "input")
        if kind == "spacer":
            ws.row_dimensions[r].height = 10
            if in_era:
                ws.row_dimensions[r].outlineLevel = 1
            return
        style = self.style_of(row, kind)
        # LABEL styling follows the display style, and the numeric
        # cells follow it too (below) — a reported total stored as an
        # input still looks like a total, and hierarchy never depends
        # on the bold label alone.
        key = row.get("id") in self.keys.get(short, ()) and kind not in ("check", "label")
        lab = self.row_label(ws, short, r, row, style, kind, key)
        # era detail is genuinely collapsible: every era row carries an
        # outline level; explicit "group" detail nests one deeper. Check
        # rows, basis memo rows and "collapsed" rows are grouped AND
        # collapsed (hidden until the outline "+" is opened); next to an
        # open "group" run they nest one level deeper so the two groups
        # never merge into one.
        hide = self.is_hidden_row(row)
        base = 1 if in_era else 0
        if hide:
            outline = base + 1 + (1 if (r - 1 in self._open_group_rows
                                        or r + 1 in self._open_group_rows) else 0)
        else:
            outline = base + (1 if row.get("group") else 0)
        if outline:
            ws.row_dimensions[r].outlineLevel = min(outline, 7)
        if hide:
            ws.row_dimensions[r].hidden = True
        oshort, orow, changes = (self.changes_for(short, row)
                                 if kind not in ("label", "check") else (None, None, []))
        if changes:
            lines = []
            for ch in changes:
                lines.append(f"Earlier definition ({basis_periods_text(ch)}, shaded): "
                             f"{ch['old']}\nNow: {ch['new']}\nSource: {ch['source']}")
            head = ("Definition changes on this row:" if orow is row else
                    "Definition changes of the rows it is calculated from:" if orow is None else
                    f"Same definition changes as '{orow.get('label', orow.get('id'))}':")
            if self._names:
                lines.append(self._names)
            lab.comment = Comment(head + "\n\n" + "\n\n".join(lines), "Model basis",
                                  width=360, height=60 + 70 * len(lines))
        elif self._names:
            lab.comment = Comment(self._names, "Model", width=360, height=60)
        if kind == "label":
            return  # caption row: column A only, never numeric cells
        growth = self.is_growth(row)
        fmt = (GROWTH_FMT if growth else FMT).get(row.get("fmt", "num"), FMT.get(row.get("fmt", "num"), FMT["num"]))
        font = self.font_for(row, kind, style, key)
        if style == "total":
            border = TOTAL_RULE
        elif key:
            border = KEY_RULE
        elif (style == "subtotal" or kind == "subtotal"
              or row.get("border_top")):
            border = THIN_TOP
        else:
            border = None
        if growth and not self._plain_growth:
            self._down += self.period_ranges(r)
        # the light fill of a key total runs across the label and every period; a hairline opens each fiscal year
        if key:
            lab.fill, lab.border = FILL_KEY, border
        for c in L.col_of.values():
            if key:
                cell = ws.cell(row=r, column=c)
                cell.fill, cell.border = FILL_KEY_LATE if c in self._late else FILL_KEY, border
            if c in self._starts:
                rule = border if key else None
                ws.cell(row=r, column=c).border = Border(left=look.side(look.GRID), top=rule.top if rule else None,
                                                         bottom=rule.bottom if rule else None)

        for label in L.all_labels:
            if not L.in_span(row, label):
                continue
            c = L.col_of[label]
            cell = ws.cell(row=r, column=c)
            val = self.cell_content(short, row, kind, label, c)
            comment = None
            brk = None
            if kind == "growth_yoy":
                reasons = self.growth_block_reasons(short, row, label)
                if reasons:
                    comment = "YoY unavailable: " + "; ".join(reasons)
                else:
                    brk = self.growth_break(short, row, label)
                    if brk is not None and brk[0] == "nm":
                        _, prev, ch = brk
                        comment = (f"n.m. — {prev} and {label} are on different definitions "
                                   f"and no value on one definition is disclosed for both. "
                                   f"Change: {ch['new']}")
                    elif brk is not None:
                        _, _o, _m, prev, ch = brk
                        comment = (f"Growth on the earlier definition: {label} as first "
                                   f"reported vs {prev}. The row shows {label} restated. "
                                   f"Change: {ch['new']}")
            elif kind in ("calc", "check"):
                lb = self.lookback_note(short, row, label)
                if lb:
                    comment = (("Not tested here — " if kind == "check" else "n.m. — ")
                               + f"this formula compares periods on different definitions "
                               f"of '{lb[0]}'. Change: {lb[1]['new']}")
            elif kind == "input" and label in (row.get("period_expr") or {}) \
                    and row["period_expr"][label]:
                lb = self.lookback_note(short, row, label)
                comment = (f"n.m. — this derived cell compares periods on different definitions "
                           f"of '{lb[0]}'. Change: {lb[1]['new']}" if lb else
                           derived_words(row["period_expr"][label], label))
            if changes and comment is None:
                notes = []
                for ch in changes:
                    for side, key in ((L.annual_labels, "old_basis_through"),
                                      (L.quarterly_labels, "old_basis_through_q")):
                        t = ch.get(key)
                        if t in (None, "all") or t not in side:
                            continue
                        k = side.index(t)
                        if k + 1 < len(side) and side[k + 1] == label:
                            notes.append(f"Definition change from {label}: {ch['new']}. "
                                         f"Shaded earlier periods: {ch['old']}. "
                                         f"Source: {ch['source']}")
                if notes:
                    comment = "\n\n".join(notes)
            if comment:
                cell.comment = Comment(comment, "Model basis", width=320,
                                       height=60 + 18 * (len(comment) // 45))
            if val is None:
                continue
            cell.value = val
            cell.number_format = fmt
            cell.font = font
            # text in a period cell ("n.m.", a bound such as ">36,000", a range)
            # sits right-aligned like the numbers, so it never runs into the
            # neighbouring value (Excel left-aligns text by default)
            cell.alignment = RIGHT
            if kind == "input" and isinstance(val, str) and val.startswith("="):
                cell.font = F_FORMULA_BOLD if font.b else F_FORMULA
            if border is not None:
                cell.border = (Border(left=look.side(look.GRID), top=border.top, bottom=border.bottom)
                               if c in self._starts else border)
            if changes and old_basis_indexes(changes, label, L.annual_order, L.q_order) \
                    and not self.growth_is_empty(short, row, label, L):
                cell.fill = FILL_OLD_BASIS
            if brk is not None and brk[0] == "old":
                cell.fill = FILL_OLD_BASIS

        if kind == "check" and not row.get("expect_nonzero"):
            tol = check_tolerance(row)
            for rng in self.period_ranges(r):
                ws.conditional_formatting.add(
                    rng,
                    CellIsRule(operator="notBetween", formula=[repr(-tol), repr(tol)],
                               font=F_CHECK_RED),
                )

    def growth_is_empty(self, short, row, label, L):
        """True when a growth cell cannot hold a figure because its input row has no value for the period
        or the period before: an empty cell carries no definition, so it is not shaded."""
        if row.get("type") != "growth_yoy" or label not in L.annual_order:
            return False
        ref = str(row.get("of") or "")
        base = self.rows.get(tuple(ref.split(":")) if ":" in ref else (short, ref)) or {}
        if base.get("type") == "link" and base.get("ref") and not base.get("period_ref"):
            base = self.rows.get(tuple(base["ref"].split(":"))) or {}
        if base.get("type", "input") != "input" or not base.get("values"):
            return False
        order = sorted(L.annual_order, key=L.annual_order.get)
        k = order.index(label)
        have = lambda p: base["values"].get(p) is not None or (base.get("period_expr") or {}).get(p)
        return k > 0 and not (have(label) and have(order[k - 1]))

    is_hidden_row = staticmethod(hidden_row)

    def period_ranges(self, r, sheet_prefix=""):
        """A1 ranges of row r over the annual block and the interim block
        (never the scratch columns between them)."""
        L = self.layout
        out = []
        for labels in (L.annual_labels, L.quarterly_labels):
            if labels:
                a = get_column_letter(L.col_of[labels[0]])
                b = get_column_letter(L.col_of[labels[-1]])
                out.append(f"{sheet_prefix}{a}{r}:{b}{r}")
        return out

    def write_monthly_row(self, ws, r, row, months):
        """A row inside a monthly block: label in column A, values on
        the block's OWN month columns. Disclosed monthly values are
        preserved exactly; keys outside the months list were already
        rejected at validation."""
        kind = row.get("type", "input")
        if kind == "spacer":
            ws.row_dimensions[r].height = 10
            return
        style = self.style_of(row, kind)
        self.row_label(ws, None, r, row, style, kind)
        if kind == "label":
            return
        fmt = FMT.get(row.get("fmt", "num"), FMT["num"])
        font = self.font_for(row, "input", style)
        for i, m in enumerate(months):
            v = row.get("values", {}).get(m)
            if v is None:
                continue
            cell = ws.cell(row=r, column=DATA_START_COL + i, value=v)
            cell.number_format, cell.font, cell.alignment = fmt, font, RIGHT

    def cell_content(self, short, row, kind, label, col):
        L = self.layout
        if kind == "label":
            return None  # caption rows never hold numeric cells
        if kind == "input":
            if label in (row.get("period_expr") or {}):
                expr = row["period_expr"][label]
                if expr is None:
                    return None
                # a derived cell inside a source row (e.g. Q4 = FY - 9M
                # of an additive flow): strict — every operand present;
                # "n.m." when its operands sit on different definitions
                if self.lookback_note(short, row, label):
                    try:
                        refs = self.expr_refs(short, expr, col)
                    except OffsetUnavailable:
                        return None
                    return f'=IF(COUNT({",".join(refs)})=0,"","{NM_TEXT}")'
                return self.render_expr(short, expr, col, strict=True)
            v = row.get("values", {}).get(label)
            return v
        if kind == "subtotal":
            # MISSING-VALUE SEMANTICS (matches the Python evaluator):
            # all components blank -> the subtotal is UNAVAILABLE ("")
            # rather than a fabricated 0; some components present ->
            # the accounting sum (a line the company filed only in
            # some years contributes nothing in the others — sparse
            # components are not "missing"). Whether the sum is
            # COMPLETE is the job of the inline check row against the
            # filed total, which turns red when a required component
            # is absent.
            kids = row.get("children", [])
            if not kids:
                raise ValueError(f"subtotal '{row.get('id')}' has no children")
            refs = [self.ref(short, None, k, col) for k in kids]
            args = ",".join(refs)
            return f'=IF(COUNT({args})=0,"",SUM({args}))'
        if kind == "link":
            # a link PRESERVES source unavailability: blank source ->
            # "" (unavailable), never a displayed 0; a genuine 0
            # counts and passes through
            tgt = row.get("period_ref", {}).get(label, row.get("ref"))
            if tgt is None and label in row.get("period_ref", {}):
                return None
            if not tgt:
                raise ValueError(f"link '{row.get('id')}' missing ref at {label}")
            sheet_tok, rid = tgt.split(":") if ":" in tgt else (None, tgt)
            r_ = self.ref(short, (sheet_tok + ":") if sheet_tok else None,
                          rid, col)
            return f'=IF(COUNT({r_})=0,"",{r_})'
        if kind == "monthly_rollup":
            src = self.monthly_rows.get((short, row.get("of")))
            if src is None:
                raise ValueError(
                    f"monthly_rollup '{row.get('id')}': 'of' must name "
                    "a monthly-block row on the same sheet")
            months, src_row = src
            agg = row.get("agg", "sum")
            if agg not in ("sum", "eom"):
                raise ValueError(
                    f"monthly_rollup '{row.get('id')}': agg must be "
                    "'sum' (additive flows) or 'eom' (period-end "
                    "observation for stock measures) — recompute "
                    "ratios from rolled-up components instead")
            ms = (row.get("map") or {}).get(label)
            if not ms:
                return None
            for m in ms:
                if m not in months:
                    raise ValueError(
                        f"monthly_rollup '{row.get('id')}': mapped "
                        f"month {m!r} is not in the source block's "
                        "'months' list")
            refs = [f"{get_column_letter(DATA_START_COL + months.index(m))}"
                    f"{src_row}" for m in ms]
            if agg == "eom":
                # only the period-end observation is required
                last = refs[-1]
                return f'=IF(COUNT({last})=0,"",{last})'
            # a SUM needs every mapped month — a partial sum must
            # never masquerade as the complete quarter
            args = ",".join(refs)
            return (f'=IF(COUNT({args})<{len(refs)},"",'
                    f'SUM({args}))')
        if kind == "growth_yoy":
            if self.growth_block_reasons(short, row, label):
                return None
            of = row["of"]
            if label in L.annual_labels:
                i = L.annual_labels.index(label)
                if i == 0:
                    return None
                prev_col = L.col_of[L.annual_labels[i - 1]]
            else:
                j = L.quarterly_labels.index(label)
                if j < L.interim_n:
                    return None
                prev_col = L.col_of[L.quarterly_labels[j - L.interim_n]]
            prev = self.ref(short, None, of, prev_col)
            main = self.ref(short, None, of, col)
            brk = self.growth_break(short, row, label)
            if brk is not None:
                if brk[0] == "nm":
                    # the comparison crosses a definition change and no
                    # value on one definition exists for both periods;
                    # "n.m." only where both periods hold values
                    return (f'=IF(OR(COUNT({main})=0,COUNT({prev})=0),"",'
                            f'"{NM_TEXT}")')
                # both periods on the EARLIER definition: the restated
                # period's first-reported value from the memo row
                _, oshort, mid, _p, _ch = brk
                cur = self.ref(short, None if oshort == short else oshort + ":",
                               mid, col)
            else:
                cur = main
            # a MISSING value on either side is unavailable (never a
            # fabricated -100%); a GENUINE current zero over a valid
            # prior shows -100%; a zero prior or a sign change shows
            # "n.m." (not meaningful), never an invented percentage
            gates = []
            for t in row.get("gate") or []:
                ts, tid = t.split(":") if ":" in t else (None, t)
                tok = None if ts in (None, short) else ts + ":"
                gates.append((self.ref(short, tok, tid, col), self.ref(short, tok, tid, prev_col)))
            return growth_formula(cur, prev, row, gates)
        if kind in ("calc", "check"):
            expr = period_expression(row, label, L.quarterly_labels)
            if expr is None and label in row.get("period_expr", {}):
                return None
            if not expr:
                raise ValueError(f"row '{row.get('id')}' missing expr")
            if self.lookback_note(short, row, label):
                # an @-n token compares periods on different definitions:
                # a calc shows "n.m." where its inputs exist; a check is
                # not testable there and stays blank (comment explains)
                if kind == "check":
                    return None
                try:
                    refs = self.expr_refs(short, expr, col)
                except OffsetUnavailable:
                    return None
                return f'=IF(COUNT({",".join(refs)})=0,"","{NM_TEXT}")'
            return self.render_expr(short, expr, col,
                                    strict=row.get("missing_policy") == "strict",
                                    positive=row.get("positive") or ())
        raise ValueError(f"unknown row type '{kind}'")

    def expr_refs(self, short, expr, col):
        refs = []
        for m in TOKEN_RE.finditer(expr):
            sheet_tok, rid, off = m.group(1), m.group(2), m.group(3)
            refs.append(self.ref(short, sheet_tok, rid, col, int(off[2:]) if off else 0))
        return list(dict.fromkeys(refs))

    def render_expr(self, short, expr, col, strict, positive=()):
        try:
            refs = []
            def sub(m):
                sheet_tok, rid, off = m.group(1), m.group(2), m.group(3)
                ref = self.ref(short, sheet_tok, rid, col, int(off[2:]) if off else 0)
                refs.append(ref)
                return ref if strict else f"N({ref})"
            rendered = TOKEN_RE.sub(sub, expr)
            if not refs:
                return "=" + rendered
            unique = list(dict.fromkeys(refs))
            test = (f"<{len(unique)}" if strict else "=0")
            if positive:
                # a ratio over a zero or negative base is not meaningful
                pos = []
                for t in positive:
                    ts, tid = t.split(":") if ":" in t else (None, t)
                    pos.append(self.ref(short, None if ts in (None, short) else ts + ":", tid, col))
                rendered = f'IF(OR({",".join(p + "<=0" for p in pos)}),"{NM_TEXT}",{rendered})'
            return f'=IF(COUNT({",".join(unique)}){test},"",{rendered})'
        except OffsetUnavailable:
            # no required predecessor in this column's sequence:
            # the calculation is unavailable here — the cell stays
            # blank, matching verify_model's Evaluator (which
            # returns None), never a cross-boundary reference
            return None

    def growth_block_reasons(self, short, row, label):
        source = self.rows.get((short, row.get("of")), {})
        return [spec["comparability_reasons"][label] for spec in (source, row)
                if spec.get("comparable_prev", {}).get(label) is False]

    # ------------------------------------------------------ table sheets --
    def write_table(self, sheet):
        """A sheet without period columns. Rows come from table_rows(); a cell is a plain value or a dict:
          text or value, fmt, bold, url, comment, wrap, span, align, indent, fill,
          style: a name of CELL_FONTS (link, memo, small, head ...), "subtotal", "total", "check",
                 or "above" / "within" / "below" / "problem" / "flag" (coloured result cells).
        The first cell may set the look of the whole row with "row": "band" (numbered section), "group" (sub-heading),
        "head" (column headers), "key" (total), and with "rule" ("hair", "memo", "ink": line above), "height",
        "fold" (hidden, opened with + at the left). An empty row is a 10 pt gap. Older tables that mark sections and
        headers with a fill colour get the matching look. A typed number is blue without being told."""
        ws = self.wb.create_sheet(sanitize_sheet_name(sheet["name"]))
        ws.sheet_format.defaultRowHeight = 15  # table sheets: 15 pt rows too
        widths = sheet.get("col_widths", [28, 60, 60, 40])
        last = len(widths)
        for i, w in enumerate(widths, start=1):
            ws.column_dimensions[get_column_letter(i)].width = w
        front = sheet.get("front") == "cover"
        if front:
            import front_page
            front_page.cover_header(self, ws, last)
        else:
            self.sheet_header(ws, sheet, last, units=sheet.get("units", ""))
        rows = self.table_rows(sheet)
        roles = table_roles(rows)
        for r, trow in enumerate(rows, TABLE_FIRST_ROW):
            look_ = trow[0] if trow and isinstance(trow[0], dict) else {}
            role = roles[r - TABLE_FIRST_ROW]
            own = bool(look_.get("row"))             # false: a table written for the look before v1.8
            if role == "head" and not own:
                trow = self.old_head(rows, roles, r - TABLE_FIRST_ROW)
            if not trow and r > TABLE_FIRST_ROW:
                ws.row_dimensions[r].height = 10     # an empty row is a spacer, as on the statement sheets
            if role in ("band", "group", "key"):
                for ci in range(1, last + 1):
                    c = ws.cell(r, ci)
                    c.fill = FILL_TITLE if role == "band" else FILL_KEY
                    if role != "band":
                        c.border = KEY_RULE
            for ci, cell in enumerate(trow, start=1):
                self.table_cell(ws, r, ci, cell, role)
            if look_.get("rule"):
                line = look.side({"hair": look.HAIR, "memo": look.MEMO, "ink": look.INK}[look_["rule"]])
                for ci in range(int(look_.get("from", 1)), last + 1):
                    c = ws.cell(r, ci)
                    c.border = Border(top=line, left=c.border.left, right=c.border.right, bottom=c.border.bottom)
            if role == "head":
                for ci in range(int(look_.get("from", 1)), (last if own else len(trow)) + 1):
                    c = ws.cell(r, ci)
                    c.border = Border(left=c.border.left, bottom=look.HEAD_RULE.bottom)
            if look_.get("height"):
                ws.row_dimensions[r].height = look_["height"]
            if look_.get("fold") or any(isinstance(c, dict) and c.get("style") == "check" for c in trow):
                ws.row_dimensions[r].outlineLevel, ws.row_dimensions[r].hidden = 1, True     # folded, as on the statement sheets
            if any(isinstance(c, dict) and c.get("wrap") for c in trow):         # one line of sight across a tall row
                for ci in range(1, len(trow) + 1):
                    a = copy.copy(ws.cell(r, ci).alignment)
                    a.vertical = "bottom" if role == "head" else "top"
                    ws.cell(r, ci).alignment = a
        end = TABLE_FIRST_ROW + len(rows) - 1
        if front:
            front_page.cover_finish(self, ws, sheet, rows)
        if sheet.get("charts"):
            import front_page
            front_page.draw_charts(self, ws, sheet["charts"])
        if sheet.get("check_summary"):           # the same look as the check line of the statement sheets
            c = ws[sheet["check_summary"]["cell"]]
            c.font = F_SUMMARY_OK
            ws.conditional_formatting.add(c.coordinate, FormulaRule(
                formula=[f'ISNUMBER(FIND("FAIL",{c.coordinate}))'], font=F_SUMMARY_FAIL, fill=FILL_SUMMARY_FAIL))
        if sheet.get("filter_row"):
            ws.auto_filter.ref = f"A{sheet['filter_row']}:{get_column_letter(last)}{max(end, sheet['filter_row'])}"
        ws.page_setup.orientation = "portrait" if front else "landscape"
        ws.page_setup.fitToWidth, ws.page_setup.fitToHeight = 1, 1 if front or sheet.get("charts") else 0
        ws.sheet_properties.pageSetUpPr = PageSetupProperties(fitToPage=True)
        if not front:
            ws.print_title_rows = f"1:{sheet.get('head_row', 2)}"
        self.page_margins(ws)
        self.finish_sheet(ws, sheet, freeze=None if front else sheet.get("freeze") or "A4")

    @staticmethod
    def old_head(rows, roles, i):
        """Header cells of an older table: no fill, and right-aligned above a column of figures."""
        below = []
        for r, role in zip(rows[i + 1:], roles[i + 1:]):
            if not r or role:
                break
            below.append(r)

        def figures(k):
            return any(isinstance(r[k], dict) and r[k].get("fmt") or isinstance(r[k], (int, float)) for r in below if k < len(r))
        out = []
        for k, c in enumerate(rows[i]):
            c = dict(c) if isinstance(c, dict) else {"text": c}
            c.pop("fill", None)
            out.append(dict(c, num=True) if k and figures(k) else c)
        while out and not (out[-1].get("text") or "value" in out[-1]):
            out.pop()
        return out

    def table_cell(self, ws, r, ci, cell, role=""):
        target = ws.cell(row=r, column=ci)
        spec = cell if isinstance(cell, dict) else {"value": cell}
        value = spec["value"] if "value" in spec else spec.get("text", "")
        if value is None or value == "" and not spec.get("comment"):
            value = None
        target.value = value
        number = isinstance(value, (int, float)) and not isinstance(value, bool)
        formula = isinstance(value, str) and value.startswith("=")
        style, bold = spec.get("style"), bool(spec.get("bold"))
        if spec.get("fmt"):
            target.number_format = (GROWTH_FMT if style == "growth" else FMT).get(spec["fmt"], FMT.get(spec["fmt"], spec["fmt"]))
        if spec.get("comment"):
            target.comment = Comment(spec["comment"], "Model", width=320, height=60 + 18 * (len(spec["comment"]) // 45))
        # ---- font
        if role == "band":
            f = F_SECTION if ci == 1 or style == "title" else F_BASIS
        elif role == "group":
            f = F_CAPTION if ci == 1 else F_MEMO
        elif role == "head":
            f = F_HEAD
            if spec.get("fill"):
                target.fill = look.fill(spec["fill"])
        elif style in CELL_FONTS:
            f = CELL_FONTS[style]
        elif style in RESULT_FILLS:
            f = Font(look.SMALL)
        elif style == "check":
            f = F_CHECK_OK
        elif number:
            f = F_INPUT
        elif isinstance(value, str) and re.match(r"(?i)(inaccess|not accessible|not obtained|missing\b)", value):
            f = CELL_FONTS["warn"]
        elif formula and "!" in value and not value.startswith(("=IF(", "=HYPERLINK(")):
            f = F_LINK
        else:
            f = F_FORMULA
        if (bold or role == "key" or style in ("subtotal", "total")) and not f.b:
            f = Font(f.sz, f.color.rgb[-6:], bold=True, underline=f.u)
        url = spec.get("url")
        if url:
            target.hyperlink = url
            if role != "band":
                f = Font(f.sz if style else look.SIZE, look.INK, underline="single", bold=f.b)
        target.font = f
        # ---- fill, rules
        if style in RESULT_FILLS:
            target.fill = look.fill(RESULT_FILLS[style])
        elif spec.get("fill") and not role:
            target.fill = look.fill(OLD_FILLS.get(spec["fill"], spec["fill"]))
        if style in ("subtotal", "total"):       # the same rules as on the statement sheets
            target.border = THIN_TOP if style == "subtotal" else TOTAL_RULE
        if spec.get("line"):                     # a line left of the cell
            target.border = Border(left=look.side(*{"ink": (look.INK, "medium"), "hair": (look.HAIR, "thin"),
                                                    "white": ("FFFFFF", "medium")}[spec["line"]]))
        if style == "check" and "value" in spec:
            ws.conditional_formatting.add(target.coordinate, CellIsRule(
                operator="notBetween", formula=["-0.5", "0.5"], font=F_CHECK_RED))
        # ---- alignment
        side_ = spec.get("align") or ("right" if number or formula and spec.get("fmt") or role == "head" and spec.get("num") else "left")
        wrap = bool(spec.get("wrap") or spec.get("span"))
        target.alignment = Alignment(horizontal=side_, vertical="top" if wrap else "center",
                                     indent=int(spec.get("indent") or 0), wrap_text=wrap or None)
        if side_ == "right" and isinstance(value, str) and not formula and not spec.get("fmt"):
            target.number_format = "@_)"         # words end where the figures end
        if wrap:
            n = int(spec.get("span") or 1)
            width = sum(ws.column_dimensions[get_column_letter(k)].width or 10 for k in range(ci, ci + n))
            if n > 1:
                ws.merge_cells(start_row=r, start_column=ci, end_row=r + int(spec.get("down") or 1) - 1, end_column=ci + n - 1)
            lines = look.lines_needed("" if formula else value, width, f.sz, f.b)
            if not spec.get("down"):
                step = 15 if f.sz >= look.SIZE else 13
                ws.row_dimensions[r].height = max(ws.row_dimensions[r].height or 15, 15 if lines == 1 else step * lines + 2)

    # ------------------------------------------------------------ finish --
    def finish_sheet(self, ws, sheet, freeze=None):
        # Explicit heights prevent wrapped notes (even hidden ones) from
        # expanding ordinary rows in Excel-compatible render/recalc engines.
        for row in range(1, ws.max_row + 1):
            if ws.row_dimensions[row].height is None:
                ws.row_dimensions[row].height = 15
        if any(d.hidden for d in ws.row_dimensions.values()):
            # mark the row after each collapsed group so Excel draws a
            # closed "+" outline button there — only when EVERY row of
            # that group is hidden. A group whose rows are visible (an
            # open "group" run ending in hidden check rows) must not be
            # flagged: LibreOffice hides the whole group on a collapsed
            # flag, and Excel would draw "+" over visible rows.
            last = ws.max_row
            for row in range(1, last + 1):
                d, nxt = ws.row_dimensions[row], ws.row_dimensions[row + 1]
                lvl = nxt.outlineLevel or 0
                if not (d.hidden and not nxt.hidden and lvl < (d.outlineLevel or 0)):
                    continue
                k, all_hidden = row, True
                while k >= 1 and (ws.row_dimensions[k].outlineLevel or 0) > lvl:
                    if not ws.row_dimensions[k].hidden:
                        all_hidden = False
                        break
                    k -= 1
                if all_hidden:
                    nxt.collapsed = True
        ws.sheet_view.showGridLines = False
        front = sheet.get("front") == "cover"
        ws.sheet_view.zoomScale = 100 if front else look.ZOOM
        if not front:
            ws.freeze_panes = freeze or f"{get_column_letter(DATA_START_COL)}{DATA_START_ROW}"
        import front_page
        ws.sheet_properties.tabColor = look.TABS[front_page.sheet_type(sheet)]     # one colour per kind of sheet
        ws.sheet_view.tabSelected = ws is self.wb.worksheets[0]

    def run(self, out_path):
        if self._check_plan is None:
            self._check_plan = self.check_sheet_plan()
        for sheet in self.sheets:
            if sheet.get("kind") == "statement":
                self.write_statement(sheet)
            else:
                self.write_table(sheet)
        self.wb.active = 0
        mapping = self.wb.create_sheet(ROW_MAP_SHEET)
        mapping.append(["sheet", "row_id", "worksheet_row", "block_index", "row_type"])
        for sheet in self.model["sheets"]:
            if sheet.get("kind") != "statement":
                continue
            ops, _, _, _ = sheet_plan(sheet)
            for op in ops:
                if op[0] == "row" and op[3].get("id"):
                    mapping.append([sanitize_sheet_name(sheet["name"]), op[3]["id"],
                                    op[1], op[2] + 1, op[3].get("type", "input")])
        mapping.sheet_state = "veryHidden"
        names = self.wb.create_sheet(LABELS_SHEET)
        for line in self.label_sheet():
            names.append(line)
        names.sheet_state = "veryHidden"
        checks = self.wb.create_sheet(CHECKS_SHEET)
        for crow in self._check_plan[0]:
            checks.append(crow)
        checks.sheet_state = "veryHidden"
        import front_page
        front_page.chart_labels(self)
        self.wb.save(out_path)
        finish_package(out_path)

    def label_sheet(self):
        """Rows of the veryHidden LABELS_SHEET: the full label of every row whose shown label is shorter."""
        out = [["sheet", "worksheet_row", "label"]]
        for sheet in self.model["sheets"]:
            if sheet.get("kind") == "statement":
                for op in sheet_plan(sheet)[0]:
                    if op[0] == "row" and op[3].get("label") and self.label_of(sheet["short"], op[1], op[3]) != op[3]["label"]:
                        out.append([sanitize_sheet_name(sheet["name"]), op[1], op[3]["label"]])
        return out


def finish_package(path):
    """look.fix_part() on every part of a saved workbook."""
    path = Path(path)
    tmp = path.with_name(path.name + ".tmp")
    with zipfile.ZipFile(path) as zi, zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as zo:
        for item in zi.infolist():
            zo.writestr(item, look.fix_part(item.filename, zi.read(item.filename)))
    tmp.replace(path)


def main():
    if len(sys.argv) != 3:
        print(__doc__)
        sys.exit(1)
    with open(sys.argv[1]) as f:
        model = json.load(f)
    try:
        Builder(model).run(sys.argv[2])
    except ValueError as e:
        print(f"INPUT ERROR: {e}")
        sys.exit(2)
    print(f"wrote {sys.argv[2]}")


if __name__ == "__main__":
    main()
