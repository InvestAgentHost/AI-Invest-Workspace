#!/usr/bin/env python3
"""Merge the assemblers' parts into the pipeline's inputs (research-and-verify.md §1E).

  python3 tools/merge_parts.py WORKSPACE --order Cover,IS,BS,BSD,CF,SEG,KPI,Sources [--check]
      [--drop SHEET,...] [--discard-edits]

Reads raw/register_parts/*.json ({"metrics": [...]}) and raw/layout_parts/*.json
({"sheets": [...]}, whole sheets only: each sheet belongs to one part). Writes
raw/metric_register.json and layout.json. The layout's "company" and "periods" come from
raw/layout_skeleton.json, or else from the existing layout.json; sheets in the skeleton (the
Cover and Sources tables, for example) count as one more part. --order lists every sheet, by
its short name (statement sheets) or its name (table sheets such as Cover and Sources).

Refuses (exit 1, nothing written) when: a metric_id is defined twice with different content; a
sheet comes from two parts; a sheet is missing from --order or --order names a sheet no part has;
a sheet has duplicate row ids; an input row names a metric_id that no register part defines; a
sheet of the existing layout.json would be dropped (unless named in --drop); or the register or
layout.json was changed after the last merge (an edit there would be lost: put it into the parts,
or pass --discard-edits). Before writing, the previous files are copied to
raw/merge_backups/<UTC time>/; the hashes of what was written go to raw/merge_parts_last.json.
--check compares the merge with the files on disk and writes nothing.
Prints one line per file and a one-line result.
"""
import argparse
import datetime as dt
import hashlib
import json
import shutil
import sys
from pathlib import Path


def load(p):
    return json.loads(Path(p).read_text(encoding="utf-8"))


def sheet_key(s):
    return s.get("short") or s.get("name")


def merge_register(ws, errors):
    metrics, where, extra = [], {}, {}
    for f in sorted((ws / "raw" / "register_parts").glob("*.json")):
        d = load(f)
        for k, v in d.items():
            if k == "metrics":
                continue
            if k in extra and extra[k] != v:
                errors.append("register key %r differs between parts (%s)" % (k, f.name))
            extra[k] = v
        for m in d.get("metrics", []):
            mid = m.get("metric_id")
            if not mid:
                errors.append("%s: a metric has no metric_id" % f.name)
            elif mid in where:
                if where[mid][1] != m:
                    errors.append("metric_id %s defined differently in %s and %s" % (mid, where[mid][0], f.name))
            else:
                where[mid] = (f.name, m)
                metrics.append(m)
    return {"metrics": metrics, **extra}


def merge_layout(ws, order, errors):
    skel = ws / "raw" / "layout_skeleton.json"
    base = load(skel) if skel.exists() else (load(ws / "layout.json") if (ws / "layout.json").exists() else {})
    if not base.get("company") or not base.get("periods"):
        errors.append("no company/periods: write raw/layout_skeleton.json")
    sheets, owner = {}, {}
    sources = [(skel.name, load(skel).get("sheets", []))] if skel.exists() else []
    sources += [(f.name, load(f).get("sheets", [])) for f in sorted((ws / "raw" / "layout_parts").glob("*.json"))]
    for fname, part_sheets in sources:
        for s in part_sheets:
            k = sheet_key(s)
            if k in sheets:
                errors.append("sheet %s comes from both %s and %s" % (k, owner[k], fname))
                continue
            sheets[k], owner[k] = s, fname
    missing = [k for k in sheets if k not in order]
    unknown = [k for k in order if k not in sheets]
    if missing:
        errors.append("--order does not list: %s" % ", ".join(map(str, missing)))
    if unknown:
        errors.append("--order names sheets no part has: %s" % ", ".join(unknown))
    out = {k: v for k, v in base.items() if k != "sheets"}
    out["sheets"] = [sheets[k] for k in order if k in sheets]
    return out


def validate(register, layout, errors):
    defined = {m["metric_id"] for m in register["metrics"] if m.get("metric_id")}
    for s in layout.get("sheets", []):
        ids = []
        for b in s.get("blocks", []):
            for r in b.get("rows", []):
                if r.get("id"):
                    ids.append(r["id"])
                if r.get("type", "input") == "input":
                    for mid in ([r["metric_id"]] if r.get("metric_id") else []) + list(r.get("metric_ids") or []):
                        if mid not in defined:
                            errors.append("%s row %s: metric_id %s is in no register part" % (sheet_key(s), r.get("id"), mid))
        dup = sorted({i for i in ids if ids.count(i) > 1})
        if dup:
            errors.append("%s: duplicate row ids %s" % (sheet_key(s), ", ".join(dup[:5])))


def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("workspace")
    ap.add_argument("--order", required=True, help="comma-separated sheet shorts or table names, in workbook order")
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--drop", default="", help="comma-separated sheets of the existing layout.json to leave out")
    ap.add_argument("--discard-edits", action="store_true",
                    help="overwrite a register or layout.json changed after the last merge (backed up)")
    a = ap.parse_args(argv)
    ws = Path(a.workspace)
    order = [x.strip() for x in a.order.split(",") if x.strip()]
    drop = {x.strip() for x in a.drop.split(",") if x.strip()}
    errors = []
    register = merge_register(ws, errors)
    layout = merge_layout(ws, order, errors)
    validate(register, layout, errors)
    old_layout = ws / "layout.json"
    if old_layout.exists():
        kept = {sheet_key(s) for s in layout.get("sheets", [])}
        lost = [k for k in (sheet_key(s) for s in load(old_layout).get("sheets", [])) if k not in kept and k not in drop]
        if lost:
            errors.append("the existing layout.json has sheets no part holds (they would be dropped): %s; "
                          "add them to a part or name them in --drop" % ", ".join(map(str, lost)))
    last = ws / "raw" / "merge_parts_last.json"
    if last.exists() and not a.check and not a.discard_edits:
        rec = load(last)
        for p in (ws / "raw" / "metric_register.json", old_layout):
            key = str(p.relative_to(ws))
            if p.exists() and key in rec and sha(p) != rec[key]:
                errors.append("%s was changed after the last merge; this merge would lose that change: make it "
                              "in the parts (raw/register_parts, raw/layout_parts) or pass --discard-edits" % key)
    if errors:
        print("MERGE REFUSED (%d problem(s)): %s" % (len(errors), "; ".join(errors[:8])))
        return 1
    targets = {ws / "raw" / "metric_register.json": register, ws / "layout.json": layout}
    if a.check:
        same = []
        for p, data in targets.items():
            same.append(p.exists() and load(p) == data)
            print("%s: %s" % (p.relative_to(ws), "same as on disk" if same[-1] else "DIFFERS from the file on disk"))
        print("check: merge %s the files on disk" % ("matches" if all(same) else "does NOT match"))
        return 0 if all(same) else 1
    bak = ws / "raw" / "merge_backups" / dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    for p, data in targets.items():
        if p.exists():
            bak.mkdir(parents=True, exist_ok=True)
            shutil.copy2(p, bak / p.name)
        p.write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")
        print("%s written" % p.relative_to(ws))
    (ws / "raw" / "merge_parts_last.json").write_text(
        json.dumps({str(p.relative_to(ws)): sha(p) for p in targets}, indent=1), encoding="utf-8")
    print("merged %d metrics and %d sheets%s" % (len(register["metrics"]), len(layout["sheets"]),
                                                ("; previous files in %s" % bak.relative_to(ws)) if bak.exists() else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
