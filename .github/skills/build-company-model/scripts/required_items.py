#!/usr/bin/env python3
"""Check the finished model against a fixed list of items every company model needs.

  required_items.py WORKSPACE --values RUN/model_values.json [--out RUN/required_items.json]
      [--items references/required_items.json]

For each item: does a document print it, in which periods, and does a model row hold it?
  in_model        a row holds it for most of the periods the documents print
  partly          a row holds it, more than a quarter of the printed periods are blank
  missing         documents print it, no row holds it: blocks the build until a row is added or
                  raw/candidate_decisions.json has {"key": "REQ:<id>", "decision": "excluded",
                  "reason_code": ..., "note": ...} or {"decision": "in_model", "row": "Sheet:row_id"}
  not_printed     no document prints it (the documents searched are counted)
Exit 0 pass, 3 blocked (an item is missing), 2 unreadable input.
"""
import argparse
import collections
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import table_check  # noqa: E402
import table_store  # noqa: E402

ITEMS = Path(__file__).resolve().parent.parent / "references" / "required_items.json"


def rx(pattern):
    return re.compile(pattern, re.I) if pattern else None


def printed_places(root, items, window):
    """item id -> {"rows": [(doc, table, row, label, periods)], "sentences": [(doc, text)]}."""
    from disclosure_inventory import TRANSCRIPT_RE, doc_text, primary_period
    found = {i["id"]: {"rows": [], "sentences": [], "periods": set(), "docs": set()} for i in items}
    pats = [(i["id"], rx(i.get("printed")), rx(i.get("sentence")), rx(i.get("titles")), i.get("context")) for i in items]
    searched = 0
    for doc, rows in table_store.all_rows(root, ("reviewed",)):
        searched += 1
        for r in rows:
            cells = [c for c in r["cells"] if c["v"]]
            if not cells or len(r["label"]) > 160:
                continue
            name = (r["ctx"] + " " + r["label"]).strip()
            for key, p, _, t, context in pats:
                hit = (p and (p.search(r["label"]) or (len(r["label"].split()) <= 4 and p.search(name)))) or (t and t.search(r["title"]))
                if not hit or (context and not re.search(context, r["title"] + " " + r["ctx"], re.I)):
                    continue
                f = found[key]
                f["docs"].add(doc["id"])
                f["periods"].update(c["p"] for c in cells if c["p"] in window)
                if len(f["rows"]) < 400:
                    f["rows"].append((doc["id"], r["t"], r["r"], name[:90], [c["s"] for c in cells][:3]))
    plan = json.loads((Path(root) / "raw" / "document_plan.json").read_text(encoding="utf-8"))
    for doc in plan["documents"]:
        if doc.get("status") != "reviewed" or TRANSCRIPT_RE.search(str(doc.get("category") or doc["id"])):
            continue
        text = doc_text(Path(root), doc)
        if not text:
            continue
        flat = re.sub(r"\s+", " ", text)
        period = primary_period(doc)[1]
        for key, _, s, _, _ in pats:
            if not s:
                continue
            for m in s.finditer(flat):
                around = flat[max(0, m.start() - 60):m.end() + 120]
                if re.search(r"\d", around):
                    f = found[key]
                    f["docs"].add(doc["id"])
                    if period in window:
                        f["periods"].add(period)
                    if len(f["sentences"]) < 6:
                        f["sentences"].append((doc["id"], around.strip()))
                    break
    return found, searched


def run(root, values, items):
    root = Path(root)
    window = set(values["periods"]["annual"]) | set(values["periods"]["quarterly"])
    found, searched = printed_places(root, items, window)
    path = root / "raw" / "candidate_decisions.json"
    from disclosure_inventory import ANALYST_CODES, by_analyst
    decided = {}
    if path.is_file():
        entries = json.loads(path.read_text(encoding="utf-8"))
        entries = entries.get("decisions", entries) if isinstance(entries, dict) else entries
        decided = {str(k): d for d in entries if isinstance(d, dict)
                   for k in (d.get("keys") or [d.get("key")]) if str(k).startswith("REQ:")}
    out = []
    for item in items:
        label = rx(item["label"])
        rows = [r for r in values["rows"] if r["type"] not in ("check", "label", "spacer")
                and r["sheet"] not in table_check.FORMULA_SHEETS and label.search(r["label"])]
        if item.get("context") == "segment":       # a company total does not answer for the segments
            inside = [r for r in rows if re.search(r"segment", r["sheet"] + " " + r["label"] + " " + str(r.get("block", "")), re.I)
                      or r["sheet"] not in ("Income Statement", "Balance Sheet", "Cash Flow", "BS Detail", "Notes")]
            rows = inside
        held = collections.Counter(p for r in rows for p, v in r["values"].items() if isinstance(v, (int, float)) and not isinstance(v, bool))
        f = found[item["id"]]
        want = f["periods"]
        absent = sorted(p for p in want if not held.get(p))
        entry = {"id": item["id"], "name": item["name"], "group": item["group"], "documents": len(f["docs"]),
                 "printed_periods": len(want), "model_rows": [r["token"] for r in rows if any(v is not None for v in r["values"].values())][:6]}
        if (len(f["docs"]) < 2 or len(want) < 2) and not held:
            state = "not_printed"
        elif not held:
            state = "missing"
        elif want and len(absent) > 0.25 * len(want):
            state = "partly"
        else:
            state = "in_model"
        d = decided.get("REQ:" + item["id"])
        if state == "missing" and d:
            if d.get("decision") == "excluded" and len(str(d.get("note", "")).strip()) >= 15 and (
                    d.get("reason_code") not in ANALYST_CODES or by_analyst(d, root)):
                state, entry["decision"] = "excluded", d.get("note")
            elif d.get("decision") == "in_model" and any(
                    r["token"].split(":", 1)[-1] == str(d.get("row", "")).split(":", 1)[-1]
                    and any(v is not None for v in r["values"].values()) for r in values["rows"]):
                state, entry["model_rows"] = "in_model", [d["row"]]
        if state in ("missing", "partly"):
            entry["blank_periods"] = absent[:40]
            last = {}
            for place in f["rows"]:
                last[place[0]] = place
            entry["printed_at"] = ["%s t%s r%s: %s (%s)" % (a, b, c, d_, ", ".join(e)) for a, b, c, d_, e in list(last.values())[-4:]]
            entry["sentences"] = ["%s: %s" % x for x in f["sentences"][-2:]]
        out.append({**entry, "state": state})
    states = collections.Counter(e["state"] for e in out)
    status = "blocked" if states["missing"] else "pass"
    return {"status": status, "documents_searched": searched, "counts": dict(states), "items": out}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("workspace", type=Path)
    ap.add_argument("--values", type=Path, required=True)
    ap.add_argument("--items", type=Path, default=ITEMS)
    ap.add_argument("--out", type=Path)
    args = ap.parse_args(argv)
    try:
        table_store.build(args.workspace)
        values = json.loads(args.values.read_text(encoding="utf-8"))
        result = run(args.workspace, values, json.loads(args.items.read_text(encoding="utf-8"))["items"])
        result["workbook_sha256"] = values.get("workbook_sha256")
    except Exception as exc:  # unreadable input is never a pass
        print(json.dumps({"status": "error", "error": f"{type(exc).__name__}: {exc}"}))
        return 2
    if args.out:
        args.out.write_text(json.dumps(result, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(json.dumps({"status": result["status"], "counts": result["counts"],
                      "missing": [i["name"] for i in result["items"] if i["state"] == "missing"],
                      "partly": [i["name"] for i in result["items"] if i["state"] == "partly"]}, ensure_ascii=False))
    return 0 if result["status"] == "pass" else 3


if __name__ == "__main__":
    sys.exit(main())
