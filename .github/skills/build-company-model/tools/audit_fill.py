#!/usr/bin/env python3
"""Step A5: put the findings of the audit-company-model skill into the workspace.

  audit_fill.py AUDIT_DIR WORKSPACE [--dry-run]

Reads AUDIT_DIR/findings/cells_to_fill.jsonl: blank cells whose printed value one reader found and another
confirmed. For each it finds the row's metric and the plan document, converts the unit and writes
  raw/observations/auditfill-<audit folder>.jsonl   accepted values, ready for the next build
  raw/auditfill_todo.md                             what an agent must do by hand, and why
It also extends the metric's applicable_periods (register and register parts) and adds a selection where an
earlier observation says "not disclosed" for the cell.

A value is written only when unit, scale and sign are certain: the unit named by the reader and the row's unit
are of one kind, the size fits the row's other values, and the sign follows the row's own observations. All
others go to the list. Nothing is guessed. Run it again after the listed documents are in the plan; the file is
written anew each time. Exit 3 when the list is not empty, 2 when nothing can be read.
"""
import argparse
import csv
import json
import re
import statistics
import sys
from collections import defaultdict
from pathlib import Path

SCALE = ((r"billion|\bbn\b", 1e9), (r"million|\bmm?\b|\bmn\b", 1e6), (r"thousand|\bk\b|000s", 1e3))
KIND = (("percent", r"%|percent|fraction|\bpct\b"), ("per unit", r"\bper\b|/"), ("shares", r"\bshares?\b"), ("weight", r"\bton(ne)?s?\b"),
        ("volume", r"cubic yard|gallon|barrel"), ("money", r"\$|usd|us dollar|dollar|eur|€|gbp|£|jpy|¥|yen|chf|cad|cny|rmb|hkd|krw|twd"),
        ("ratio", r"^x$|times|ratio"))


def jl(p):
    return [json.loads(x) for x in Path(p).read_text(encoding="utf-8").splitlines() if x.strip()] if Path(p).is_file() else []


def load(p, default):
    return json.loads(Path(p).read_text(encoding="utf-8")) if Path(p).is_file() else default


def kind_of(unit):
    u = str(unit or "").lower()
    return next((k for k, rx in KIND if re.search(rx, u)), "count" if u else "")


def scale_of(unit):
    u = re.split(r"\bper\b|/", str(unit or "").lower())[0]
    return next((f for rx, f in SCALE if re.search(rx, u)), 1.0)


def factor(said, want):
    """What the printed number is multiplied with to be in the row's unit, or None when that is not certain."""
    a, b = kind_of(said), kind_of(want)
    if a == "money" and b == "per unit" and scale_of(said) == 1.0:
        return 1.0                              # "$ 2.34" for a per-share row: the size check below decides
    if not a or a != b:
        return None
    if a == "percent":
        whole = lambda u: "fraction" not in str(u).lower()
        return 1.0 if whole(said) == whole(want) else 0.01 if whole(said) else 100.0
    if a == "per unit":
        tail = lambda u: re.sub(r"[^a-z]", "", re.split(r"\bper\b|/", str(u).lower(), maxsplit=1)[1]).rstrip("s")
        if tail(said) != tail(want) or scale_of(said) != scale_of(want):
            return None
        return 1.0
    return scale_of(said) / scale_of(want)


def period_key(p):
    return (int(p[2:]), 5) if p.startswith("FY") else (2000 + int(p[2:]), int(p[0]))


def extend(ws, metric_id, period):
    """Add the period to the metric's applicable_periods wherever the register is kept."""
    done = 0
    for f in [ws / "raw" / "metric_register.json", *sorted((ws / "raw" / "register_parts").glob("*.json"))]:
        data = load(f, None)
        hit = [m for m in (data.get("metrics", []) if isinstance(data, dict) else data or []) if isinstance(m, dict) and m.get("metric_id") == metric_id]
        change = False
        for m in hit:
            ps = m.get("applicable_periods")
            if isinstance(ps, list) and period not in ps:
                ps.append(period)
                ps.sort(key=lambda p: (not p.startswith("FY"), period_key(p)))
                change = True
        if change:
            f.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
            done += 1
    return done


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("audit")
    ap.add_argument("workspace")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args(argv)
    aud, ws = Path(a.audit), Path(a.workspace)
    raw = ws / "raw"
    found = jl(aud / "findings" / "cells_to_fill.jsonl")
    cmap = load(raw / "workbook_cell_map.json", {"cells": []})["cells"]
    if not found or not cmap:
        print("nothing to fill: %s" % ("no findings/cells_to_fill.jsonl, or it is empty" if not found else "no raw/workbook_cell_map.json; build the workspace first"))
        return 2
    row_metric = defaultdict(dict)
    for c in cmap:
        if c.get("metric_id"):
            row_metric[(c["sheet"], c["row_id"])].setdefault(c["metric_id"], set()).add(c["period"])
    reg = {m["metric_id"]: m for m in load(raw / "metric_register.json", {"metrics": []})["metrics"]}
    plan = load(raw / "document_plan.json", {"documents": []})["documents"]
    by_url = {re.sub(r"[?#].*$", "", p.get("url") or ""): p["id"] for p in plan if p.get("url") and not p.get("parent_doc_id")}
    known, planned = load(aud / "ledger" / "host" / "build_docs.json", {}), {p["id"]: p for p in plan}
    docs = {d["doc_id"]: d for d in load(aud / "docs.json", [])}
    target = raw / "observations" / ("auditfill-%s.jsonl" % re.sub(r"[^A-Za-z0-9-]", "-", aud.resolve().name))
    seen, other = defaultdict(list), defaultdict(list)
    for f in sorted((raw / "observations").glob("*.jsonl")):
        if f != target:
            for o in jl(f):
                (seen if o.get("status") == "sourced" else other)[(o.get("metric_id"), o.get("period"))].append(o)
    rows = defaultdict(list)
    for o in (x for v in seen.values() for x in v):
        if isinstance(o.get("value"), (int, float)) and o["value"]:
            rows[o["metric_id"]].append(o)
    beside = defaultdict(list)
    with open(aud / "grid.csv", encoding="utf-8") as fh:
        for g in csv.DictReader(fh):
            if g["row_id"] and re.match(r"^-?\d", g["value"]) and float(g["value"]):
                beside[(g["sheet"], g["row_id"])].append(float(g["value"]))
    obs, todo, new_docs, pick = [], [], {}, []
    for n, x in enumerate(found, 1):
        where = "%s, %s, %s" % (x["sheet"], x["label"], x["period"])
        say = lambda why: todo.append((where, "%s (%s, %s)" % (x.get("value_printed") or x.get("formula"), x.get("doc_id"), x.get("locator")), why))
        ids = row_metric.get((x["sheet"], x.get("row_id")), {})
        mid = next((k for k, ps in ids.items() if x["period"] in ps), None) or next(
            (k for k in ids if x["period"] in (reg.get(k, {}).get("applicable_periods") or [])), None) or (next(iter(ids)) if len(ids) == 1 else None)
        m = reg.get(mid)
        if not m:
            say("the row holds several definitions (%s): decide which one the value belongs to" % ", ".join(sorted(ids)) if ids else "the row has no metric in the register")
            continue
        if x.get("status") == "derivable":
            say("calculated value: add the parts as source rows and a formula")
            continue
        if x.get("value") in (None, ""):
            say("printed as a range (%s to %s): write a range observation" % (x.get("value_low"), x.get("value_high")))
            continue
        d = docs.get(x.get("doc_id"), {})
        pid = known.get(x.get("doc_id")) or by_url.get(re.sub(r"[?#].*$", "", d.get("url") or ""))
        if not pid or pid not in planned:
            new_docs[x.get("doc_id")] = d
            say("the document is not in the plan")
            continue
        f = factor(x.get("unit"), m.get("unit"))
        if f is None:
            say("unit %r against the row's %r: convert by hand" % (x.get("unit"), m.get("unit")))
            continue
        if seen.get((mid, x["period"])):
            say("the workspace already holds an observation for this cell: find out why the workbook is blank")
            continue
        v = float(x["value"]) * f
        turned = [o for o in rows[mid] if isinstance(o.get("raw_value"), (int, float)) and o["raw_value"] and (o["raw_value"] > 0) != (o["value"] > 0)]
        kept = [o for o in rows[mid] if isinstance(o.get("raw_value"), (int, float)) and o["raw_value"] and (o["raw_value"] > 0) == (o["value"] > 0)]
        near = beside[(x["sheet"], x["row_id"])]
        if turned and not kept:
            f, v = -f, -v
        elif v and len(near) >= 3 and sum((y > 0) != (v > 0) for y in near) >= 0.75 * len(near):
            say("nearly every other value of the row has the opposite sign: check the row's sign rule")
            continue
        if v and near:
            mid_size = statistics.median(abs(y) for y in near)
            room = 50 if kind_of(x.get("unit")) == kind_of(m.get("unit")) else 8
            if not mid_size / room <= abs(v) <= mid_size * room:
                say("%.6g in %s does not fit the size of the row (about %.6g): check unit and measure" % (v, m["unit"], mid_size))
                continue
        oid = "auditfill-%s-%s" % (re.sub(r"[^A-Za-z0-9]+", "-", mid), x["period"])
        obs.append({"observation_id": oid, "metric_id": mid, "period": x["period"], "basis_id": m.get("basis_id"), "kind": m.get("kind"),
                    "measurement_type": m.get("measurement_type"), "unit": m.get("unit"), "status": "sourced", "value_kind": "exact", "value": round(v, 9),
                    "source": {"doc_id": pid, "locator": x.get("locator")}, "disclosed_as": "%s (%s)" % (x.get("value_printed"), x.get("unit")),
                    "raw_value": x["value"], "raw_scale": x.get("unit"), "conversion_factor": f, "candidate_ref": "%s/findings/cells_to_fill.jsonl#L%d" % (aud.name, n),
                    "source_url": planned[pid].get("url"), "limitations": "", "read_by": x.get("readers"), "confirmed_by": x.get("confirmed_by") or x.get("by")})
        if other.get((mid, x["period"])):
            pick.append({"metric_id": mid, "period": x["period"], "observation_id": oid,
                         "evidence_reason": "independent audit: printed at %s, %s; confirmed by a second reader" % (pid, x.get("locator"))})
    if not a.dry_run:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text("".join(json.dumps(o, ensure_ascii=False) + "\n" for o in obs), encoding="utf-8")
        wider = sum(bool(extend(ws, o["metric_id"], o["period"])) for o in obs)
        if pick:
            sel = load(raw / "selections.json", {"selections": []})
            have = {(s["metric_id"], s["period"]) for s in sel["selections"]}
            sel["selections"] += [s for s in pick if (s["metric_id"], s["period"]) not in have]
            (raw / "selections.json").write_text(json.dumps(sel, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        out = ["# Findings of %s to do by hand" % aud.name, ""]
        if new_docs:
            out += ["## Documents to add to the plan first, then run audit_fill.py again", *["- %s: %s, %s, %s" % (k, d.get("title"), d.get("date"), d.get("url")) for k, d in new_docs.items()], ""]
        out += ["## Cells", *["- %s: %s. %s" % t for t in todo], ""]
        (raw / "auditfill_todo.md").write_text("\n".join(out), encoding="utf-8")
        print("periods added to the register for %d values; %d selections over an earlier 'not disclosed'" % (wider, len(pick)))
    print("findings: %d | written as observations: %d | by hand: %d%s%s" % (len(found), len(obs), len(todo),
          " | documents to add to the plan: %d" % len(new_docs) if new_docs else "", " (dry run, nothing written)" if a.dry_run else " -> raw/auditfill_todo.md" if todo else ""))
    return 3 if todo else 0


if __name__ == "__main__":
    sys.exit(main())
