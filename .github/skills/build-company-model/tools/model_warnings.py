#!/usr/bin/env python3
"""Three build warnings that never fail a build (step 4). They point at rows to look at.

  python3 tools/model_warnings.py WORKSPACE [--run RUN_DIR]

1. SAME TYPED SERIES ON TWO ROWS. Two input rows hold equal values in every period they share
   (at least two periods, at least two different values) and their labels say the same thing.
   One of them should usually be a link to the other, so a later correction reaches both.
   Rows with "YTD" in only one label are skipped (a YTD row equals the quarter in Q1).
2. SAME DATE, DIFFERENT VALUE. A point-in-time row (measurement_type "stock") holds different
   values in the fiscal-year column and the fourth-quarter column of the same date, for example
   an old and a recast segment definition. When that is on purpose, the row note must say which
   basis each column uses.
3. GUIDE ACTUAL WITH THE OPPOSITE SIGN. Every guide of a metric is positive and the linked actual is
   negative (a cost or cash outflow the model stores with a minus sign), so "above / below the guide"
   is wrong. Link the guide to a row that holds the positive figure.

Reads the latest run's model.json (raw/pipeline_state.json). Writes RUN/model_warnings.json and
prints at most 16 lines.
"""
import argparse
import json
import re
import sys
from pathlib import Path

STOP = set("the of and in for to a an on by at as from with total net per usd million millions thousands "
           "billion dollars percent".split())


def stems(s):
    s = re.sub(r"\[[^\]]*\]|\([^)]*\)", " ", (s or "").lower())
    return {t[:6] for t in re.findall(r"[a-z][a-z&/\-]+", s) if t not in STOP and len(t) > 2}


def jaccard(a, b):
    a, b = stems(a), stems(b)
    return len(a & b) / len(a | b) if a and b else 0.0


def input_rows(model):
    for s in model.get("sheets", []):
        for b in s.get("blocks", []):
            for r in b.get("rows", []):
                if r.get("type") == "input":
                    vals = {k: v for k, v in (r.get("values") or {}).items()
                            if isinstance(v, (int, float)) and not isinstance(v, bool)}
                    yield s["name"], r, vals


def same_series(model, min_label=0.6):
    rows = list(input_rows(model))
    out = []
    for i in range(len(rows)):
        sa, ra, va = rows[i]
        for j in range(i + 1, len(rows)):
            sb, rb, vb = rows[j]
            common = [p for p in va if p in vb]
            if len(common) < 2:
                continue
            if any(abs(va[p] - vb[p]) > max(1e-9, 5e-4 * abs(va[p])) for p in common):
                continue
            if len({round(va[p], 6) for p in common}) < 2:
                continue
            la, lb = ra.get("label", ""), rb.get("label", "")
            if ("ytd" in (la + ra.get("id", "")).lower()) != ("ytd" in (lb + rb.get("id", "")).lower()):
                continue
            score = jaccard(la, lb)
            if score < min_label:
                continue
            out.append({"first": "%s / %s (%s)" % (sa, ra.get("id"), la[:60]),
                        "second": "%s / %s (%s)" % (sb, rb.get("id"), lb[:60]),
                        "periods": len(common), "label_similarity": round(score, 2)})
    return out


def same_date(model):
    ann = {p["label"]: p.get("end") for p in model.get("periods", {}).get("annual", [])}
    qtr = {p["label"]: p.get("end") for p in model.get("periods", {}).get("quarterly", [])}
    pairs = [(fl, ql) for fl, fe in ann.items() for ql, qe in qtr.items() if fe and fe == qe]
    out = []
    for sheet, r, v in input_rows(model):
        if r.get("measurement_type") != "stock":
            continue
        for fl, ql in pairs:
            if fl in v and ql in v and abs(v[fl] - v[ql]) > max(1e-9, 5e-4 * abs(v[fl])):
                out.append({"row": "%s / %s (%s)" % (sheet, r.get("id"), r.get("label", "")[:60]),
                            "columns": "%s %s vs %s %s" % (fl, v[fl], ql, v[ql]),
                            "note_start": (r.get("note") or "")[:100]})
    return out


def guide_signs(model, run):
    """Guide History actuals (links into the model) whose sign is opposite to every guide of the metric."""
    sheet = next((s for s in model.get("sheets", []) if s.get("name") == "Guide History"), None)
    book, export = run / "model.xlsx", run / "model_values.json"
    if sheet is None or not book.is_file() or not export.is_file():
        return []
    import openpyxl
    wb = openpyxl.load_workbook(book)
    where = {(r[0], int(r[2])): r[1] for r in list(wb["_Model Row Map"].iter_rows(values_only=True))[1:]}
    held = {(r["sheet"], r["id"]): r["values"] for r in json.loads(export.read_text(encoding="utf-8"))["rows"]}
    plain = lambda c: (c.get("value", c.get("text")) if isinstance(c, dict) else c)
    out, metric, guides, actuals = [], None, [], []

    def close():
        if guides and actuals and all(g > 0 for g in guides):
            out.extend({"metric": metric, "year": y, "actual": v} for y, v in actuals if v < 0)

    for line in sheet.get("table", []):
        cells = [plain(c) for c in line]
        first = line[0] if line and isinstance(line[0], dict) else {}
        head = first.get("fy", "")                   # the fiscal year of the line; the sheet shows it once per year
        if first.get("row") == "group":              # the title of each metric's block
            close()
            metric, guides, actuals = re.sub(r"^\d+\. ", "", first.get("text", ""))[:60], [], []
        elif metric and len(cells) >= 9 and head:
            guides += [float(x) for x in cells[3:6] if isinstance(x, (int, float)) and not isinstance(x, bool)]
            link = re.match(r"^='?([^'!]+)'?!\$?([A-Z]+)\$?(\d+)$", str(cells[8]))
            if link and link.group(1) in wb.sheetnames:
                period = wb[link.group(1)][link.group(2) + "3"].value
                value = (held.get((link.group(1), where.get((link.group(1), int(link.group(3)))))) or {}).get(period)
                if isinstance(value, (int, float)):
                    actuals.append((head, value))
    close()
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("workspace")
    ap.add_argument("--run")
    a = ap.parse_args(argv)
    ws = Path(a.workspace)
    if a.run:
        run = Path(a.run)
    else:
        st = json.loads((ws / "raw" / "pipeline_state.json").read_text(encoding="utf-8"))
        run = Path(st["run"]) if Path(st["run"]).is_absolute() else ws / st["run"]
    model = json.loads((run / "model.json").read_text(encoding="utf-8"))
    res = {"same_typed_series": same_series(model), "same_date_different_value": same_date(model),
           "guide_actual_opposite_sign": guide_signs(model, run)}
    (run / "model_warnings.json").write_text(json.dumps(res, indent=2, ensure_ascii=False), encoding="utf-8")
    lines = ["WARNINGS (never failures; see %s/model_warnings.json)" % run.name,
             "same typed series on two rows: %d" % len(res["same_typed_series"])]
    lines += ["  %s = %s" % (x["first"], x["second"]) for x in res["same_typed_series"][:4]]
    lines.append("same date, different value (stock rows): %d" % len(res["same_date_different_value"]))
    lines += ["  %s: %s" % (x["row"], x["columns"]) for x in res["same_date_different_value"][:4]]
    lines.append("guide actuals with the opposite sign of every guide: %d" % len(res["guide_actual_opposite_sign"]))
    lines += ["  %s %s: %s" % (x["metric"], x["year"], x["actual"]) for x in res["guide_actual_opposite_sign"][:4]]
    print("\n".join(lines[:16]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
