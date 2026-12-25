#!/usr/bin/env python3
"""The random sample of the standard audit (references/independent-audit.md, "Standard audit").

  python3 tools/audit_sample.py draw WORKSPACE RUN AUDIT_DIR [--blanks 120] [--values 25] [--accepted 60]
      Writes AUDIT_DIR/sample_blanks.json, AUDIT_DIR/sample_values.json and, when a script filled numbers
      (scripts/row_fill.py), AUDIT_DIR/sample_accepted.json: numbers no agent has read because a data feed
      agreed. Blanks are drawn at random
      over all sheets from the cells the model explains with a reader's or a script's reason; the
      full-year and first-quarter cells of year-to-date rows are left out (their value sits in another
      row). The draw depends only on the workbook's hash, so it can be repeated. The reader gets the
      row, the period and the values beside it, never the reason the build gave.
  python3 tools/audit_sample.py result AUDIT_DIR
      Reads AUDIT_DIR/verdicts_*.json (written by the readers) and decides. Blanks: {"key": ...,
      "verdict": "blank_is_right" | "value_found", "value", "doc_id", "locator"}. Values: {"key": ...,
      "verdict": "right" | "wrong", ...}. Three or more blanks with a printed value, or one wrong
      value, mean the full audit is needed. Two or more wrong numbers among the accepted ones mean that
      the feed check is not good enough for this company: an agent then reads every accepted number.
      Exit 0 pass, 1 full audit needed, 3 verdicts missing, 4 every accepted number needs a reader.
"""
import argparse
import json
import random
import sys
from pathlib import Path

SKILL = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SKILL / "scripts"))
LIMIT_BLANKS, LIMIT_VALUES, LIMIT_ACCEPTED = 3, 1, 2


def script_filled(ws, model):
    """{(sheet, row id, period)} of model cells whose number a script accepted without a reader."""
    p = ws / "raw" / "selected_observations.json"
    cells = json.loads(p.read_text(encoding="utf-8")).get("cells", []) if p.is_file() else []
    picked = {(c.get("metric_id"), c.get("period")) for c in (cells.values() if isinstance(cells, dict) else cells)
              if str((c.get("selected") or c.get("observation") or c).get("candidate_ref", "")).startswith("rowfill-")
              and "-read.jsonl" not in str((c.get("selected") or c.get("observation") or c).get("candidate_ref", ""))}
    periods, out = {}, set()
    for m, p in picked:
        periods.setdefault(m, set()).add(p)

    def walk(node, sheet):
        if isinstance(node, dict):
            for m in ([node["metric_id"]] if node.get("metric_id") else node.get("metric_ids") or []) if node.get("id") else []:
                out.update((sheet, node["id"], p) for p in periods.get(m, ()))
            node = list(node.values())
        for x in node if isinstance(node, list) else []:
            walk(x, sheet)
    for s in model["sheets"]:
        walk(s.get("blocks") or s.get("rows") or [], s["name"])
    return out


def draw(ws, run, out, n_blanks, n_values, n_accepted=60):
    import grid_audit
    from auto_blanks import YTD_ROW
    ws, run, out = Path(ws), Path(run), Path(out)
    model = json.loads((run / "model.json").read_text(encoding="utf-8"))
    values = {(r["sheet"], r["id"]): r["values"] for r in json.loads((run / "model_values.json").read_text(encoding="utf-8"))["rows"]}
    grid = grid_audit.Grid(run / "model.xlsx", model, None)
    rng = random.Random(grid.sha256)
    blanks, filled = [], []
    by_script = script_filled(ws, model)
    for r in grid.rows:
        ytd = bool(YTD_ROW.search(str(r["row_id"])))
        near = {p: v for p, v in (values.get((r["sheet"], r["row_id"])) or {}).items() if isinstance(v, (int, float))}
        for p, on in r["cells"].items():
            item = {"key": "%s|%s|%s" % (r["sheet"], r["row_id"], p), "sheet": r["sheet"], "section": r.get("section", ""),
                    "row": r["label"], "period": p}
            if on:
                if near.get(p) is not None:
                    filled.append({**item, "value": near[p]})
            elif not (ytd and (grid.kind(p) == "annual" or grid_audit.interim_no(p) == 1)):
                blanks.append({**item, "values_beside_it": dict(list(near.items())[-6:])})
    out.mkdir(parents=True, exist_ok=True)
    accepted = [x for x in filled if tuple(x["key"].split("|")) in by_script]
    pools = [("sample_blanks", blanks, n_blanks), ("sample_values", filled, n_values)]
    if accepted:
        pools.append(("sample_accepted", accepted, n_accepted))
    for name, pool, n in pools:
        pick = rng.sample(pool, min(n, len(pool)))
        pick.sort(key=lambda x: (grid.order.get(x["period"], 10 ** 6), x["sheet"]))   # one period's documents together
        (out / (name + ".json")).write_text(json.dumps({"workbook_sha256": grid.sha256, "population": len(pool), "items": pick},
                                                       ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        print("%s: %d drawn from %d" % (name, len(pick), len(pool)))
    return 0


def result(out):
    out = Path(out)
    said = {}
    for f in sorted(out.glob("verdicts_*.json")):
        data = json.loads(f.read_text(encoding="utf-8"))
        for v in data.get("verdicts", data) if isinstance(data, dict) else data:
            said[v.get("key")] = v
    lines, need_full, missing, reread = [], False, 0, False
    for name, bad_word, limit in (("sample_blanks", "value_found", LIMIT_BLANKS), ("sample_values", "wrong", LIMIT_VALUES),
                                  ("sample_accepted", "wrong", LIMIT_ACCEPTED)):
        if name == "sample_accepted" and not (out / (name + ".json")).is_file():
            continue
        s = json.loads((out / (name + ".json")).read_text(encoding="utf-8"))
        got = [said[i["key"]] for i in s["items"] if i["key"] in said]
        bad = [v for v in got if v.get("verdict") == bad_word]
        missing += len(s["items"]) - len(got)
        rate = len(bad) / len(got) if got else 0.0
        lines.append("%s: %d of %d checked, %d %s (%.1f%%; about %d in the whole model)" % (
            name, len(got), len(s["items"]), len(bad), bad_word.replace("_", " "), 100 * rate, round(rate * s["population"])))
        if name == "sample_accepted":
            reread |= len(bad) >= limit
        else:
            need_full |= len(bad) >= limit
    verdict = "FULL AUDIT NEEDED" if need_full else "INCOMPLETE: %d verdicts missing" % missing if missing else "PASS"
    if reread:
        lines.append("EVERY ACCEPTED NUMBER NEEDS A READER: the data feeds are not a good enough check for this company "
                     "(set \"accept\": false in the choice files and run row_fill.py again)")
    text = "\n".join([verdict] + lines)
    (out / "sample_result.md").write_text(text + "\n", encoding="utf-8")
    print(text)
    return 1 if need_full else 3 if missing else 4 if reread else 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    d = sub.add_parser("draw"); d.add_argument("workspace"); d.add_argument("run"); d.add_argument("audit_dir")
    d.add_argument("--blanks", type=int, default=120); d.add_argument("--values", type=int, default=25)
    d.add_argument("--accepted", type=int, default=60)
    r = sub.add_parser("result"); r.add_argument("audit_dir")
    a = ap.parse_args(argv)
    return draw(a.workspace, a.run, a.audit_dir, a.blanks, a.values, a.accepted) if a.cmd == "draw" else result(a.audit_dir)


if __name__ == "__main__":
    sys.exit(main())
