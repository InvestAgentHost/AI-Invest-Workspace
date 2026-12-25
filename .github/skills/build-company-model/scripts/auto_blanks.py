#!/usr/bin/env python3
"""Write the blank-cell reasons a script can prove, so that agents read only the open questions.

  auto_blanks.py WORKSPACE RUN [--out raw/blank_cells/auto.json] [--pointers raw/blank_pointers.json]

RUN is a build folder (outputs/<stamp>). Run it after a build or a supporting checkpoint, before the
blank-cell sweep, then build again. Three kinds of reason are written, each only with evidence:
  in_other_row            the annual or first-quarter cell of a year-to-date row: the value sits in
                          the row it belongs to, and that row is filled in this period;
  cadence_not_disclosed   a row filled only in one cadence: every readable document of the other
                          cadence was searched for the names under which the row's values are printed;
  before_first_disclosure / after_last_disclosure   the same search over the earlier or later documents.
The search uses the names the documents print beside the row's own numbers (found by value), not the
name in the model. A row whose numbers were not found in any table gets no script reason. When the
search finds the name with a number, the place goes to the pointer file: fill the cell from there.
The script never writes not_disclosed (that needs two readers) and never explains a gap inside a series.
Exit 0; 2 unreadable input.
"""
import argparse
import collections
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import grid_audit  # noqa: E402
import table_check  # noqa: E402
import table_store  # noqa: E402
from disclosure_inventory import doc_text, label_set, norm_words  # noqa: E402

NAME = "auto"
GENERIC = frozenset("other total net sale cost asset liability income expense current amount balance rate change year tax".split())
YTD_ROW = re.compile(r"(?:^|_)ytd(?:_|$)", re.I)


def base_of(row_id):
    return re.sub(r"_+", "_", re.sub(r"(?:^|_)(?:ytd|as|filed)(?=_|$)", "_", row_id, flags=re.I)).strip("_")


class Search:
    """Printed row names of every document, and the running text for a second look."""

    def __init__(self, root):
        self.docs, self.rows, self.text, self.readable = {}, collections.defaultdict(list), {}, set()
        plan = json.loads((root / "raw" / "document_plan.json").read_text(encoding="utf-8"))
        self.plan = {d["id"]: d for d in plan["documents"] if d.get("status") == "reviewed"}
        for doc, rows in table_store.all_rows(root, ("reviewed",)):
            for r in rows:
                w = label_set(r["label"]) or frozenset(norm_words(r["ctx"]))
                if w:
                    self.rows[doc["id"]].append((w, frozenset(norm_words(r["ctx"])[:8]), table_check.marks(r["label"]), r))
            if rows:
                self.readable.add(doc["id"])
        for i, d in self.plan.items():
            t = doc_text(root, d)
            self.text[i] = [frozenset(norm_words(s)) for s in re.split(r"(?<=[.;])\s+|\n", t or "") if 20 < len(s) < 600 and re.search(r"\d", s)]

    def find(self, doc_id, names, period=None):
        """Rows of one document printed under one of the names. A generic one-word name needs the same sub-heading."""
        out = []
        for w, ctx, marks, r in self.rows.get(doc_id, ()):
            for words, sub, own in names:
                if marks != own:
                    continue
                same = table_check.similarity(w, words) >= 0.7 or (len(words) >= 2 and words <= w)
                if same and (len(words) >= 2 or not sub or sub & ctx or not ctx):
                    cells = [c for c in r["cells"] if c["v"] is not None and (period is None or c["p"] in (period, None))]
                    if cells:
                        out.append((r, cells))
                        break
        return out

    def said(self, doc_id, names, loose=False):
        """Does running text with a number use the name? For operating measures two thirds of the words are
        enough: a company words the same measure differently in quarterly and annual documents."""
        for words, _, _ in names:
            core = words - GENERIC
            if not core:
                continue
            need = max(1, -(-2 * len(core) // 3)) if loose else len(core)
            if any(len(core & s) >= need for s in self.text.get(doc_id, ())):
                return True
        return False


def run(root, folder):
    root, folder = Path(root), Path(folder)
    table_store.build(root)
    model = json.loads((folder / "model.json").read_text(encoding="utf-8"))
    values = json.loads((folder / "model_values.json").read_text(encoding="utf-8"))
    reg = root / "raw" / "metric_register.json"
    grid = grid_audit.Grid(folder / "model.xlsx", model, json.loads(reg.read_text(encoding="utf-8")) if reg.is_file() else None)
    flags = grid_audit.likely_miss_flags(grid)
    compared = table_check.compare(root, values, label_set, norm_words)
    token_of = {(r["sheet"], r["id"]): r["token"] for r in values["rows"]}
    search = Search(root)
    known = set()                                  # cells an agent or the host has already explained
    host = root / "raw" / "blank_cells.json"
    files = [host] if host.is_file() else []
    files += [f for f in sorted((root / "raw" / "blank_cells").glob("*.json")) if f.stem != NAME] \
        if (root / "raw" / "blank_cells").is_dir() else []
    for f in files:
        for e in json.loads(f.read_text(encoding="utf-8")).get("entries", []):
            scope = {"annual": grid.annual, "quarterly": grid.interim, "all": grid.periods}.get(e.get("scope"), ())
            scope = list(scope)                    # a scope entry covers only the years or quarters it names
            for side in (list(grid.annual), list(grid.interim)):
                if e.get("from") in side:
                    scope = [p for p in scope if p not in side or side.index(p) >= side.index(e["from"])]
                if e.get("to") in side:
                    scope = [p for p in scope if p not in side or side.index(p) <= side.index(e["to"])]
            for rid in e.get("row_ids") or [e.get("row_id")]:
                known.update((e.get("sheet"), rid, p) for p in (e.get("periods") or scope))
    covers = collections.defaultdict(list)
    for i, d in search.plan.items():
        for p in grid.periods:
            if grid_audit.doc_covers(grid, d, p):
                covers[p].append(i)
    kinds = {i: {grid_audit.label_kind(p) for p in (grid_audit.doc_periods(d) or [])} for i, d in search.plan.items()}
    entries, pointers, counts, open_rows = [], [], collections.Counter(), 0
    for r in grid.rows:
        if r["monthly"] or not any(r["cells"].values()):
            continue
        blank = [p for p, v in r["cells"].items() if not v and (r["sheet"], r["row_id"], p) not in known]
        if not blank:
            continue
        is_open = set(blank)
        # 1. year-to-date rows
        if YTD_ROW.search(str(r["row_id"])) or re.search(r"\bYTD\b|year.to.date", r["label"], re.I):
            if r["mtype"] in ("stock", "rate"):
                continue
            home = base_of(str(r["row_id"]))
            other = grid.any_rows.get((r["sheet"], home))
            done = [p for p in blank if other and grid.computed(r["sheet"], home, p) is not None and covers.get(p)
                    and (grid.kind(p) == "annual" or grid_audit.interim_no(p) == 1)]
            for p in done:
                docs = [i for i in covers[p] if i in search.readable][:2]
                if docs:
                    entries.append({"sheet": r["sheet"], "row_id": r["row_id"], "periods": [p], "reason": "in_other_row",
                                    "other_row": home, "relation": "ytd_as_filed", "docs": docs, "reviewers": [NAME],
                                    "note": "Year-to-date row: the full-year or first-quarter figure sits in the row it belongs to."})
                    counts["in_other_row"] += 1
            continue
        met = compared["names"].get(token_of.get((r["sheet"], r["row_id"])), {})
        most = max(met.values(), default=0)        # names met only by chance are rare beside the row's own name
        names = [k for k, n in met.items() if k[0] and n >= max(2, 0.15 * most)]
        if not names:
            open_rows += 1
            continue
        A, Q = [p for p in grid.annual if p in r["cells"]], [p for p in grid.interim if p in r["cells"]]

        def searched(periods, want):
            """(documents searched, places found) for the readable documents of one cadence covering these periods."""
            docs = sorted({i for p in periods for i in covers.get(p, ()) if want in kinds[i]})
            if any(i not in search.readable and not search.plan[i].get("no_table_reason") for i in docs):
                return None, []
            places = []
            for i in docs:
                own = [p for p in periods if i in covers.get(p, ())]
                for p in own:
                    places += [(p, i, row, cells) for row, cells in search.find(i, names, p)][:2]
                if not places and search.said(i, names, not r["statement_like"]):
                    places.append((own[0], i, None, None))
            return docs, places

        def note_places(places):
            seen = set()
            for p, i, row, cells in places:
                if p in seen or len(seen) >= 6 or p not in is_open:
                    continue
                seen.add(p)
                pointers.append({"sheet": r["sheet"], "row_id": r["row_id"], "label": r["label"], "period": p, "doc_id": i,
                                 "place": "t%s r%s: %s = %s" % (row["t"], row["r"], row["label"][:60], ", ".join(c["s"] for c in cells[:3]))
                                 if row else "named in a sentence"})

        filled_a, filled_q = [p for p in A if r["cells"][p]], [p for p in Q if r["cells"][p]]
        # 2. one cadence only
        for have, lack, kind, scope in ((filled_a, Q, "interim", "quarterly"), (filled_q, A, "annual", "annual")):
            if len(have) < 2 or not lack or not set(lack) <= is_open:
                continue
            if any(flags.get((r["sheet"], r["row_id"], p), set()) & {"Q4_GAP", "FY_GAP"} for p in lack) and r["mtype"] != "rate":
                lack_open = [p for p in lack if not flags.get((r["sheet"], r["row_id"], p), set()) & {"Q4_GAP", "FY_GAP"}]
            else:
                lack_open = lack
            docs, places = searched(lack_open, kind)
            if docs is None:
                continue
            if places:
                note_places(places)
            elif len(docs) >= 2:
                entries.append({"sheet": r["sheet"], "row_id": r["row_id"], "scope": scope, "reason": "cadence_not_disclosed",
                                "docs": docs, "reviewers": [NAME], "note": "Script search of every table and sentence in these "
                                "documents: the name printed beside this row's numbers does not appear."})
                counts["cadence_not_disclosed"] += len(lack_open)
        # 3. before the first and after the last period
        for seq, filled, kind in ((A, filled_a, "annual"), (Q, filled_q, "interim")):
            if len(filled) < 2:
                continue
            first, last = seq.index(filled[0]), seq.index(filled[-1])
            for part, reason, edge in ((seq[:first], "before_first_disclosure", filled[0]), (seq[last + 1:], "after_last_disclosure", filled[-1])):
                part = [p for p in part if p in is_open and not flags.get((r["sheet"], r["row_id"], p), set()) & {"Q4_GAP", "FY_GAP"}]
                if not part:
                    continue
                docs, places = searched(part, kind)
                if not docs:
                    continue
                if places:
                    note_places(places)
                    continue
                at_edge = [i for i in covers.get(edge, ()) if i in search.readable and kind in kinds[i]]
                if not at_edge:
                    continue
                entries.append({"sheet": r["sheet"], "row_id": r["row_id"], "periods": part, "reason": reason, "boundary": edge,
                                "comparative_checked": at_edge[0], "docs": sorted(set(docs) | {at_edge[0]}), "reviewers": [NAME],
                                "note": "Script search of every table and sentence in these documents: the name printed beside "
                                "this row's numbers does not appear."})
                counts[reason] += len(part)
    return {"entries": entries}, {"note": "The documents print this row's name in a period the model leaves blank. Read the place "
                                  "and fill the cell, or give the reason.", "places": pointers}, counts, open_rows


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("workspace", type=Path)
    ap.add_argument("run", type=Path)
    ap.add_argument("--out", type=Path)
    ap.add_argument("--pointers", type=Path)
    args = ap.parse_args(argv)
    try:
        reasons, pointers, counts, open_rows = run(args.workspace, args.run)
    except Exception as exc:
        print(json.dumps({"status": "error", "error": f"{type(exc).__name__}: {exc}"}))
        return 2
    out = args.out or args.workspace / "raw" / "blank_cells" / (NAME + ".json")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(reasons, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    where = args.pointers or args.workspace / "raw" / "blank_pointers.json"
    where.write_text(json.dumps(pointers, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(json.dumps({"status": "written", "cells_explained": dict(counts), "entries": len(reasons["entries"]),
                      "places_to_read": len(pointers["places"]), "rows_without_a_printed_name": open_rows, "out": str(out)}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
