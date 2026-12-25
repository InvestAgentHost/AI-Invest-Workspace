#!/usr/bin/env python3
"""Search the documents again for blanks that one reader explained as "before the first" or "after the last" disclosure.

  blank_recheck.py WORKSPACE RUN [--out FILE]

`before_first_disclosure` and `after_last_disclosure` need one reader, and nobody reads those cells again. (Cencora:
International gross margin of FY2019 and FY2020 was explained that way, although a recast 10-K the reader had listed
prints 20.91% and 20.34% in a sentence.) Two searches, no agent:
  named   a table prints a number under the row's own name for that period, and no row of the model that is about
          the same thing holds the number. The row's names are the ones printed beside its filled values.
  twin    an empty "as printed" percentage whose calculated row beside it has a value for the period: that value, at
          the decimals the company prints, stands in a document of the period near the row's words.
A place is settled in one of two ways: the number goes into the cell (then it is not listed again), or a reader opens
the place and says in raw/blank_recheck.json why it is not this row's number:
  {"settled": [{"sheet": "Segments", "row_id": "intl_gm", "period": "FY2019", "doc_id": "recast-10k-fy2021",
                "by": "br-1", "why": "margin of the whole company, not of International"}]}
Exit 0 every place is settled; 3 places are open; 1 invalid entries; 2 unreadable input.
"""
import argparse
import collections
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import auto_blanks  # noqa: E402
import grid_audit  # noqa: E402
import table_check  # noqa: E402
from disclosure_inventory import doc_text, label_set, norm_words  # noqa: E402

EDGE = ("before_first_disclosure", "after_last_disclosure")
VAGUE = frozenset("print printed company percent margin total growth change ratio rate report reported state stated".split())


def reasons_of(root, run):
    """(grid, plan, {(sheet, row, period): (reason, readers)}) for every explained blank, as the grid audit decides it."""
    raw = root / "raw"
    path = lambda n: raw / n if (raw / n).exists() else None  # noqa: E731
    args = argparse.Namespace(reasons=path("blank_cells.json"), reasons_dir=path("blank_cells"),
                              cell_map=path("workbook_cell_map.json"), selected=path("selected_observations.json"))
    model = json.loads((run / "model.json").read_text(encoding="utf-8"))
    register = json.loads(path("metric_register.json").read_text(encoding="utf-8")) if path("metric_register.json") else None
    grid = grid_audit.Grid(run / "model.xlsx", model, register)
    plan = grid_audit.load_plan(path("document_plan.json"))
    entries, agents = grid_audit.load_entries(args)
    cover = grid_audit.audit(grid, entries, plan)[0]
    out = {}
    for k, (_state, chosen, _flags) in grid_audit.resolve_cells(grid, cover, grid_audit.likely_miss_flags(grid), agents).items():
        if chosen:
            readers = {str(v) for x in cover.get(k, []) if x[2] == chosen[2] for v in (x[4].get("reviewers") or [x[0]])}
            out[k] = (chosen[2], readers)
    return grid, plan or {}, out


def half_unit(text):
    m = re.search(r"\d(?:[\d,]*\d)?(\.\d+)?", str(text))
    return 0.5 * 10.0 ** -len((m[1] if m and m[1] else ".")[1:])


def same_line(row, names, label, section):
    """The printed line is this row and not a longer or a neighbouring one: no word of its own beyond the row's names, a
    word in common with the model's label, and the same sub-heading when both have one."""
    printed = label_set(row["label"]) or frozenset(norm_words(row["ctx"]))
    ctx = frozenset(norm_words(row["ctx"])[:8])
    own = set().union(*(w for w, _, _ in names)) | label_set(label) | set(norm_words(section))
    if printed - own - {"unit", "number", "average", "end"}:
        return False
    label_words = label_set(label)
    core = label_words - auto_blanks.GENERIC
    if core and not core & (printed | ctx) or not core and table_check.similarity(printed, label_words) < 0.7:
        return False
    subs = [sub for w, sub, _ in names if table_check.similarity(w, printed) >= 0.7 or w <= printed]
    return not ctx or not all(subs) or any(sub & ctx for sub in subs)


def held(cell, period_values, words, exact=False):
    """A model row about the same thing already holds this number for the period (in any scale). exact: the search over
    all periods, for a table whose column the store dated wrongly; only numbers of three digits or more count."""
    if exact and len(re.sub(r"\D", "", str(cell["s"])).strip("0")) < 3:
        return False
    x, half = abs(cell["v"]), half_unit(cell["s"])
    for v, row_words in period_values:
        same = words & row_words if not exact else row_words and (row_words <= words or words <= row_words)
        if not same and (exact or v < 100):
            continue
        for k in (1.0, 1e3) if exact else (1.0, 1e3, 1e6, 100.0):
            near = half / k + (0.0501 if abs(v * 10 - round(v * 10)) < 1e-9 and v >= 1 else 0.0)
            if abs(x / k - v) <= near + 1e-9:
                return True
    return False


def search(root, run):
    root, run = Path(root).resolve(), Path(run).resolve()
    grid, plan, why = reasons_of(root, run)
    values = json.loads((run / "model_values.json").read_text(encoding="utf-8"))
    finder = auto_blanks.Search(root)
    names_of = table_check.compare(root, values, label_set, norm_words)["names"]
    row_of = {(r["sheet"], r["id"]): r for r in values["rows"]}
    by_period, everywhere = collections.defaultdict(list), []
    for r in values["rows"]:
        w = frozenset(norm_words(r.get("label") or r["id"]))
        for p, v in r["values"].items():
            if isinstance(v, (int, float)) and v:
                by_period[p].append((abs(v), w))
                everywhere.append((abs(v), w))
    readable = {i: d for i, d in plan.items() if i in finder.readable or i in finder.text}
    covers = {p: [i for i, d in readable.items() if grid_audit.doc_covers(grid, d, p)] for p in grid.periods}
    places, looked = [], 0
    for r in grid.rows:
        k = (r["sheet"], r["row_id"])
        todo = [p for p, filled in r["cells"].items() if not filled and why.get((*k, p), ("",))[0] in EDGE
                and len(why[(*k, p)][1] - {auto_blanks.NAME}) == 1 and auto_blanks.NAME not in why[(*k, p)][1]]
        met = names_of.get((row_of.get(k) or {}).get("token"), {})
        most = max(met.values(), default=0)
        names = [n for n, c in met.items() if n[0] and c >= max(2, 0.15 * most)]
        looked += len(todo)
        for p in todo if names else ():
            found = []
            for i in sorted(covers.get(p, ()), key=lambda i: p not in (grid_audit.doc_periods(readable[i]) or [])):
                hit = next(((row, c) for row, cells in finder.find(i, names, p) if same_line(row, names, r["label"], r.get("section") or "")
                            for c in cells if c["p"] == p and c["v"] and not held(c, by_period[p], label_set(row["label"]))
                            and not held(c, everywhere, label_set(row["label"]), exact=True)), None)
                if hit:
                    title = re.sub(r"\s+", " ", str(hit[0].get("title") or ""))[:70]
                    found.append((i, "t%s r%s: %s = %s%s" % (hit[0]["t"], hit[0]["r"], hit[0]["label"][:80], hit[1]["s"], " (table: %s)" % title if title else "")))
                if len(found) == 2:                # two documents are enough to look at
                    break
            if found:
                places.append({"kind": "named", "sheet": r["sheet"], "row_id": r["row_id"], "label": r["label"], "period": p,
                               "doc_id": found[0][0], "place": "; also ".join(("" if n == 0 else i + " ") + t for n, (i, t) in enumerate(found))})
    places += twins(root, grid, readable, covers, values, {i: [x[3] for x in rows] for i, rows in finder.rows.items()})
    return places, looked


def twins(root, grid, readable, covers, values, finder_rows):
    model_rows = {(r["sheet"], r["row_id"]): r for r in grid.rows}
    pct = [r for r in values["rows"] if str(r.get("fmt", "")).startswith("pct")]
    typed = [r for r in pct if (r["sheet"], r["id"]) in model_rows]
    made = [r for r in pct if (r["sheet"], r["id"]) not in model_rows]
    texts, out = {}, []
    for r in typed:
        have = {p: v for p, v in r["values"].items() if isinstance(v, (int, float))}
        if len(have) < 3:
            continue
        places = max(len(("%g" % round(v * 100, 6)).partition(".")[2]) for v in have.values())
        near = 0.5 * 10.0 ** -places / 100 + 1e-6
        best = (0, None)
        for c in made:
            common = [p for p in have if isinstance(c["values"].get(p), (int, float))]
            same = sum(abs(have[p] - c["values"][p]) <= near for p in common)
            if len(common) >= 3 and same >= 0.8 * len(common) and same > best[0]:
                best = (same, c)
        if not best[1]:
            continue
        section = model_rows[(r["sheet"], r["id"])].get("section") or ""
        words = {w for w in norm_words("%s %s" % (section, r.get("label") or r["id"])) if len(w) > 3} - VAGUE
        for p, filled in model_rows[(r["sheet"], r["id"])]["cells"].items():
            x = best[1]["values"].get(p)
            if filled or not isinstance(x, (int, float)) or abs(x) < 1e-9:
                continue
            for d in range(max(1, places), 0, -1):
                rx = re.compile(r"(?<![\d.])\(?%s\s*(?:%%|percent)" % re.escape("%.*f" % (d, abs(x * 100))))
                hit = None
                for i in covers.get(p, ()):
                    if i not in texts:
                        texts[i] = doc_text(root, readable[i]) or ""
                    if any(c["p"] not in (p, None) and c["v"] is not None and abs(abs(c["v"]) - round(abs(x * 100), d)) < 1e-9
                           for row in finder_rows.get(i, ()) for c in row["cells"]):
                        continue                   # the same figure stands in a table under another period
                    for m in rx.finditer(texts[i]):
                        around = texts[i][max(0, m.start() - 300):m.end() + 120]
                        if len(words & set(norm_words(around))) >= max(1, 0.5 * min(len(words), 4)):
                            hit = (i, re.sub(r"\s+", " ", texts[i][max(0, m.start() - 120):m.end() + 20]).strip())
                            break
                    if hit:
                        break
                if hit:
                    out.append({"kind": "twin", "sheet": r["sheet"], "row_id": r["id"], "label": r.get("label") or r["id"], "period": p,
                                "doc_id": hit[0], "place": "calculated %.*f%%; text: ...%s" % (d, x * 100, hit[1][-150:])})
                    break
    return out


def check(root, run):
    places, looked = search(root, run)
    path = Path(root) / "raw" / "blank_recheck.json"
    given = json.loads(path.read_text(encoding="utf-8")).get("settled", []) if path.is_file() else []
    bad, done = [], {}
    for n, e in enumerate(given):
        if not all(str(e.get(f) or "").strip() for f in ("sheet", "row_id", "period", "doc_id", "by")) or len(str(e.get("why") or "").strip()) < 15:
            bad.append("settled entry %d: needs sheet, row_id, period, doc_id, by, and why (15 characters or more)" % (n + 1))
        else:
            done[(e["sheet"], e["row_id"], e["period"], e["doc_id"])] = e
    for x in places:
        e = done.get((x["sheet"], x["row_id"], x["period"], x["doc_id"]))
        x["state"] = "settled" if e else "open"
        if e:
            x["by"], x["why"] = e["by"], e["why"]
    left = sum(x["state"] == "open" for x in places)
    return {"status": "fail" if bad else "blocked" if left else "pass", "cells_searched_again": looked, "places": places,
            "open": left, "settled": len(places) - left, "invalid": bad}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("workspace", type=Path); ap.add_argument("run", type=Path); ap.add_argument("--out", type=Path)
    a = ap.parse_args(argv)
    try:
        result = check(a.workspace, a.run)
    except (OSError, ValueError, KeyError) as exc:
        print(json.dumps({"status": "error", "error": "%s: %s" % (type(exc).__name__, exc)}))
        return 2
    if a.out:
        a.out.write_text(json.dumps(result, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    for x in result["places"]:
        if x["state"] == "open":
            print("OPEN %(sheet)s | %(label)s | %(period)s | %(doc_id)s | %(place)s" % x)
    print(json.dumps({k: v for k, v in result.items() if k != "places"}, ensure_ascii=False))
    return {"pass": 0, "blocked": 3, "fail": 1}[result["status"]]


if __name__ == "__main__":
    sys.exit(main())
