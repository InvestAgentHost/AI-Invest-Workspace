#!/usr/bin/env python3
"""
guide_history.py - the "Guide History" table sheet: every full-year guide the
company gave, each later update, and the actual, for each guided metric.

Usage:
    python3 guide_history.py validate RAW_DIR
    python3 guide_history.py sheet RAW_DIR --spec raw/analysis_spec.json \
        --model model.json --out guide_sheet.json  [--pct-tol 0.05] [--rel-tol 0.001]

RAW_DIR is the run's raw/ folder; records are read from RAW_DIR/guidance/*.jsonl
(or from RAW_DIR itself when it holds the .jsonl files). Exit codes: 0 ok,
1 invalid records, 2 bad arguments or unreadable spec/model.

The guide history is company-disclosed history, but it is NOT on the model's
period grid: it is a table sheet with its own column header. Guidance never
fills an actual row, never enters raw/observations/ or the metric register,
and never counts in KPI coverage or the grid audit.

RECORD SCHEMA (one JSON object per line in raw/guidance/*.jsonl)
-----------------------------------------------------------------
Required on every record:
  guide_id       unique string across all files
  metric         normalized key, lower_snake_case: revenue, revenue_growth,
                 eps_adjusted, eps_gaap, gross_margin, operating_margin, opex,
                 opex_growth, tax_rate, capex, fcf, or a KPI key such as
                 procedure_growth. One metric key has ONE unit: a level and a
                 growth rate are two keys (revenue / revenue_growth).
  metric_label   the company's own words for the metric
  fiscal_year    the model's annual label, "FY2025" (FY + four digits)
  unit           "<CCY> m" or "<CCY> bn" (currency millions or billions, as the
                 company states them, e.g. "USD m"), "<CCY> per share",
                 "%" (a level such as a margin or tax rate), "% growth",
                 "bps", "count" or "x"
  basis          "GAAP" (the statutory basis of the filed statements, US GAAP
                 or IFRS), "non-GAAP" (any company-adjusted measure, including
                 "pro forma" and "adjusted") or "company-defined" (operating
                 measures with no GAAP counterpart, such as procedure growth)
  kind           "range" | "point" | "floor" | "ceiling" | "qualitative" |
                 "actual"
  quote          the company's exact words, at most 25 words
  date           YYYY-MM-DD, the date of the document that states the guide
                 (the document's own date, not a vendor's event date)
  event          e.g. "4Q24 release", "1Q25 call", "2025 investor day"
  source         {"doc_id": ..., "locator": ...} plus optional "url", "sha256"
Guides (every kind except "actual") also need:
  status_as_filed  "initial" | "update" | "reaffirmed" | "withdrawn": what the
                   document itself says, never our reading of the numbers
Numbers (null or absent where the company gave none):
  low, high, point  plain JSON numbers in the unit's scale, exactly as the
                   company states them. Percent units: 67 means 67%, not 0.67.
                   "$8.0 billion" is 8.0 with unit "USD bn"; the script
                   converts "<CCY> bn" to "<CCY> m" (x 1000) when it builds
                   the series, says so in the cell comment, and treats the two
                   as one unit, so a company that moves from $m to $bn keeps
                   one series.
  range: low and high (low < high); point: point; floor: low ("at least");
  ceiling: high ("up to", "no more than"); qualitative: none (the words are
  the guide); actual: point = the reported value. A withdrawn guide is
  kind "qualitative" with no numbers.
Optional:
  segment   "company" (default) or the segment name for segment-level guides
  seq       integer that orders two guides of one series given on one date
  also_in   list of further sources stating the same guide on the same date
            (e.g. the call repeating the release)
  notes     free text

A series is (metric, segment, basis, fiscal_year). It is ordered by date,
then seq.

CLASSIFICATION (computed here, never typed)
-------------------------------------------
Each guide is compared with the guide before it in its series:
  initiated      the first guide in the series
  raise / cut    the midpoint moved up / down by more than the tolerance
  hold           midpoint and range width unchanged within the tolerance
  narrowed / widened   midpoint unchanged, range width smaller / larger;
                 a range that becomes a point is narrowed, a point that
                 becomes a range is widened
  raise + narrowed, raise + widened, cut + narrowed, cut + widened
                 the midpoint moved AND the width changed
  withdrawn      status_as_filed is "withdrawn"
  reinstated     the first numeric guide after a withdrawal (compared, in
                 brackets, with the last numeric guide before it)
  wording only   a qualitative statement that changed only words: a new
                 qualitative wording after a qualitative guide, or a
                 qualitative remark after a numeric guide ("closer to the
                 midpoint") that does not restate numbers
  hold (qualitative)   the same qualitative wording repeated
  hold (reaffirmed, numbers not restated)   a qualitative record filed as
                 "reaffirmed" after a numeric guide
  quantified     the first numeric guide after only qualitative guides
Floors and ceilings compare the bound, not a midpoint: floor with floor,
range or point compares the lower bound (range low, point, floor);
ceiling with ceiling, range or point compares the upper bound. When the form
changes the label says so: "hold (form: floor -> range)". A floor against a
ceiling has no common bound: "form changed (floor -> ceiling)".
A qualitative record between two numeric guides does not reset the
comparison: the next numeric guide is compared with the last numeric one.
"raise" and "cut" describe the number only. A raised opex or tax-rate guide
is a raise even though it is bad news.

Tolerance: for "%" and "% growth" units, pct_tol percentage points (default
0.05); for "bps", pct_tol x 100 basis points; otherwise rel_tol of the
previous midpoint or bound (default 0.001 = 0.1%). Width changes use the
same tolerance.

Flags (non-blocking, shown in the sheet and printed by the CLI): a record
filed as "reaffirmed" whose numbers moved; a record filed as "initial" with
an earlier guide recorded; a record filed as "update"/"reaffirmed" that is
the first in its series (an earlier statement may be missing).

ACTUAL VS GUIDE
---------------
The actual of a series is, in order: the model cell named by
analysis_spec.json "guide_actuals" when it has a value on the guide's basis
and unit (one home per number: the Actual cell is a live link to it); else
an "actual" record in the jsonl for that series, with its own source (years
outside the model window, or company-stated comparison figures the model
does not carry); else the mapping's reason. When both exist and differ
beyond the tolerance, the cell is shaded and the comment gives both. Keys
in "guide_actuals" are "metric",
"metric|basis" or "metric|basis|segment" (most specific wins); values are
"SHEET:row_id" (SHEET = the statement sheet's short) or
{"ref": "SHEET:row_id", "basis": ..., "unit": ...}. With the short string
form the basis is "GAAP" only for a row in a filed block of a statement
sheet, and the unit is read from the row: growth_yoy -> "% growth", fmt
pct -> "%", fmt ps -> "<CCY> per share", fmt x -> "x", fmt num/num1 in a
filed block -> "<CCY> m". Anything else needs the dict form. Model rows with
fmt pct (and growth_yoy rows) hold fractions; they are multiplied by 100 to
compare with percent-unit guides - the one scale change, stated in the
cell comment. When build_workbook.py is importable, the Actual cell is a
live link to the model cell.
The actual is compared with the FINAL guide (the last numeric guide in
force; "guide withdrawn" when the series ends withdrawn) and with the
INITIAL guide (the first numeric guide):
  range    above range / within range / below range
  point    above / in line / below (within the tolerance = in line)
  floor    met floor / below floor;  ceiling  within ceiling / above ceiling
  qualitative only   not measurable
The actual must have the guide's basis and unit; otherwise the result is
"not comparable" with the reason. Nothing is converted silently.

SHEET LAYOUT
------------
A header block (what the table is, the rules, coverage), a track-record
summary with its own column header, then one numbered block per
(metric, segment, basis) with its own column header:
  Fiscal year | Date | Event | Low | High | Mid / point | Mid move |
  Change vs previous | Actual | vs final guide | vs initial guide |
  Status as filed | Company wording | Source
Fiscal years run NEWEST FIRST so the year being guided now sits at the top
of each block without scrolling through two decades of history; inside a
year the rows run in date order and end with the actual row, so each
change reads against the line above it, like a timeline.
Mid is a live formula (=AVERAGE(Low,High)) on range rows and the typed
point on point rows; Mid move is a live formula (this mid minus the
compared guide's mid, same sheet). Change and beat/miss labels are
computed values: they apply tolerances and kind-specific rules (bounds,
withdrawals, qualitative rows) that would need long nested IFs across
non-adjacent rows; the numbers they rest on are visible beside them.
Percent units are shown as percentages (67 -> 0.67 with fmt pct), so a
Mid move of 0.010 on a percent metric reads "1.0%" = 1 percentage point.
"""
import argparse
import datetime as dt
import glob
import json
import math
import os
import re
import sys

# ----------------------------------------------------------------- schema --
SHEET_NAME = "Guide History"
TABLE_FIRST_ROW = 4   # build_workbook.Builder.write_table writes table row 0 on worksheet row 4

KINDS = ("range", "point", "floor", "ceiling", "qualitative", "actual")
GUIDE_KINDS = KINDS[:-1]
NUMERIC_KINDS = ("range", "point", "floor", "ceiling")
STATUSES = ("initial", "update", "reaffirmed", "withdrawn")
BASES = ("GAAP", "non-GAAP", "company-defined")
FIXED_UNITS = ("%", "% growth", "bps", "count", "x")
CCY_UNIT_RE = re.compile(r"^[A-Z]{3} (bn|m|per share)$")
BN_RE = re.compile(r"^([A-Z]{3}) bn$")
METRIC_RE = re.compile(r"^[a-z][a-z0-9_]*$")
FY_RE = re.compile(r"^FY(\d{4})$")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
REQUIRED = ("guide_id", "metric", "metric_label", "fiscal_year", "unit", "basis", "kind",
            "quote", "date", "event", "source")
OPTIONAL = ("status_as_filed", "low", "high", "point", "segment", "seq", "also_in", "notes")
SOURCE_KEYS = ("doc_id", "locator", "url", "sha256")
MAX_QUOTE_WORDS = 25
PCT_UNITS = ("%", "% growth")

START_REASONS = {
    "began_guiding": "the company began giving full-year guidance for it then",
    "archive_start": "the earliest release/call archive reached starts then; the company may have guided earlier",
    "not_researched": "earlier years were not researched",
}

COLS = ["Fiscal year", "Date", "Event", "Low", "High", "Mid / point", "Mid move",
        "Change vs previous", "Actual", "vs final guide", "vs initial guide",
        "Status", "Source", "Company wording"]
COL_WIDTHS = [11, 11, 14, 9, 9, 10, 9.5, 26, 10, 28, 28, 12, 46, 110]
C = {name: chr(ord("A") + i) for i, name in enumerate(COLS)}   # column letters
FILL_PROBLEM = "FCE4D6"


def is_num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def canonical_unit(unit):
    """('USD m', 1000.0) for 'USD bn'; (unit, 1.0) otherwise."""
    m = BN_RE.match(unit or "")
    return (f"{m.group(1)} m", 1000.0) if m else (unit, 1.0)


def normalized(r):
    """Copy of a record in canonical units (currency billions -> millions)."""
    unit, factor = canonical_unit(r.get("unit"))
    if factor == 1.0:
        return r
    c = dict(r, unit=unit, _converted_from=r["unit"])
    for k in ("low", "high", "point"):
        if is_num(c.get(k)):
            c[k] = c[k] * factor
    return c


def series_id(metric, segment, basis, fy):
    return f"{metric}|{segment}|{basis}|{fy}"


def rec_series(r):
    return series_id(r["metric"], r.get("segment") or "company", r["basis"], r["fiscal_year"])


def group_id(r):
    return (r["metric"], r.get("segment") or "company", r["basis"])


def where(r):
    return f'{r.get("_file", "?")}:{r.get("_line", "?")} {r.get("guide_id", "<no guide_id>")}'


# ------------------------------------------------------------------ load --
def load_records(raw_dir):
    """Read every *.jsonl under RAW_DIR/guidance (or RAW_DIR). Returns (records, errors)."""
    folder = os.path.join(raw_dir, "guidance")
    if not os.path.isdir(folder):
        folder = raw_dir
    files = sorted(glob.glob(os.path.join(folder, "*.jsonl")))
    records, errors = [], []
    if not files:
        errors.append(f"no .jsonl files in {folder}")
    for path in files:
        with open(path, encoding="utf-8") as f:
            for n, line in enumerate(f, start=1):
                if not line.strip():
                    continue
                try:
                    obj = json.loads(line)
                except json.JSONDecodeError as e:
                    errors.append(f"{os.path.basename(path)}:{n}: not valid JSON ({e.msg})")
                    continue
                if not isinstance(obj, dict):
                    errors.append(f"{os.path.basename(path)}:{n}: each line must be one JSON object")
                    continue
                obj["_file"], obj["_line"] = os.path.basename(path), n
                records.append(obj)
    return records, errors


# -------------------------------------------------------------- validate --
def _valid_unit(u):
    return isinstance(u, str) and (u in FIXED_UNITS or bool(CCY_UNIT_RE.match(u)))


def _check_source(src, label, w, errors):
    if not isinstance(src, dict):
        errors.append(f"{w}: {label} must be an object with doc_id and locator")
        return
    for k in ("doc_id", "locator"):
        if not isinstance(src.get(k), str) or not src[k].strip():
            errors.append(f"{w}: {label} needs a non-empty {k} (which document, and where in it)")
    extra = sorted(set(src) - set(SOURCE_KEYS))
    if extra:
        errors.append(f"{w}: {label} has unknown keys {extra}; allowed: {list(SOURCE_KEYS)}")


def validate_record(r):
    """Errors for one record (shape and values only; series rules are in validate)."""
    errors, w = [], where(r)
    keys = {k for k in r if not k.startswith("_")}
    missing = [k for k in REQUIRED if k not in keys or r.get(k) in (None, "")]
    if missing:
        errors.append(f"{w}: missing required field(s) {missing}")
    unknown = sorted(keys - set(REQUIRED) - set(OPTIONAL))
    if unknown:
        errors.append(f"{w}: unknown field(s) {unknown}; allowed: {list(REQUIRED + OPTIONAL)}")
    if "guide_id" in keys and not isinstance(r["guide_id"], str):
        errors.append(f"{w}: guide_id must be a string")
    if isinstance(r.get("metric"), str) and not METRIC_RE.match(r["metric"]):
        errors.append(f"{w}: metric '{r['metric']}' must be lower_snake_case (e.g. gross_margin)")
    fy = r.get("fiscal_year")
    if fy not in (None, "") and not (isinstance(fy, str) and FY_RE.match(fy)):
        errors.append(f"{w}: fiscal_year '{fy}' must be the model's annual label, e.g. FY2025")
    if r.get("unit") not in (None, "") and not _valid_unit(r.get("unit")):
        errors.append(f"{w}: unit '{r.get('unit')}' is not allowed; use '<CCY> m', '<CCY> per share', "
                      f"or one of {list(FIXED_UNITS)}")
    if r.get("basis") not in (None, "") and r.get("basis") not in BASES:
        errors.append(f"{w}: basis '{r.get('basis')}' must be one of {list(BASES)}")
    kind = r.get("kind")
    if kind not in (None, "") and kind not in KINDS:
        errors.append(f"{w}: kind '{kind}' must be one of {list(KINDS)}")
    seg = r.get("segment")
    if seg is not None and (not isinstance(seg, str) or not seg.strip()):
        errors.append(f"{w}: segment must be a non-empty string (default 'company')")
    if "seq" in keys and r["seq"] is not None and (not isinstance(r["seq"], int) or isinstance(r["seq"], bool)):
        errors.append(f"{w}: seq must be an integer")
    if "notes" in keys and r["notes"] is not None and not isinstance(r["notes"], str):
        errors.append(f"{w}: notes must be text")
    q = r.get("quote")
    if q not in (None, ""):
        if not isinstance(q, str):
            errors.append(f"{w}: quote must be text")
        elif len(q.split()) > MAX_QUOTE_WORDS:
            errors.append(f"{w}: quote has {len(q.split())} words; keep the company's exact words to at most "
                          f"{MAX_QUOTE_WORDS} (the part that states the guide)")
    d = r.get("date")
    if d not in (None, ""):
        ok = isinstance(d, str) and DATE_RE.match(d)
        if ok:
            try:
                dt.date.fromisoformat(d)
            except ValueError:
                ok = False
        if not ok:
            errors.append(f"{w}: date '{d}' must be a real date written YYYY-MM-DD")
        elif isinstance(fy, str) and FY_RE.match(fy):
            year, fyear = int(d[:4]), int(FY_RE.match(fy).group(1))
            hi = fyear + (2 if kind == "actual" else 1)
            if not (fyear - 3 <= year <= hi):
                errors.append(f"{w}: date {d} is implausible for {fy} (expected {fyear - 3}-{hi}); "
                              f"check fiscal_year and date")
    if "source" in keys and r.get("source") not in (None, ""):
        _check_source(r["source"], "source", w, errors)
    if r.get("also_in") is not None:
        if not isinstance(r["also_in"], list):
            errors.append(f"{w}: also_in must be a list of sources")
        else:
            for i, s in enumerate(r["also_in"]):
                _check_source(s, f"also_in[{i}]", w, errors)

    # numbers
    nums = {}
    for k in ("low", "high", "point"):
        v = r.get(k)
        if v is None:
            continue
        if isinstance(v, str):
            errors.append(f"{w}: {k} is written as text ('{v}'); write the number only (e.g. 13.5, 8000), "
                          f"with the company's words in quote")
        elif not is_num(v):
            errors.append(f"{w}: {k} must be a number or null, got {v!r}")
        else:
            nums[k] = v
    status = r.get("status_as_filed")
    if kind == "actual":
        if status not in (None, "actual"):
            errors.append(f"{w}: an actual record takes no status_as_filed (got '{status}')")
        if "point" not in nums:
            errors.append(f"{w}: an actual record puts the reported value in point")
        if "low" in nums or "high" in nums:
            errors.append(f"{w}: an actual record has no low/high")
    elif kind in GUIDE_KINDS:
        if status not in STATUSES:
            errors.append(f"{w}: status_as_filed must be one of {list(STATUSES)} (what the document says)")
        need = {"range": {"low", "high"}, "point": {"point"}, "floor": {"low"}, "ceiling": {"high"},
                "qualitative": set()}[kind]
        lacking = sorted(need - set(nums))
        extra = sorted(set(nums) - need)
        if lacking:
            errors.append(f"{w}: a {kind} guide needs {lacking}")
        if extra:
            errors.append(f"{w}: a {kind} guide takes no {extra}"
                          + (" (a withdrawn guide is qualitative with no numbers)" if status == "withdrawn" else ""))
        if status == "withdrawn" and kind != "qualitative":
            errors.append(f"{w}: a withdrawn guide is recorded as kind 'qualitative' with no numbers")
        if kind == "range" and "low" in nums and "high" in nums:
            if nums["low"] > nums["high"]:
                errors.append(f"{w}: low {nums['low']} is above high {nums['high']}")
            elif nums["low"] == nums["high"]:
                errors.append(f"{w}: low equals high ({nums['low']}); record it as a point guide")
    return errors


def validate(records):
    """Return (errors, warnings) for the whole record set."""
    errors, warnings = [], []
    for r in records:
        errors += validate_record(r)
    seen = {}
    for r in records:
        gid = r.get("guide_id")
        if isinstance(gid, str):
            if gid in seen:
                errors.append(f"{where(r)}: duplicate guide_id (also at {where(seen[gid])})")
            else:
                seen[gid] = r
    bad = {id(r) for r in records if validate_record(r)}
    records = [r for r in records if id(r) not in bad]   # series rules run on well-formed records
    # one unit per metric (all years) and per series
    units = {}
    for r in records:
        units.setdefault(group_id(r), {}).setdefault(canonical_unit(r["unit"])[0], []).append(r)
    for g, by_unit in units.items():
        if len(by_unit) > 1:
            detail = "; ".join(f"'{u}' in {', '.join(x['guide_id'] for x in rs[:3])}" for u, rs in by_unit.items())
            errors.append(f"unit mismatch for {g[0]} ({g[1]}, {g[2]}): {detail}. One metric key has one unit: "
                          f"a level and a growth rate need two keys (e.g. revenue and revenue_growth)")
    # dates, same-date ambiguity, actuals
    series = {}
    for r in records:
        series.setdefault(rec_series(r), []).append(r)
    for sid, rs in series.items():
        actuals = [r for r in rs if r["kind"] == "actual"]
        guides = [r for r in rs if r["kind"] != "actual"]
        if len(actuals) > 1:
            errors.append(f"{sid}: {len(actuals)} actual records ({', '.join(a['guide_id'] for a in actuals)}); "
                          f"keep one, from the authoritative source")
        by_date = {}
        for g in guides:
            by_date.setdefault(g["date"], []).append(g)
        for d, gs in by_date.items():
            if len(gs) < 2:
                continue
            seqs = [g.get("seq") for g in gs]
            if any(s is None for s in seqs) or len(set(seqs)) != len(seqs):
                errors.append(f"{sid}: {len(gs)} guides dated {d} ({', '.join(g['guide_id'] for g in gs)}) with no "
                              f"distinct seq. Record a guide once per document date and list the other document "
                              f"under also_in; give each a distinct integer seq only when the company changed the "
                              f"guide within the same day")
        if actuals and not guides:
            warnings.append(f"{where(actuals[0])}: actual record with no guide for {sid}; it is not shown")
        if actuals:
            a = actuals[0]
            for g in guides:
                if g["date"] > a["date"]:
                    errors.append(f"{where(g)}: guide dated {g['date']} is after the actual for {sid} was published "
                                  f"({a['date']}); check fiscal_year and date")
        for g in guides:
            for k in ("low", "high", "point"):
                v = g.get(k)
                if g["unit"] == "%" and is_num(v) and 0 < abs(v) < 1:
                    warnings.append(f"{where(g)}: {k} {v} looks like a fraction; percent units are written as the "
                                    f"company writes them (67 for 67%)")
                    break
    return errors, warnings


# -------------------------------------------------------- classification --
def tolerance(unit, ref, pct_tol=0.05, rel_tol=0.001):
    if unit in PCT_UNITS:
        return pct_tol
    if unit == "bps":
        return pct_tol * 100
    return max(abs(ref or 0.0) * rel_tol, 1e-9)


def mid(r):
    if r["kind"] == "range":
        return (r["low"] + r["high"]) / 2.0
    if r["kind"] == "point":
        return float(r["point"])
    return None


def width(r):
    return (r["high"] - r["low"]) if r["kind"] == "range" else 0.0


def lower_bound(r):
    return {"range": r.get("low"), "point": r.get("point"), "floor": r.get("low")}.get(r["kind"])


def upper_bound(r):
    return {"range": r.get("high"), "point": r.get("point"), "ceiling": r.get("high")}.get(r["kind"])


def _trim(s):
    """'1.50' -> '1.5', '2.00' -> '2' (keeps sign and thousands separators)."""
    return s.rstrip("0").rstrip(".") if "." in s else s


def fmt_move(unit, d):
    d = 0.0 if abs(d) < 0.005 else d      # a difference that rounds to nothing must not print as "-0"
    if unit in PCT_UNITS:
        return _trim(f"{d:+.2f}") + " pts"
    if unit == "bps":
        return _trim(f"{d:+.1f}") + " bps"
    if unit.endswith("per share"):
        return f"{d:+.2f}"
    return _trim(f"{d:+,.1f}") if abs(d) >= 1 else _trim(f"{d:+.4f}")


def fmt_value(unit, v):
    if v is None:
        return "n/a"
    if unit in PCT_UNITS:
        return f"{v:g}%"
    if unit == "bps":
        return f"{v:g} bps"
    if unit.endswith("per share"):
        return f"{unit.split()[0]} {v:,.2f}"
    if unit.endswith(" m"):
        return f"{unit.split()[0]} {v:,.1f}m".replace(".0m", "m")
    if unit == "x":
        return f"{v:g}x"
    return f"{v:,g}"


def compare(prev, cur, unit, pct_tol=0.05, rel_tol=0.001):
    """Label for numeric guide cur against numeric guide prev."""
    pk, ck = prev["kind"], cur["kind"]
    form = "" if pk == ck else f" (form: {pk} -> {ck})"
    if pk in ("range", "point") and ck in ("range", "point"):
        pm, cm = mid(prev), mid(cur)
        tol = tolerance(unit, pm, pct_tol, rel_tol)
        move, dw = cm - pm, width(cur) - width(prev)
        direction = "raise" if move > tol else "cut" if move < -tol else "hold"
        wlabel = "narrowed" if dw < -tol else "widened" if dw > tol else None
        if direction == "hold":
            return (wlabel or "hold") + ("" if wlabel else form)
        return direction + (f" + {wlabel}" if wlabel else "") + ("" if wlabel else form)
    if "ceiling" not in (pk, ck):          # a floor against a floor, range or point
        pb, cb, name = lower_bound(prev), lower_bound(cur), "lower bound"
    elif "floor" not in (pk, ck):          # a ceiling against a ceiling, range or point
        pb, cb, name = upper_bound(prev), upper_bound(cur), "upper bound"
    else:
        return f"form changed ({pk} -> {ck})"
    tol = tolerance(unit, pb, pct_tol, rel_tol)
    move = cb - pb
    direction = "raise" if move > tol else "cut" if move < -tol else "hold"
    detail = "" if direction == "hold" else f" ({name} {fmt_move(unit, move)})"
    return direction + detail + form


def classify_series(guides, pct_tol=0.05, rel_tol=0.001):
    """guides: one series' guide records sorted by (date, seq). Returns one dict per guide:
    {label, flags, compared_to (index or None)}."""
    out = []
    last_num = None        # index of last numeric guide
    withdrawn_since = False   # a withdrawal after the last numeric guide (qualitative words may follow it)
    for i, g in enumerate(guides):
        prev = guides[i - 1] if i else None
        unit, status, kind = g["unit"], g.get("status_as_filed"), g["kind"]
        flags, compared = [], None
        if status == "withdrawn":
            label = "withdrawn"
        elif kind in NUMERIC_KINDS:
            if prev is None:
                label = "initiated"
            elif prev.get("status_as_filed") == "withdrawn" or withdrawn_since:
                label = "reinstated"
                if last_num is not None:
                    compared = last_num
                    label += f" ({compare(guides[last_num], g, unit, pct_tol, rel_tol)} vs last guide before withdrawal)"
            elif last_num is None:
                label = "quantified"
            else:
                compared = last_num
                label = compare(guides[last_num], g, unit, pct_tol, rel_tol)
        else:   # qualitative, not withdrawn
            if prev is None:
                label = "initiated (qualitative)"
            elif prev.get("status_as_filed") == "withdrawn":
                label = "wording only (after withdrawal, no numbers)"
            elif prev["kind"] in NUMERIC_KINDS:
                label = ("hold (reaffirmed, numbers not restated)" if status == "reaffirmed"
                         else "wording only (numbers not restated)")
            else:
                same = " ".join(prev["quote"].lower().split()) == " ".join(g["quote"].lower().split())
                label = "hold (qualitative)" if same else "wording only"
        # status-as-filed consistency flags
        if status == "reaffirmed" and i and not label.startswith("hold"):
            flags.append(f"filed as reaffirmed, but computed '{label}'")
        if status == "initial" and i:
            flags.append("filed as initial, but an earlier guide is recorded for this year")
        if i == 0 and status in ("update", "reaffirmed"):
            flags.append(f"filed as {status}, but it is the first guide recorded for this year: "
                         f"an earlier statement may be missing")
        out.append({"label": label, "flags": flags, "compared_to": compared})
        if status == "withdrawn":
            withdrawn_since = True
        if kind in NUMERIC_KINDS and status != "withdrawn":
            last_num = i
            withdrawn_since = False
    return out


def sort_key(r):
    return (r["date"], r.get("seq") or 0, r["guide_id"])


def build_series(records):
    """{series_id: {"guides": [...sorted], "actual": record|None, "group": (metric, segment, basis),
    "fy": "FY2025", "unit": ...}}"""
    series = {}
    for r in map(normalized, records):
        s = series.setdefault(rec_series(r), {"guides": [], "actual": None, "group": group_id(r),
                                              "fy": r["fiscal_year"], "unit": r["unit"]})
        if r["kind"] == "actual":
            s["actual"] = r
        else:
            s["guides"].append(r)
    for s in series.values():
        s["guides"].sort(key=sort_key)
    return series


# --------------------------------------------------------- actual vs guide --
def assess(actual, guide, unit, pct_tol=0.05, rel_tol=0.001):
    """Beat/miss text for an actual value against one guide record."""
    if guide is None:
        return "no numeric guide"
    if guide.get("status_as_filed") == "withdrawn":
        return "guide withdrawn"
    k = guide["kind"]
    if k == "range":
        lo, hi = guide["low"], guide["high"]
        tol = tolerance(unit, (lo + hi) / 2.0, pct_tol, rel_tol)
        if actual > hi + tol:
            return f"above range ({fmt_move(unit, actual - hi)} vs high)"
        if actual < lo - tol:
            return f"below range ({fmt_move(unit, actual - lo)} vs low)"
        d = actual - (lo + hi) / 2.0
        at_mid = fmt_move(unit, d).lstrip("+-").split()[0] in ("0", "0.00")
        return "within range (at the midpoint)" if at_mid else f"within range ({fmt_move(unit, d)} vs mid)"
    if k == "point":
        p = guide["point"]
        tol = tolerance(unit, p, pct_tol, rel_tol)
        d = actual - p
        return "in line" if abs(d) <= tol else f"{'above' if d > 0 else 'below'} ({fmt_move(unit, d)} vs point)"
    if k == "floor":
        b = guide["low"]
        tol = tolerance(unit, b, pct_tol, rel_tol)
        return f"met floor ({fmt_move(unit, actual - b)})" if actual >= b - tol else \
            f"below floor ({fmt_move(unit, actual - b)})"
    if k == "ceiling":
        b = guide["high"]
        tol = tolerance(unit, b, pct_tol, rel_tol)
        return f"within ceiling ({fmt_move(unit, actual - b)})" if actual <= b + tol else \
            f"above ceiling ({fmt_move(unit, actual - b)})"
    return "not measurable (qualitative guide)"


def bucket(text):
    if text.startswith(("above",)):
        return "above"
    if text.startswith(("within", "in line", "met floor")):
        return "within"
    if text.startswith("below"):
        return "below"
    return None


def final_and_initial(guides):
    nums = [g for g in guides if g["kind"] in NUMERIC_KINDS and g.get("status_as_filed") != "withdrawn"]
    initial = nums[0] if nums else None
    if guides and guides[-1].get("status_as_filed") == "withdrawn":
        final = guides[-1]
    else:
        final = nums[-1] if nums else (guides[-1] if guides else None)
    return final, initial


def judge(series, info, pct_tol=0.05, rel_tol=0.001):
    """Compare the series actual (info dict) with its final and initial guides.
    Returns {"vs_final", "vs_initial", "comparable", "reason"}."""
    unit = series["unit"]
    basis = series["group"][2]
    if not info or not is_num(info.get("value")):
        words_only = not any(g["kind"] in NUMERIC_KINDS for g in series["guides"])
        reason = (info or {}).get("reason") or ("guide in words only" if words_only else "no actual on this basis in the documents used")
        return {"vs_final": reason, "vs_initial": reason, "comparable": False, "reason": reason}
    problems = []
    if info.get("basis") != basis:
        problems.append(f"actual is {info.get('basis') or 'of unknown basis'}, guide is {basis}")
    if info.get("unit") != unit:
        problems.append(f"actual unit is {info.get('unit') or 'unknown'}, guide unit is {unit}")
    if problems:
        reason = "not comparable: " + "; ".join(problems)
        return {"vs_final": reason, "vs_initial": reason, "comparable": False, "reason": reason}
    final, initial = final_and_initial(series["guides"])
    v = info["value"]
    vs_final = assess(v, final, unit, pct_tol, rel_tol) if final is not None else "no guide"
    vs_initial = assess(v, initial, unit, pct_tol, rel_tol) if initial is not None else "no numeric guide"
    return {"vs_final": vs_final, "vs_initial": vs_initial, "comparable": True, "reason": ""}


def actual_from_record(rec):
    src = rec["source"]
    return {"value": rec["point"], "unit": rec["unit"], "basis": rec["basis"], "date": rec["date"],
            "event": rec["event"], "quote": rec["quote"], "source": src, "formula": None,
            "origin": "record", "guide_id": rec["guide_id"]}


# ------------------------------------------------------- model actuals --
def _import_skill():
    """build_workbook / verify_model from the skill's scripts folder, or (None, None)."""
    here = os.path.dirname(os.path.abspath(__file__))
    cands = [os.environ.get("BCM_SCRIPTS", ""), here,
             os.path.normpath(os.path.join(here, "..", "..", "..", "build-company-model", "scripts"))]
    for c in cands:
        if c and os.path.isfile(os.path.join(c, "build_workbook.py")) and c not in sys.path:
            sys.path.insert(0, c)
    try:
        import build_workbook as bw   # noqa: E402
    except Exception:  # noqa: BLE001
        bw = None
    try:
        import verify_model as vm     # noqa: E402
    except Exception:  # noqa: BLE001
        vm = None
    return bw, vm


def _mapping_for(spec_map, metric, basis, segment, guided=("company",)):
    """A segment guide needs its own mapping: the company row is never its actual. The short keys count for a segment
    only when the metric is guided for that one segment and nothing else (`guided`: every segment of the metric)."""
    short = segment == "company" or set(guided) == {segment}
    keys = (f"{metric}|{basis}|{segment}",) + ((f"{metric}|{basis}", metric) if short else ())
    for key in keys:
        if key in spec_map:
            return key, spec_map[key]
    return None, None


def resolve_model_actuals(model, spec, records, link=True, values=None):
    """{series_id: actual info} from analysis_spec "guide_actuals" for every series with a
    mapping. info = {value (guide units), unit, basis, source, formula, origin, reason}.
    values: {"SHEET:row_id": {period: number}} from model_values.json, for a reader without the model skill's evaluator
    (company-market-data): formula rows get their value from it."""
    spec_map = (spec or {}).get("guide_actuals") or {}
    out = {}
    if not spec_map:
        return out
    series = build_series(records)
    sheets = {s.get("short"): s for s in (model or {}).get("sheets", []) if s.get("kind") == "statement"}
    sheets.update({s.get("name"): s for s in (model or {}).get("sheets", []) if s.get("kind") == "statement"})
    annual = [p["label"] for p in (model or {}).get("periods", {}).get("annual", [])]
    ccy = ((model or {}).get("company") or {}).get("currency", "USD")
    bw, vm = _import_skill()
    evaluator = None
    if model and vm is not None:
        try:
            evaluator = vm.Evaluator(model)
        except Exception as e:  # noqa: BLE001
            evaluator = e
    for sid, s in series.items():
        if not s["guides"]:
            continue
        metric, segment, basis = s["group"]
        key, m = _mapping_for(spec_map, metric, basis, segment, {x["group"][1] for x in series.values() if x["group"][0] == metric and x["guides"]})
        if m is None:
            continue
        if isinstance(m, dict) and s["fy"] in (m.get("record_years") or []):
            continue                       # the guide of that year stood on another basis than the row
        if isinstance(m, dict) and m.get("only_years") and s["fy"] not in m["only_years"]:
            continue
        ref = m.get("ref") if isinstance(m, dict) else m
        info = {"origin": "model", "source": {"doc_id": f"model {ref}", "locator": s["fy"]}, "formula": None}
        out[sid] = info
        if not isinstance(ref, str) or ":" not in ref:
            info["reason"] = f"guide_actuals['{key}'] must name 'SHEET:row_id'"
            continue
        short, rid = ref.split(":", 1)
        sheet = sheets.get(short)
        if not model:
            info["reason"] = f"no model.json given to read {ref}"
            continue
        if sheet is None:
            info["reason"] = f"guide_actuals['{key}']: no statement sheet '{short}' in model.json"
            continue
        info["sheet_name"] = sheet.get("name", short)
        row, block = None, None
        for b in sheet.get("blocks", []):
            for rw in b.get("rows", []):
                if rw.get("id") == rid:
                    row, block = rw, b
        if row is None:
            info["reason"] = f"guide_actuals['{key}']: no row '{rid}' on sheet {short}"
            continue
        info["row_label"] = row.get("label", rid)
        if row.get("type") == "growth_yoy":      # "% change y/y" says nothing alone: name the line it belongs to
            of = str(row.get("of") or row.get("ref") or "")
            base = next((x for b in sheet.get("blocks", []) for x in b.get("rows", []) if x.get("id") == of), None)
            info["row_label"] = (base.get("label", "") + ", " if base else "") + row.get("label", rid)
        sshort = sheet.get("short")
        filed = block.get("role", "filed") == "filed" and row.get("role") != "analysis" and not block.get("months")
        fmt, rtype = row.get("fmt", "num"), row.get("type", "input")
        if rtype == "growth_yoy" and row.get("mode") == "log":
            d_unit = "log points"          # never compared with a % growth guide
        elif rtype == "growth_yoy":
            d_unit = "% growth"
        elif fmt in ("pct", "pct2"):
            d_unit = "%"
        elif fmt == "ps":
            d_unit = f"{ccy} per share"
        elif fmt == "x":
            d_unit = "x"
        elif fmt in ("num", "num1") and filed:
            d_unit = f"{ccy} m"
        else:
            d_unit = None
        d_basis = "GAAP" if filed else None
        if isinstance(m, dict):
            d_unit = m.get("unit", d_unit)
            d_basis = m.get("basis", d_basis)
        info["unit"], info["basis"] = d_unit, d_basis
        fy = s["fy"]
        if fy not in annual:
            window = f"{annual[0]}-{annual[-1]}" if annual else "none"
            info["reason"] = (f"{fy} is outside the model window ({window}): add an actual record "
                              f"(kind 'actual') from the company's release")
            continue
        value, exported = None, (values or {}).get(f"{sshort}:{rid}")
        if exported is not None:
            value = exported.get(fy) if is_num(exported.get(fy)) else None
        elif isinstance(evaluator, Exception):
            info["reason"] = f"model.json could not be evaluated ({evaluator})"
            continue
        elif evaluator is not None:
            try:
                value = evaluator.value(sshort, rid, fy)
            except Exception as e:  # noqa: BLE001
                info["reason"] = f"model cell {ref} {fy} could not be evaluated ({e})"
                continue
        elif rtype == "input":
            v = (row.get("values") or {}).get(fy)
            value = v if is_num(v) else None
        else:
            info["reason"] = f"{ref} is a formula row and verify_model.py is not importable"
            continue
        if value is None:
            info["reason"] = f"no comparable figure for {fy} in this workbook"
            continue
        scaled = fmt in ("pct", "pct2") or rtype == "growth_yoy"
        info["value"] = value * 100.0 if scaled else value
        info["model_value"] = value
        info["scale_note"] = "model fraction x 100" if scaled else ""
        if link and bw is not None:
            try:
                ops = bw.sheet_plan(sheet)[0]
                wrow = next(op[1] for op in ops if op[0] == "row" and op[3].get("id") == rid)
                col = bw.get_column_letter(bw.DATA_START_COL + annual.index(fy))
                name = bw.sanitize_sheet_name(sheet["name"]).replace("'", "''")
                info["formula"] = f"='{name}'!{col}{wrow}"
            except Exception:  # noqa: BLE001
                info["formula"] = None
    return out


def segments_without_mapping(records, spec):
    """Segment guides whose short key names the company's row: 'metric|basis|segment' is still to be written."""
    spec_map, series = (spec or {}).get("guide_actuals") or {}, build_series(records)
    out = set()
    for s in series.values():
        metric, segment, basis = s["group"]
        guided = {x["group"][1] for x in series.values() if x["group"][0] == metric and x["guides"]}
        if s["guides"] and segment != "company" and _mapping_for(spec_map, metric, basis, segment, guided)[1] is None \
                and any(k in spec_map for k in (metric, f"{metric}|{basis}")):
            out.add(f"{metric}|{basis}|{segment}")
    return sorted(out)


# ------------------------------------------------------------------ sheet --
def form_words(label):
    """'(form: range -> floor)' reads '(range changed to a floor)'."""
    return re.sub(r"\(form: (\w+) -> (\w+)\)", r"(\1 changed to a \2)", label)


def unit_words(unit, label=""):
    """'count' of a series labelled in millions of shares reads 'millions of shares'."""
    if unit == "count" and "share" in label.lower():
        return "millions of shares" if "million" in label.lower() else "shares"
    return "number" if unit == "count" else unit


def unit_fmt(unit, values=()):
    if unit in PCT_UNITS:
        return "pct"
    if unit.endswith("per share"):
        return "ps"
    if unit == "x":
        return "x"
    if (unit.endswith(" m") or unit == "count") and any(is_num(v) and abs(v - round(v)) > 1e-9 for v in values):
        return "num1"
    return "num"


def shown(unit, v):
    """Value as displayed: percent units become fractions for fmt pct."""
    return v / 100.0 if unit in PCT_UNITS else v


def txt(s, **kw):
    cell = {"text": "" if s is None else str(s)}
    cell.update({k: v for k, v in kw.items() if v not in (None, False, "")})
    return cell


def val(v, fmt, **kw):
    cell = {"value": v, "fmt": fmt}
    cell.update({k: v2 for k, v2 in kw.items() if v2 not in (None, False, "")})
    return cell


def doc_words(doc_id, known=None):
    """The document in the reader's words: 'release-4q26' -> '4Q26 earnings release'. known: {id: name} from
    doc_names.names(plan). Without doc_names.py (company-market-data has no copy) the id stays."""
    d = str(doc_id or "")
    if (known or {}).get(d):
        return known[d]
    try:
        import doc_names
        return doc_names.words(d)
    except ImportError:
        return d


def place_words(locator, doc_id=None):
    """The place in the document without the line numbers of our text file."""
    try:
        import doc_names
        where, row = doc_names.place(locator, doc_id)
        return where + (f'{", " if where else ""}"{row}"' if row else "")
    except ImportError:
        return re.sub(r"\s*[,(]?\s*\(?text lines? [\d ,\-and]+\)?", "", str(locator or "")).strip(" ,;")


def source_cell(src, also_in=None, known=None):
    say = lambda x, sep: (doc_words(x.get("doc_id", ""), known) + sep + place_words(x.get("locator", ""), x.get("doc_id"))).strip(sep + " ")  # noqa: E731
    text, comment = say(src, ": "), None
    if also_in:
        text += f" (+{len(also_in)} more)"
        comment = "Also stated in: " + "; ".join(say(x, ", ") for x in also_in)
    url = src.get("url")          # a file name of our own cache is no link a reader can open
    return txt(text, url=url if str(url or "").startswith(("http://", "https://", "#")) else None, comment=comment)


NUMBER_TEXT = re.compile(r"(?<![\d.,])(\d{1,3}(?:,\d{3})+|\d+)(\.\d+)?(?!\d)\s*(billion|million|thousand|bn\b|mn\b)?", re.I)
SCALE_WORD = {"billion": (1e3, 1e9), "bn": (1e3, 1e9), "million": (1.0, 1e6), "mn": (1.0, 1e6), "thousand": (1e-3, 1e3)}


def printed_half(value, quote):
    """Half of the last decimal place in which the quote prints this value: '15%' -> 0.5, '$13.00' -> 0.005,
    '$1.1 billion' for 1,100 (in millions) -> 50. 0 when the quote does not print the value: then only the
    ordinary tolerance applies. The stored number is no guide: 13.0 is what remains of '$13.00' and of '13'."""
    v, halves = abs(float(value)), []
    for m in NUMBER_TEXT.finditer(str(quote or "")):
        x = float(m[1].replace(",", "") + (m[2] or ""))
        for scale in {1.0, *SCALE_WORD.get((m[3] or "").lower(), ())}:
            if abs(x * scale - v) <= 1e-9 * max(1.0, v):
                halves.append(0.5 * 10.0 ** -len((m[2] or ".")[1:]) * scale)
    return min(halves, default=0.0)


def metric_words(series, sids):
    """The metric's newest company wording; the key is for the scripts only."""
    newest = max(sids, key=lambda x: series[x]["fy"])
    recs = series[newest]["guides"] or [series[newest]["actual"]]
    return recs[-1]["metric_label"]


def _gap_years(fys):
    years = sorted(int(FY_RE.match(f).group(1)) for f in fys)
    if not years:
        return []
    have = set(years)
    return [f"FY{y}" for y in range(years[0], years[-1] + 1) if y not in have]


IMPORTANCE = (                       # order of the scorecard: what decides the result first, tax and interest last
    r"^(net_|total_)?(revenue|sales|organic|bookings|orders)|revenue|net sales",
    r"ebitda|ebit\b|operating_(income|profit|margin|earnings)|gross_(margin|profit)|(operating|gross|segment) (income|profit|margin)",
    r"^eps|per_share|net_(income|earnings)|earnings per share|net (income|earnings)",
    r"fcf|cash_flow|capex|free cash|cash flow|capital expend",
    r"shipment|volume|price|pricing|units?\b|procedure|subscriber|customer|store|deliver|system",
    None,                                                                   # everything not named here
    r"cost|expense|opex|sag\b|sga|r_?d\b|dda|depreciation|amorti[sz]ation",
    r"tax|interest|share_count|shares?_|diluted shares",
)


def importance(metric, label=""):
    """Rank of a guided metric (0 = most important). Costs, tax and interest are tested before the words they share with
    larger items ("interest expense, net of interest income" is interest)."""
    key, words = str(metric).lower(), str(label).lower()
    for text in (key, words):
        for i in (7, 6, 1, 2, 0, 3, 4):
            if re.search(IMPORTANCE[i], text):
                return i
    return IMPORTANCE.index(None)


def _prepare(records, actuals, latest_fy, pct_tol, rel_tol, metric_order, known):
    """(series, groups, ordered group ids, {series: (actual info, judgement, difference to the stated figure)})."""
    series = build_series(records)
    groups = {}
    for sid, s in series.items():
        groups.setdefault(s["group"], []).append(sid)
    order = metric_order or []
    gkeys = sorted(groups, key=lambda g: (order.index(g[0]) if g[0] in order else len(order),
                                          importance(g[0], metric_words(series, groups[g])), g[0], g[1] != "company", g))

    # resolve the actual of every series, and its judgement: a comparable model cell first
    # (one home per number, shown as a live link), else the actual record, else whatever
    # the model mapping says (a reason or a non-comparable value)
    resolved = {}
    for sid, s in series.items():
        rec_info = actual_from_record(s["actual"]) if s["actual"] else None
        model_info = actuals.get(sid)
        model_ok = (model_info is not None and is_num(model_info.get("value"))
                    and model_info.get("basis") == s["group"][2] and model_info.get("unit") == s["unit"])
        disagree = None
        if model_ok:
            info = model_info
            if rec_info is not None:
                tol = tolerance(s["unit"], rec_info["value"], pct_tol, rel_tol)
                half = printed_half(rec_info["value"], rec_info.get("quote"))      # "15%" states the same as 14.8%
                if abs(model_info["value"] - rec_info["value"]) > max(tol, half + 1e-9):
                    disagree = (f"The {doc_words(rec_info['source']['doc_id'], known)} states "
                                f"{fmt_value(s['unit'], rec_info['value'])}; this workbook shows "
                                f"{fmt_value(s['unit'], model_info['value'])}")
        elif rec_info is not None:
            info = rec_info
            if model_info is not None and is_num(model_info.get("value")):
                info = dict(rec_info, model_note="The workbook's own figure is not used: it is "
                                                 f"{model_info.get('basis') or 'on another basis'}, "
                                                 f"{model_info.get('unit') or 'unknown unit'}")
        else:
            info = model_info
        if info is None or not is_num((info or {}).get("value")):
            if latest_fy and FY_RE.match(latest_fy) and s["fy"] > latest_fy and not (info or {}).get("value"):
                info = dict(info or {}, reason=f"fiscal year not yet reported (latest reported {latest_fy})")
        resolved[sid] = (info, judge(s, info, pct_tol, rel_tol), disagree)
    return series, groups, gkeys, resolved


def short_result(text):
    """Result words that fit their column; the full sentence goes to the hover note."""
    for start, words in (("fiscal year not yet", "year not finished"), ("not comparable", "not comparable"),
                         ("no actual on this basis", "no actual on this basis"), ("not measurable", "guide in words only")):
        if text.startswith(start):
            return words
    return text


def result_cell(text):
    """Coloured cell of an actual against a guide."""
    words = short_result(text)
    full = text if words != text and (words == "not comparable" or len(text) > len(words) + 45) else None
    return txt(words, style=bucket(text) or ("problem" if text.startswith("not comparable") else "small"), comment=full,
               indent=1, line="white")


def result_short(text, info):
    """What a scorecard cell says when it holds no figure."""
    b = bucket(text)
    if b:
        return {"within": "met"}.get(b, b)
    return "open" if "not yet reported" in text else "words" if "word" in text or "qualitative" in text else "n.c."


def guide_history_sheet(records, actuals, company_name="", coverage=None, latest_fy=None,
                        pct_tol=0.05, rel_tol=0.001, metric_order=None, doc_words_of=None):
    """Build the "Guide History" table sheet dict for model.json (guide_sheets() gives the scorecard too).

    records: validated guidance records (guides and actual records).
    actuals: {series_id: info} from resolve_model_actuals (may be {}).
    coverage: analysis_spec "guide_coverage" ({"reason", "note", "metrics": {metric: {...}}}).
    latest_fy: the model's latest annual label, to say "not yet reported".
    doc_words_of: {doc id: name for the reader} (doc_names.names of the document plan)."""
    return guide_sheets(records, actuals, company_name, coverage, latest_fy, pct_tol, rel_tol, metric_order, doc_words_of)[1]


def guide_sheets(records, actuals, company_name="", coverage=None, latest_fy=None,
                 pct_tol=0.05, rel_tol=0.001, metric_order=None, doc_words_of=None):
    """[Guide Scorecard, Guide History]: the result of each year at a glance, and every statement behind it. The
    scorecard's figures are formulas on Guide History, whose actuals are links to the model."""
    actuals, known, coverage = actuals or {}, doc_words_of or {}, coverage or {}
    series, groups, gkeys, resolved = _prepare(records, actuals, latest_fy, pct_tol, rel_tol, metric_order, known)
    all_fys = sorted({s["fy"] for s in series.values() if s["guides"]})
    reason_code = coverage.get("reason")

    left = {"Change vs previous", "vs final guide", "vs initial guide", "Status", "Source", "Company wording"}
    table = [[txt(h, row="head" if i == 0 else None, num=h in ("Low", "High", "Mid / point", "Mid move", "Actual"),
                  indent=1 if h in left else None) for i, h in enumerate(COLS)]]
    cards = []
    for n, g in enumerate(gkeys, start=1):
        sids = groups[g]
        s0 = series[sids[0]]
        unit = s0["unit"]
        allvals = [r.get(k) for sid in sids for r in series[sid]["guides"] for k in ("low", "high", "point")]
        fmt = unit_fmt(unit, allvals)
        if unit == "count" and fmt == "num1":
            fmt = "ps"                    # 195.25 million shares: two decimals in the whole section
        label = metric_words(series, sids)
        if re.match(r"[a-z]+[ -]", label):
            label = label[:1].upper() + label[1:]
        fys = sorted({series[sid]["fy"] for sid in sids if series[sid]["guides"]})
        mcov = (coverage.get("metrics") or {}).get(g[0], {})
        mwhy = ""
        if mcov.get("reason") or mcov.get("note"):          # the general reason stands once, on the scorecard
            mwhy = START_REASONS.get(mcov.get("reason") or reason_code, "")
            if mcov.get("note"):
                mwhy += f" ({mcov['note'].rstrip('. ')})"
            mwhy = f". Why history starts at {fys[0] if fys else '-'}: {mwhy}"
        seg = "" if g[1] == "company" or g[1].lower() in label.lower() else f", {g[1]}"
        gaps = _gap_years(fys)
        card = {"group": g, "label": label, "unit": unit, "row": TABLE_FIRST_ROW + len(table) + (1 if n > 1 else 0), "years": {},
                "scope": "Company" if g[1] == "company" else g[1], "basis": g[2], "unit_words": unit_words(unit, label), "n": n}
        cards.append(card)
        if n > 1:
            table.append([])
        title = f"{n}. {label}{seg}"             # a long title pushes the words beside it to the right
        table.append([txt(title, row="group")] + [txt("")] * (6 if len(title) <= 78 else 9 if len(title) <= 118 else 12)
                     + [txt(f"{g[2]}, {unit_words(unit, label)}   |   Guided {fys[0] if fys else '-'} to {fys[-1] if fys else '-'}"
                            + (f"; no guide for {', '.join(gaps)}" if gaps else "") + mwhy, indent=1)])
        for sid in sorted(sids, key=lambda x: series[x]["fy"], reverse=True):
            s = series[sid]
            if not s["guides"]:
                continue
            labels = classify_series(s["guides"], pct_tol, rel_tol)
            first_row = TABLE_FIRST_ROW + len(table)
            _final, initial = final_and_initial(s["guides"])
            for i, (gd, cl) in enumerate(zip(s["guides"], labels)):
                r = first_row + i
                # the year stands once per block; "fy" keeps it on every line for the scripts
                year = txt(s["fy"], bold=True, style="strong", rule="hair", fy=s["fy"]) if i == 0 else txt("", fy=s["fy"])
                row = [year, txt(gd["date"], style="small"), txt(gd["event"], style="small")]
                k = gd["kind"]
                conv = (f"Company stated {gd['_converted_from']}; shown x 1000 in {unit}"
                        if gd.get("_converted_from") else None)
                row.append(val(shown(unit, gd["low"]), fmt, comment=conv) if k in ("range", "floor") else txt(""))
                row.append(val(shown(unit, gd["high"]), fmt, comment=conv) if k in ("range", "ceiling") else txt(""))
                if k == "range":
                    row.append(val(f"=AVERAGE({C['Low']}{r},{C['High']}{r})", fmt))
                elif k == "point":
                    row.append(val(shown(unit, gd["point"]), fmt, comment=conv))
                else:
                    row.append(txt(""))
                ct = cl["compared_to"]
                if ct is not None and k in ("range", "point") and s["guides"][ct]["kind"] in ("range", "point"):
                    row.append(val(f"={C['Mid / point']}{r}-{C['Mid / point']}{first_row + ct}", fmt))
                else:
                    row.append(txt(""))
                flags = cl["flags"]
                row.append(txt(form_words(cl["label"]), comment="; ".join(flags) if flags else None,
                               style="flag" if flags else None, indent=1))
                row += [txt(""), txt(""), txt("")]
                src = source_cell(gd["source"], gd.get("also_in"), known)
                row += [txt(gd["status_as_filed"], style="memo", indent=1), dict(src, style="memo", indent=1),
                        txt(gd["quote"], style="memo", indent=1)]
                table.append(row)
            first_at = first_row + s["guides"].index(initial) if initial is not None else None
            info, j, disagree = resolved[sid]
            at = TABLE_FIRST_ROW + len(table)
            row = [txt("", fy=s["fy"]), txt((info or {}).get("date", ""), style="small"),
                   txt((info or {}).get("event", ""), style="small"),
                   txt(""), txt(""), txt(""), txt(""), txt("Actual", bold=True, indent=1)]
            has = bool(info and is_num(info.get("value")))
            if has:
                comment = []
                if info.get("origin") == "model":
                    comment.append(f"From this workbook: {info.get('sheet_name', '')}, {info.get('row_label', '')}, {s['fy']}"
                                   + (" (live link)" if info.get("formula") else ""))
                if disagree:
                    comment.append(disagree)
                if info.get("model_note"):
                    comment.append(info["model_note"])
                v = info["formula"] if info.get("formula") else shown(info.get("unit") or unit, info["value"])
                odd = disagree or not j["comparable"]
                row.append(val(v, unit_fmt(info.get("unit") or unit, [info["value"]]),
                               comment="; ".join(comment) or None, bold=True,
                               style="link" if info.get("formula") else None, fill=FILL_PROBLEM if odd else None))
            else:
                row.append(txt(""))
            row += [result_cell(j["vs_final"]), result_cell(j["vs_initial"]), txt("")]
            if info and info.get("origin") == "record":
                row += [dict(source_cell(info["source"], known=known), style="memo", indent=1), txt(info["quote"], style="memo", indent=1)]
            elif info and info.get("origin") == "model":
                row += [txt(f"This workbook: {info.get('sheet_name', '')}, {info.get('row_label', '')}".rstrip(", ")
                            if is_num(info.get("value")) else "", style="memo", indent=1), txt("")]
            else:
                row += [txt(""), txt("")]
            table.append(row)
            card["years"][s["fy"]] = {"first": first_at if initial is not None and initial["kind"] in ("range", "point") else None,
                                      "actual": at if has and j["comparable"] else None,
                                      "vs_initial": j["vs_initial"], "vs_final": j["vs_final"]}
        card["last_row"] = TABLE_FIRST_ROW + len(table) - 1
    history = {"name": SHEET_NAME, "kind": "table", "col_widths": list(COL_WIDTHS), "table": table, "freeze": "B5", "head_row": 4,
               "units": "Every full-year guide the company gave, each update, and the result. One line per company statement; guides are "
                        "never used as actuals in the model. How to read it: see Guide Scorecard."}
    first_fy, last_fy = (all_fys[0], all_fys[-1]) if all_fys else ("none", "none")
    why = START_REASONS.get(reason_code, "not recorded - add guide_coverage to analysis_spec.json")
    if coverage.get("note"):
        why = coverage["note"].rstrip(". ")
    notes = [
        ("Coverage", f"Guides for {first_fy} to {last_fy}, {len(gkeys)} series. {why[:1].upper() + why[1:]}."),
        ("Actual against guide", "The result compares the actual with the first guide and with the last guide in force: above, within or "
                                 "below the range. An actual on another basis or unit is shown as not comparable, never converted."),
        ("Change of a guide", f"Raise or cut: the middle moved by more than {pct_tol:g} percentage points for percent metrics or "
                              f"{rel_tol * 100:g}% otherwise. Narrowed or widened: the range width changed and the middle did not. Floors and "
                              "ceilings compare the bound. Raise and cut describe the number, not whether it is good news."),
        ("Marked cells", "Sand: the document's own word (initial, update, reaffirmed) does not match the numbers, or an earlier statement "
                         "may be missing. Light red: the stated figure and this workbook differ, or the actual stands on another "
                         "basis. The hover note says which."),
    ]
    return [_scorecard(cards, all_fys, notes, metric_order or []), history]


SCORE_NAME = "Guide Scorecard"
SCORE_FIXED = 4            # Metric, Scope, Basis, Unit before the years


def _scorecard(cards, fys, notes, metric_order):
    """One row per guided metric, one column per year: the distance of the actual from the middle of the first guide."""
    q = f"'{SHEET_NAME}'!"
    last = SCORE_FIXED + len(fys)
    letter = lambda c: (chr(64 + (c - 1) // 26) if c > 26 else "") + chr(65 + (c - 1) % 26)  # noqa: E731
    blank = lambda n: [txt("")] * n  # noqa: E731
    table = [
        [txt("Click a metric to see every guide", style="memo")] + blank(3)
        + [txt("above", style="above", align="center"),
           txt('actual above the guided range. This describes the number, not good or bad news: a higher cost is also "above".',
               style="memo", indent=1)],
        blank(4) + [txt("within", style="within", align="center"),
                    txt('inside the range, or met.   "open" = year not finished,  "words" = guide without a number,  '
                        '"n.c." = no actual to compare.', style="memo", indent=1)],
        blank(4) + [txt("below", style="below", align="center"), txt("actual below the guided range.", style="memo", indent=1)],
        blank(last) + [txt("FIRST GUIDE", style="tile_label"), txt(""), txt(""), txt("LAST GUIDE", style="tile_label")],
        [txt("Metric", row="head"), txt("Scope"), txt("Basis"), txt("Unit")] + [txt(y, num=True) for y in fys]
        + [txt(x, num=True) for _ in range(2) for x in ("Above", "Within", "Below")],
    ]
    for c in cards:
        c["results"] = sum(1 for y in c["years"].values() if bucket(y["vs_initial"]))
        g = c["group"]
        c["rank"] = (importance(g[0], c["label"]), metric_order.index(g[0]) if g[0] in metric_order else len(metric_order),
                     -c["results"], c["n"])
    many = sorted((c for c in cards if c["results"] >= 3), key=lambda c: c["rank"])
    few = sorted((c for c in cards if c["results"] < 3), key=lambda c: c["rank"])
    for title, items in (("Three or more years with a result", many), ("Fewer than three years with a result", few)):
        if not items:
            continue
        fold = items is few and bool(many)
        table.append([txt(title + ("   (folded: open with + at the left)" if fold else ""), row="group")])
        for c in items:
            points = c["unit"] in PCT_UNITS
            row = [txt(c["label"], url=f"#'{SHEET_NAME}'!A{c['row']}", rule="hair", fold=fold or None), txt(c["scope"], style="memo"),
                   txt(c["basis"], style="memo"), txt(c["unit_words"], style="memo")]
            for y in fys:
                r = c["years"].get(y)
                if r is None:
                    row.append(txt(""))
                    continue
                kind = bucket(r["vs_initial"])
                if kind and r["first"] and r["actual"]:
                    a, m = f"{q}{C['Actual']}{r['actual']}", f"{q}{C['Mid / point']}{r['first']}"
                    f = f"ROUND(({a}-{m})*100,1)" if points else f"ROUND({a}/{m}-1,3)"      # no "-0.0%"
                    row.append(val(f'=IF(COUNT({a},{m})<2,"",{f})', '+0.0" pt"_);-0.0" pt"_);0.0" pt"_)' if points else
                                   "+0.0%_);-0.0%_);0.0%_)", style=kind, line="white", align="right",
                                   comment=f"{y}: {r['vs_initial']}"))
                else:
                    row.append(txt(result_short(r["vs_initial"], r), style=kind or "faint", line="white", align="right"))
            for col, line in ((C["vs initial guide"], "hair"), (C["vs final guide"], "hair")):
                span = f"{q}{col}{c['row']}:{col}{c['last_row']}"
                for i, words in enumerate((["above*"], ["within*", "in line*", "met floor*"], ["below*"])):
                    row.append(val("=" + "+".join(f'COUNTIF({span},"{w}")' for w in words), '0_);-0_);"–"_)', align="right",
                                   style="plain" if col == C["vs initial guide"] else "memo", line=line if i == 0 else None))
            table.append(row)
        table.append([])
    table.append([txt("How to read this sheet and Guide History", row="group")])
    for head, words in notes:
        table.append([txt(head, bold=True, wrap=True), txt(words, style="small", span=min(last + 6, SCORE_FIXED + 18) - 1)])
    return {"name": SCORE_NAME, "kind": "table", "col_widths": [57, 26, 15, 13] + [8.2] * len(fys) + [7.2] * 6, "table": table,
            "freeze": "E9", "head_row": 8,
            "units": "Actual against the first full-year guide of each year. The figure is the distance from the middle of that guide; "
                     "the colour says whether the actual was above, within or below the guided range."}


def all_flags(records, pct_tol=0.05, rel_tol=0.001):
    out = []
    for sid, s in sorted(build_series(records).items()):
        for g, cl in zip(s["guides"], classify_series(s["guides"], pct_tol, rel_tol)):
            out += [f"{where(g)}: {f}" for f in cl["flags"]]
    return out


# ------------------------------------------------------------------- CLI --
def _summary(records):
    series = build_series(records)
    guides = sum(len(s["guides"]) for s in series.values())
    acts = sum(1 for s in series.values() if s["actual"])
    fys = sorted({s["fy"] for s in series.values()})
    metrics = sorted({s["group"] for s in series.values()})
    return (f"{len(records)} records ({guides} guides, {acts} actual records) in {len(series)} series, "
            f"{len(metrics)} metric series, fiscal years {fys[0] if fys else '-'} to {fys[-1] if fys else '-'}")


def _load_json(path, what):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, json.JSONDecodeError) as e:
        print(f"ERROR: cannot read {what} {path}: {e}")
        sys.exit(2)


def main(argv=None):
    ap = argparse.ArgumentParser(description="Guide History: validate guidance records and build the table sheet.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("validate", "sheet"):
        p = sub.add_parser(name)
        p.add_argument("raw_dir")
        p.add_argument("--pct-tol", type=float, default=0.05, help="percentage-point tolerance (default 0.05)")
        p.add_argument("--rel-tol", type=float, default=0.001, help="relative tolerance (default 0.001 = 0.1%%)")
        if name == "sheet":
            p.add_argument("--spec", help="raw/analysis_spec.json (guide_actuals, guide_coverage)")
            p.add_argument("--model", help="model.json (actuals and live links)")
            p.add_argument("--out", required=True)
            p.add_argument("--no-link", action="store_true", help="write actual values instead of live links")
    a = ap.parse_args(argv)
    records, errors = load_records(a.raw_dir)
    if not errors:
        e2, warnings = validate(records)
        errors += e2
    else:
        warnings = []
    if errors:
        print(f"INVALID: {len(errors)} problem(s) in guidance records")
        for e in errors:
            print("  - " + e)
        return 1
    for w in warnings:
        print("  warning: " + w)
    flags = all_flags(records, a.pct_tol, a.rel_tol)
    for f in flags:
        print("  flag: " + f)
    if a.cmd == "validate":
        print("OK: " + _summary(records))
        return 0
    spec = _load_json(a.spec, "spec") if a.spec else {}
    model = _load_json(a.model, "model") if a.model else None
    acts = resolve_model_actuals(model, spec, records, link=not a.no_link)
    for sid, info in sorted(acts.items()):
        if info.get("reason"):
            print(f"  actual not available for {sid}: {info['reason']}")
    company = ((model or {}).get("company") or {}).get("name") or spec.get("company_name", "")
    annual = [p["label"] for p in (model or {}).get("periods", {}).get("annual", [])]
    if not spec.get("guide_coverage"):
        print("  warning: analysis_spec.json has no guide_coverage; the sheet says why history starts is not recorded")
    sheet = guide_history_sheet(records, acts, company, coverage=spec.get("guide_coverage"),
                                latest_fy=annual[-1] if annual else None, pct_tol=a.pct_tol, rel_tol=a.rel_tol,
                                metric_order=spec.get("guide_metric_order"))
    with open(a.out, "w", encoding="utf-8") as f:
        json.dump(sheet, f, indent=1, ensure_ascii=False)
    print(f"wrote {a.out}: {len(sheet['table'])} table rows; " + _summary(records))
    return 0


if __name__ == "__main__":
    sys.exit(main())
