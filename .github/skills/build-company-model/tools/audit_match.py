#!/usr/bin/env python3
"""Independent audit, step A3: compare the blind extraction records with the workbook grid,
by value and period (references/independent-audit.md).

Usage:
  python3 audit_match.py AUDIT_DIR [--grid AUDIT_DIR/grid.csv] [--extract 'extract/*.jsonl']
        [--new-periods 3Q26,FY2026] [--fy-end-month 12] [--sample 20] [--seed 1]

Reads AUDIT_DIR/grid.csv (audit_grid.py) and every extraction record (one JSON per line,
schema in independent-audit.md step A2). Writes, in AUDIT_DIR:
  m_<class>.jsonl          one file per class, each record with _class, _sheet, _row, _period,
                           _label, _cell, _sim (and _nearest where it applies)
  unmodeled_families.jsonl UNMODELED records grouped by caption and scope
  weak_families.jsonl      WEAK records grouped the same way, one short line each, for the agent
  triage/part_NN.md        both lists together, one short line per group with an id, for the triage agents
  triage_items.json        what each id stands for
  blank_no_source.jsonl    blank input cells in scope that no FILLABLE record points to
  sample_check.md          random MATCHED records for the required sample check
  match_summary.md         the counts (also printed; nothing else is printed)

Classes:
  MATCHED      the value is in that period's column, with enough label support for its size
  WEAK         the value is in that period's column, but small or round and without label
               support: it may be a coincidence, so a triage agent checks it. A caption with figures in
               two or more periods is settled by script: one row in most periods = MATCHED, another row
               every time = UNMODELED
  FILLABLE     no value match; the caption matches a row whose cell is blank
  MISMATCH     no value match; the caption matches a row that holds a different value
  UNMODELED    none of the above
  OUT_OF_GRID  the period has no column (9M, 6M, a month) or the period could not be read
               A figure for several years together ("2015-2019", a five-year average) belongs to the column of its LAST
               year, and only a row whose name says average, several years or cumulative can hold it
  NOT_ACTUAL   guidance, target or illustrative figure
  NO_VALUE     no numeric value
  NIL          printed without any digit (a dash): nothing to match

The thresholds come from the first real run (MLM, Dec 2026), where each rule fixed an observed
false match; tests/test_audit_match.py holds those cases. Keep the 20-record sample check anyway:
a new company can bring a new kind of coincidence.
"""
import argparse
import csv
import glob
import json
import os
import random
import re
import sys
from collections import defaultdict
from functools import lru_cache

# Words that say nothing about which measure a figure is. Only letter words become tokens, so
# numbers, years and period codes never need listing here.
STOP = set("""the of and in for to a an on by at as from with total net per usd eur gbp jpy million millions
thousand thousands billion billions dollars dollar percent mm mn bn quarter quarters three six nine twelve
month months ended ending year years fiscal reported company consolidated january february march april may
june july august september october november december""".split())
SCALES = [1, 1e3, 1e-3, 1e6, 1e-6, 1e-2, 1e2]
ACTUAL_KINDS = {"actual", "prior-year comparative", "prior year comparative", "comparative"}
PCT_ROW = re.compile(r"(?i)%|margin|percent|growth|rate|mix|share|change|y/y")
MONTHS = {m: i for i, m in enumerate(
    "jan feb mar apr may jun jul aug sep oct nov dec".split(), 1)}
CLASSES = ("MATCHED", "WEAK", "FILLABLE", "MISMATCH", "UNMODELED", "OUT_OF_GRID",
           "NOT_ACTUAL", "NO_VALUE", "NIL")


def toks(s):
    s = re.sub(r"\[[^\]]*\]|\([^)]*\)", " ", (s or "").lower())
    return {t for t in re.findall(r"[a-z][a-z&/\-]+", s) if t not in STOP and len(t) > 2}


@lru_cache(maxsize=None)
def stems(s):
    return frozenset(t[:6] for t in toks(s))


def sim(a, b):
    """Jaccard similarity of 6-letter word stems. Words that only look alike ("charge", "change")
    do not count, and a one-word label does not match every caption that contains its word."""
    sa, sb = stems(a), stems(b)
    if not sa or not sb:
        return 0.0
    return len(sa & sb) / len(sa | sb)


def _fiscal(year, month, fy_end):
    """(fiscal quarter, fiscal year) of a quarter-end month; the fiscal year is named by the
    calendar year in which it ends. None when the month is not a fiscal quarter end."""
    offset = (month - fy_end) % 12
    if offset not in (0, 3, 6, 9):
        return None
    q = 4 if offset == 0 else offset // 3
    fy = year + 1 if month > fy_end else year
    return q, fy


SPAN = re.compile(r"^(?:FY)?\s*((?:19|20)\d\d)\s*(?:-|–|—|to|through)\s*(?:FY)?\s*((?:19|20)\d\d)$", re.I)
SPAN_ROW = re.compile(r"(?i)\bavg\b|average|\d+[- ]year|\b(?:five|ten|three|multi)[- ]year|cumulative|\bsince\b")


def span_of(rec):
    """(first year, last year) of a figure printed for several years together, else None."""
    m = SPAN.match(str(rec.get("period") or "").strip())
    return (int(m.group(1)), int(m.group(2))) if m and 1 < int(m.group(2)) - int(m.group(1)) + 1 <= 30 else None


def period_cols(rec, fy_end=12):
    """Grid columns a record can sit in: [] when it has none (9M, 6M, a month, unreadable)."""
    raw = str(rec.get("period") or "").strip()
    span = span_of(rec)
    if span:
        return ["FY%d" % span[1]]
    length = str(rec.get("period_length") or "").strip().upper().replace(" ", "")
    if length in ("6M", "9M", "MONTH", "1M", "2M", "4M", "5M", "7M", "8M", "10M", "11M"):
        return []
    p = raw.upper().replace(" ", "").replace("-", "")
    m = re.match(r"^FY(\d{2}|\d{4})$", p)
    if m:
        y = int(m.group(1))
        return ["FY%d" % (y + 2000 if y < 100 else y)]
    m = re.match(r"^([1-4])Q(\d{2}|\d{4})$", p) or re.match(r"^Q([1-4])(\d{2}|\d{4})$", p)
    if m:
        return ["%sQ%02d" % (m.group(1), int(m.group(2)) % 100)]
    y = mo = None
    m = re.match(r"^(\d{4})-(\d{2})-(\d{2})$", raw)
    if m:
        y, mo = int(m.group(1)), int(m.group(2))
    else:
        m = re.match(r"^(?:BS\s*)?([A-Za-z]{3})[A-Za-z]*[\s\-]*(?:\d{1,2},?\s*)?(\d{2}|\d{4})$", raw)
        if m and m.group(1).lower() in MONTHS:
            y, mo = int(m.group(2)), MONTHS[m.group(1).lower()]
            y = y + 2000 if y < 100 else y
    if y is None:
        return []
    fq = _fiscal(y, mo, fy_end)
    if not fq:
        return []
    q, fy = fq
    if length == "12M":
        return ["FY%d" % fy] if q == 4 else []
    if length == "3M":
        return ["%dQ%02d" % (q, fy % 100)]
    cols = ["%dQ%02d" % (q, fy % 100)]
    if q == 4:
        cols.append("FY%d" % fy)          # a point-in-time value at year end sits in both
    return cols


def decimals(rec):
    vp = str(rec.get("value_printed") or rec.get("value") or "")
    m = re.search(r"\d[\d,]*\.(\d+)", vp)
    return len(m.group(1)) if m else 0


def sig_digits(rec, v):
    digits = re.sub(r"[^\d.]", "", str(rec.get("value_printed") or v))
    if "." in digits:
        return re.sub(r"^[0.]+", "", digits.replace(".", ""))
    return re.sub(r"^0+", "", digits).rstrip("0")


def label_support_needed(v, sig):
    """Small values and values with few significant digits match by chance; they need label
    support (MLM: "$9 million" matched an unrelated 9, "approximately 500 quarries" a 500)."""
    if abs(v) < 100:
        return 0.35
    if len(sig) <= 3:
        return 0.15
    return 0.0


def load_grid(path):
    with open(path, encoding="utf-8") as fh:
        grid = list(csv.DictReader(fh))
    for g in grid:
        val = g.get("value") or ""
        g["num"] = float(val) if re.match(r"^-?\d+(\.\d+)?([eE][-+]?\d+)?$", val) else None
        g["text"] = (g.get("label") or "") + " " + (g.get("section") or "")
    return grid


def load_records(pattern):
    recs = []
    for f in sorted(glob.glob(pattern)):
        with open(f, encoding="utf-8") as fh:
            lines = fh.read().splitlines()
        for i, ln in enumerate(lines, 1):
            ln = ln.strip()
            if not ln:
                continue
            try:
                r = json.loads(ln)
            except json.JSONDecodeError:
                continue
            r["_src"] = "%s:%d" % (os.path.basename(f), i)
            recs.append(r)
    return recs


def _cell(g):
    return {"_sheet": g["sheet"], "_row": int(g["row"]), "_period": g["period"],
            "_label": (g.get("label") or "")[:90], "_cell": g.get("value", "")}


def classify(recs, grid, fy_end=12):
    by_period = defaultdict(list)
    for g in grid:
        by_period[g["period"]].append(g)
    out = defaultdict(list)
    for r in recs:
        kind = str(r.get("kind") or "actual").lower()
        if kind not in ACTUAL_KINDS:
            r["_class"] = "NOT_ACTUAL"; out["NOT_ACTUAL"].append(r); continue
        if r.get("value") is None:                      # "<1%", "80% to 85%": the first number stands for the figure
            m = re.search(r"\d[\d,]*(\.\d+)?", str(r.get("value_printed") or ""))
            if m:
                r["value"], r["_bound"] = float(m.group(0).replace(",", "")), True
        try:
            v = float(r.get("value"))
        except (TypeError, ValueError):
            r["_class"] = "NO_VALUE"; out["NO_VALUE"].append(r); continue
        vp = str(r.get("value_printed") or "")
        if not re.search(r"\d", vp) and (vp or v == 0):
            r["_class"] = "NIL"; out["NIL"].append(r); continue     # a printed dash
        cols = [c for c in period_cols(r, fy_end) if c in by_period]
        if not cols:
            r["_class"] = "OUT_OF_GRID"; out["OUT_OF_GRID"].append(r); continue
        several = span_of(r)
        if several and "years together" not in str(r.get("caption")):
            r["caption"] = "%s (%d years together, %d-%d)" % (r.get("caption", ""), several[1] - several[0] + 1, *several)
        cap = "%s %s %s" % (r.get("caption", ""), r.get("scope", ""), r.get("section", ""))
        unit = str(r.get("unit") or "").lower()
        is_pct = "%" in vp or "%" in unit or "percent" in unit
        # by the unit only: a caption such as "Dividends declared ($0.84 per common share)" holds a total
        per_unit = not is_pct and ("per" in unit.split() or "/" in unit or "share" in unit)
        scales = [1, 1e-2] if is_pct else ([1] if per_unit else SCALES)
        tol = 0.5 * 10 ** -decimals(r)
        hits = []
        for c in cols:
            for g in by_period[c]:
                m = g["num"]
                if m is None or several and not SPAN_ROW.search(g["text"]):
                    continue
                if any(abs(abs(m) - abs(v) * s) <= tol * s * 1.0001 + 1e-9 for s in scales):
                    s_lab = sim(cap, g["text"])
                    if not (is_pct and not PCT_ROW.search(g["text"]) and s_lab < 0.25):
                        hits.append((s_lab, g))
        if hits:
            hits.sort(key=lambda h: (-h[0], h[1]["sheet"], int(h[1]["row"])))
            best_sim, g = hits[0]
            r.update(_cell(g)); r["_sim"] = round(best_sim, 2)
            cls = "MATCHED" if best_sim >= label_support_needed(v, sig_digits(r, v)) else "WEAK"
            r["_class"] = cls; out[cls].append(r)
            r["_hits"] = {(x["sheet"], int(x["row"])): x for _, x in hits}
            continue
        best, bs = None, 0.0
        for c in cols:
            for g in by_period[c]:
                if g.get("row_type") not in ("input", "formula") or several and not SPAN_ROW.search(g["text"]):
                    continue
                sc = sim(cap, g["text"])
                if sc > bs or (sc == bs and best is not None and (g["sheet"], int(g["row"])) < (best["sheet"], int(best["row"]))):
                    best, bs = g, sc
        if best is not None and bs >= 0.6:
            r.update(_cell(best)); r["_sim"] = round(bs, 2)
            if best.get("value", "") == "":
                cls = "FILLABLE"
            elif bs >= 0.75:
                cls = "MISMATCH"
            else:
                cls = "UNMODELED"
                r["_nearest"] = "%s!%s %s (%.2f)" % (best["sheet"], best["row"], best["label"][:60], bs)
            r["_class"] = cls; out[cls].append(r)
            continue
        if best is not None:
            r["_nearest"] = "%s!%s %s (%.2f)" % (best["sheet"], best["row"], best["label"][:60], bs)
        r["_class"] = "UNMODELED"; out["UNMODELED"].append(r)
    return out


def family_key(r):
    return re.sub(r"\s+", " ", re.sub(r"[\d$%,.()]+", " ",
                  (str(r.get("caption", "")) + " | " + str(r.get("scope", ""))).lower())).strip()


def by_series(out):
    """Settle weak matches with the other periods of the same caption. The same row holding the figure in at
    least three of four periods is no coincidence: MATCHED. No row that holds most of them: UNMODELED. The rest, and a
    caption seen in one period only, stays WEAK for the agent."""
    groups = defaultdict(list)
    for cls in ("MATCHED", "WEAK"):
        for r in out[cls]:
            if r.get("_hits"):
                groups[family_key(r)].append(r)
    for rs in groups.values():
        weak = [r for r in rs if r["_class"] == "WEAK"]
        # a value repeated in two periods (or in FY and 4Q) counts once, and a zero proves nothing
        values = {abs(float(r["value"])): r for r in rs if float(r["value"])}
        if not weak or len(values) < 2:
            continue
        seen = defaultdict(set)
        for r in rs:
            for k in r["_hits"] if float(r["value"]) else ():
                seen[k].add(abs(float(r["value"])))
        row, n = max(((k, len(v)) for k, v in seen.items()), key=lambda t: (t[1], -t[0][1], t[0][0]))
        long = all(len(sig_digits(r, v)) >= 3 for v, r in values.items())
        for r in weak:
            if n >= 0.75 * len(values) and (n >= 3 or long):
                if row not in r["_hits"]:
                    continue
                r.update(_cell(r["_hits"][row]))
                new = "MATCHED"
            elif n < 0.75 * len(values):
                r["_nearest"] = "by chance: %s!%s %s" % (r["_sheet"], r["_row"], r["_label"][:60])
                new = "UNMODELED"
            else:
                continue
            out["WEAK"].remove(r)
            r["_class"], r["_by"] = new, "series"
            out[new].append(r)
    for rs in out.values():
        for r in rs:
            r.pop("_hits", None)
    return out


def families(unmodeled):
    fam = defaultdict(list)
    for r in unmodeled:
        fam[family_key(r)].append(r)
    out = []
    for k, rs in fam.items():
        periods = sorted({str(x.get("period")) for x in rs})
        out.append({"family": k, "records": len(rs), "periods": periods,
                    "recurring": len(periods) >= 2,
                    "docs": sorted({str(x.get("doc_id")) for x in rs}),
                    "examples": [{k2: x.get(k2) for k2 in ("doc_id", "locator", "caption", "scope", "period",
                                                           "value_printed", "unit", "form")} for x in rs[:2]],
                    "nearest_row": rs[0].get("_nearest", "")})
    out.sort(key=lambda f: (-int(f["recurring"]), -f["records"], f["family"]))
    return out


def blanks_without_source(grid, fillable, periods=None):
    pointed = {(r["_sheet"], r["_row"], r["_period"]) for r in fillable}
    res = []
    for g in grid:
        if g.get("row_type") != "input" or g.get("value", "") != "":
            continue
        if periods and g["period"] not in periods:
            continue
        if (g["sheet"], int(g["row"]), g["period"]) not in pointed:
            res.append({"sheet": g["sheet"], "row": int(g["row"]), "label": g["label"],
                        "section": g.get("section", ""), "period": g["period"],
                        "comment": g.get("comment", "")})
    return res


def triage_parts(aud, unmodeled, weak, size):
    """One short line per group of figures, for the agents that decide: triage/part_NN.md. Unmodeled groups (u) and
    weak matches (w) of the same table or page stand together. Returns the number of parts."""
    place = lambda r: (str(r.get("doc_id")), [int(x) for x in re.findall(r"\d+", str(r.get("locator")))[:2]])
    items = [("u", rs) for rs in unmodeled.values()] + [("w", rs) for rs in weak.values()]
    items.sort(key=lambda t: (place(t[1][0]), t[0]))
    ids, lines = {}, []
    for n, (kind, rs) in enumerate(items, 1):
        i = "%s%04d" % (kind, n)
        by, every = {}, defaultdict(list)
        for r in rs:
            by.setdefault(str(r.get("period")), r)
            if str(r.get("value_printed")) not in [str(x.get("value_printed")) for x in every[str(r.get("period"))]]:
                every[str(r.get("period"))].append(r)
        # one sentence, several numbers ("76% by truck, 20% by rail and 4% by water"): show them all
        said = lambda p: " / ".join(str(x.get("value_printed")) for x in every[p][:6])
        show = sorted(by, key=lambda p: (p[-2:], p), reverse=True)[:3]
        r = rs[0]
        ids[i] = {"family": family_key(r), "periods": sorted(by), "records": len(rs), "caption": str(r.get("caption"))[:200], "scope": str(r.get("scope"))[:60],
                  "found": [[p, x.get("value_printed"), x.get("unit"), x.get("doc_id"), x.get("locator")] for p in sorted(by)[:12] for x in every[p][:6]]}
        lines.append("%s | %s | %s | %s | %s%s | %s, %s%s" % (
            i, str(r.get("scope"))[:40], " ".join(str(r.get("caption")).split())[:110], "; ".join("%s: %s" % (p, said(p)) for p in show),
            str(r.get("unit") or "")[:18], ", %d periods" % len(by) if len(by) > 3 else "", r.get("doc_id"), str(r.get("locator"))[:34],
            (" | FOUND IN %s|%s %s" % (r["_sheet"], r["_row"], r["_label"][:44]) if kind == "w" else "") + (" | script only" if all(x.get("by") == "script" for x in rs) else "")))
    d = os.path.join(aud, "triage")
    os.makedirs(d, exist_ok=True)
    for f in glob.glob(os.path.join(d, "part_*.md")):
        os.remove(f)
    n = max(1, -(-len(lines) // size)) if lines else 0
    step = -(-len(lines) // n) if n else 0
    for k in range(n):
        with open(os.path.join(d, "part_%02d.md" % (k + 1)), "w", encoding="utf-8") as f:
            f.write("id | scope | caption | values by period | unit | place%s\n\n" % " | for w: the row of the model that holds the same number" + "\n".join(lines[k * step:(k + 1) * step]) + "\n")
    with open(os.path.join(aud, "triage_items.json"), "w", encoding="utf-8") as f:
        json.dump(ids, f, ensure_ascii=False)
    return n


def write_jsonl(path, items):
    with open(path, "w", encoding="utf-8") as f:
        for x in items:
            f.write(json.dumps(x, ensure_ascii=False, sort_keys=True) + "\n")


def run(aud, grid_path=None, extract="extract/*.jsonl", new_periods=None, fy_end=12, sample=20, seed=1, part=1300):
    grid = load_grid(grid_path or os.path.join(aud, "grid.csv"))
    recs = load_records(os.path.join(aud, extract))
    recs += load_records(os.path.join(aud, "extract", "rest", "*.jsonl"))     # tables of documents no agent read (audit_tables.py rest)
    out = by_series(classify(recs, grid, fy_end))
    for cls in CLASSES:
        write_jsonl(os.path.join(aud, "m_%s.jsonl" % cls.lower()), out[cls])
    weak = defaultdict(list)
    for r in out["WEAK"]:
        weak[family_key(r)].append(r)
    write_jsonl(os.path.join(aud, "weak_families.jsonl"), [
        {"family": k, "sheet": rs[0]["_sheet"], "caption": str(rs[0].get("caption"))[:160], "docs": sorted({str(x.get("doc_id")) for x in rs})[:3],
         "found": ["%s: %s %s in %s|%s %s" % (x.get("period"), x.get("value_printed"), x.get("unit"), x["_sheet"], x["_row"], x["_label"][:50]) for x in rs[:4]]}
        for k, rs in sorted(weak.items())])
    un = defaultdict(list)
    for r in out["UNMODELED"]:
        un[family_key(r)].append(r)
    parts = triage_parts(aud, un, weak, part)
    fams = families(out["UNMODELED"])
    write_jsonl(os.path.join(aud, "unmodeled_families.jsonl"), fams)
    periods = set(new_periods) if new_periods else None
    no_src = blanks_without_source(grid, out["FILLABLE"], periods)
    write_jsonl(os.path.join(aud, "blank_no_source.jsonl"), no_src)
    rnd = random.Random(seed)
    pick = rnd.sample(out["MATCHED"], min(sample, len(out["MATCHED"])))
    with open(os.path.join(aud, "sample_check.md"), "w", encoding="utf-8") as f:
        f.write("# Sample check: is each matched row the same measure?\n\n"
                "Mark each line SAME or WRONG. More than one WRONG in 20: tighten the matcher, rerun.\n\n"
                "| # | caption (document) | value printed | period | matched row | cell | sim | SAME/WRONG |\n"
                "|---|---|---|---|---|---|---|---|\n")
        for i, r in enumerate(pick, 1):
            f.write("| %d | %s (%s) | %s | %s | %s!%s %s | %s | %s | |\n" % (
                i, str(r.get("caption", ""))[:70].replace("|", "/"), r.get("doc_id", ""),
                r.get("value_printed", r.get("value")), r.get("period"), r["_sheet"], r["_row"],
                r["_label"][:50].replace("|", "/"), r["_cell"], r["_sim"]))
    lines = ["records read: %d" % len(recs)]
    lines += ["%s: %d" % (c, len(out[c])) for c in CLASSES]
    lines.append("for triage: %d groups in %d parts (triage/part_NN.md)" % (len(un) + len(weak), parts))
    lines.append("unmodeled families: %d (recurring %d)" % (len(fams), sum(x["recurring"] for x in fams)))
    scope = ",".join(sorted(periods)) if periods else "all periods"
    lines.append("blank input cells in scope (%s) with no fillable record: %d" % (scope, len(no_src)))
    lines.append("sample check: %d MATCHED records in sample_check.md" % len(pick))
    text = "\n".join(lines) + "\n"
    with open(os.path.join(aud, "match_summary.md"), "w", encoding="utf-8") as fh:
        fh.write(text)
    return out, text


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("audit_dir")
    ap.add_argument("--grid")
    ap.add_argument("--extract", default="extract/*.jsonl", help="glob relative to AUDIT_DIR")
    ap.add_argument("--new-periods", help="comma-separated: limit blank_no_source to these columns (light mode)")
    ap.add_argument("--fy-end-month", type=int, default=12)
    ap.add_argument("--sample", type=int, default=20)
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--part", type=int, default=1300, help="groups per triage part")
    a = ap.parse_args(argv)
    if not 1 <= a.fy_end_month <= 12:
        ap.error("--fy-end-month must be 1-12")
    periods = [p.strip() for p in a.new_periods.split(",")] if a.new_periods else None
    _, text = run(a.audit_dir, a.grid, a.extract, periods, a.fy_end_month, a.sample, a.seed, a.part)
    sys.stdout.write(text)


if __name__ == "__main__":
    main()
