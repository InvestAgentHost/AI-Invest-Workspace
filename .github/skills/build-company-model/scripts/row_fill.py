#!/usr/bin/env python3
"""Choose a printed row once; a script fills the other periods from the company's documents.

  row_fill.py choose WORKSPACE --id ID --doc DOC --table N [--table N ...] [--doc DOC2 --table M ...]
  row_fill.py choose WORKSPACE --id ID --schedule S1a2b3c4d5 [--schedule ...]
      Writes raw/row_choices/<ID>.json: one line per number row of those tables. With --schedule the script takes the
      newest annual and the newest quarterly document of that schedule (schedules.py), and every older one that prints a
      row the newer ones no longer have, so a whole schedule goes in without a choice. Pick the newest annual
      report and the newest quarterly report (rows with the same label become one line). Delete the lines
      you do not want; give two lines one `line` name when the company only changed the wording.
  row_fill.py run WORKSPACE [--id ID ...] [--annual-from 2015 --quarters-from 2024]
      Follows every line through all documents, compares each number with the data feeds
      (raw/feeds/, feeds.py) and writes
        raw/candidates/rowfill-<ID>.jsonl   the accepted numbers, each citing the company document
        raw/row_fill/review-<ID>.md         the numbers an agent must look at, one block per line
      The two years are the first columns of the model; state them on the first run only.
  row_fill.py apply WORKSPACE [--id ID ...]
      Adds the numbers the reviewer accepted in raw/row_fill/decisions-<ID>.json:
        {"reviewer": "<agent>", "accept": ["L012|FY2019", "L014|*"], "reject": ["L013|FY2017"],
         "take": [{"cell": "L015|FY2018", "doc": "10k-fy2019", "t": 41, "r": 7, "c": 2}]}
      "take" names a printed cell (c = its position in the row, from 1); numbers are never typed. Add
      "sign": -1 when that document prints the line with the opposite sign of the chosen row.
  row_fill.py status WORKSPACE
      Counts per choice file. Exit 3 while a number still waits for a reviewer.
  row_fill.py verify WORKSPACE
      Every script-filled record must equal the printed cell it cites and have a check. Exit 1 if not.

A number is accepted without a reader only when all of this holds: the row was found by its label or by
the prior-year columns it shares with a later document, no document prints another number for that
period, and a feed line that already agrees with this line in two other periods shows the same number. A
number from a chart picture needs no feed: two readers already read it (pictures.py).
Everything else goes to the review page. The feed is the check; the source is always the document.
"""
import argparse
import bisect
import json
import re
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import feeds  # noqa: E402
import table_store  # noqa: E402

MISS = 0.34      # a feed line may differ from the documents in at most a third as many periods as it agrees in
UNSURE = {"restated": "found by label only; its other columns differ from the line",
          "twin": "the documents print this label for more than one thing and no shared column says which row it is"}
STOP = {"the", "of", "and", "in", "to", "for", "a", "an", "on", "by", "from", "with"}
PERIOD = re.compile(r"^(?:FY20\d\d|[1-4]Q\d\d|[69]M\d\d)$")
FACTORS = (1.0, 1e6, 1e3, 1e-3, 1e-6, 100.0, 0.01)   # feed value -> printed whole-unit value


PERIOD_WORDS = set("january february march april may june july august september sept october november december jan feb mar apr jun jul aug "
                   "sep oct nov dec three six nine twelve months month ended ending quarter first second third fourth year years fiscal fy as "
                   "at reported q1 q2 q3 q4 full trailing unaudited".split())


def words(text):
    text = re.sub(r"\(\d+\)|\b\d+\b", " ", (text or "").lower().replace("&", " and "))
    return tuple(w for w in re.findall(r"[a-z]+", text) if w not in STOP)


def overlap(a, b):
    """Shared words over the smaller set; two empty texts agree, one empty text says nothing."""
    a, b = set(a), set(b)
    if not a and not b:
        return 1.0
    if not a or not b:
        return 0.5
    return len(a & b) / min(len(a), len(b))


def jaccard(a, b):
    a, b = set(a), set(b)
    return len(a & b) / len(a | b) if a | b else 1.0


def digits(text):
    return len(re.sub(r"\D", "", text).strip("0"))


def column_name(header):
    """What a column stands for besides its period: "Three Months Ended June 30, 2025 Aggregates" -> {aggregates}."""
    return frozenset(w for w in words(header) if w not in PERIOD_WORDS)


def many_columns(cells):
    """True when a row prints several numbers for one period: its columns are segments or products."""
    by = defaultdict(set)
    for c in cells:
        by[c["p"]].add(c["v"])
    return any(len(v) > 1 for v in by.values())


class Rows:
    """Every number row of the planned documents, with whole-unit values and their rounding."""

    def __init__(self, root):
        self.root = Path(root)
        _, docs = table_store.plan_docs(self.root)
        ip = self.root / "raw" / "tables" / "index.json"
        methods = json.loads(ip.read_text(encoding="utf-8"))["documents"] if ip.is_file() else {}
        self.docs, self.rows, self.by_words, self.by_value, self.by_cell = {}, [], defaultdict(list), defaultdict(list), {}
        for d in docs:
            rs = table_store.load(self.root, d["id"])
            if not rs:
                continue
            # a text layer (PDF deck) has no table titles or sections: its rows need a shared number, a label is not enough
            self.docs[d["id"]] = {**d, "when": when_of(d, rs), "plain": methods.get(d["id"], {}).get("method") == "text"}
            for r in rs:
                scale = r["scale"] or 1.0
                cells = []
                for c in r["cells"]:
                    if c["p"] and PERIOD.match(c["p"]) and c["v"] is not None:
                        k = 1.0 if c.get("pct") else scale
                        cells.append({"p": c["p"], "v": c["v"] * k, "res": k * 10 ** -c["d"], "s": c["s"],
                                      "pct": bool(c.get("pct")), "raw": c})
                row = {"doc": d["id"], "t": r["t"], "r": r["r"], "label": r["label"], "ctx": r["ctx"], "title": r["title"],
                       "scale": r["scale"], "w": words(r["label"]), "cw": words(r["ctx"]), "tw": set(words(r["title"])),
                       "cells": cells, "all": r["cells"], "matrix": many_columns(cells), "picture": r.get("picture")}
                for c in cells if row["matrix"] else ():
                    c["col"] = column_name(c["raw"].get("h", ""))
                self.by_cell[(d["id"], r["t"], r["r"])] = row
                if not cells:
                    continue
                i = len(self.rows)
                self.rows.append(row)
                self.by_words[(d["id"], row["w"])].append(i)
                for c in cells:
                    if digits(c["s"]) >= 3:
                        self.by_value[(d["id"], c["p"])].append((abs(c["v"]), i))
        for v in self.by_value.values():
            v.sort()

    def near_value(self, doc, period, value, res):
        """Rows of a document that print this value for this period."""
        pool = self.by_value.get((doc, period), ())
        lo = bisect.bisect_left(pool, (value - res, -1))
        while lo < len(pool) and pool[lo][0] <= value + res:
            yield pool[lo][1]
            lo += 1


def when_of(doc, rows):
    """Publication order: the filing date, else the newest period the document prints."""
    if doc.get("filed"):
        return str(doc["filed"])
    ends = [c["p"] for r in rows for c in r["cells"] if c["p"]]
    best = "0000"
    for p in ends:
        m = re.match(r"^FY(20\d\d)$", p) or re.match(r"^([1-4])Q(\d\d)$", p)
        if not m:
            continue
        key = "%d-02" % (int(m.group(1)) + 1) if p.startswith("FY") else "20%s-%02d" % (m.group(2), int(m.group(1)) * 3 + 1)
        best = max(best, key)
    return best


def same(a, b, res):
    """Equal within the rounding of the coarser print; signs are compared by the caller. A long number (four or
    more digits) may also differ by one in its last digit: companies round the parts and the total separately."""
    d, big = abs(abs(a) - abs(b)), max(abs(a), abs(b))
    return d <= 0.51 * res + 1e-9 * big or (big >= 1000 * res and d <= 1.02 * res)


def grain(v):
    """Rounding of a feed value, read from its trailing zeros (4,856,800,000 is rounded to 100,000), at most 0.1% of it."""
    v, g = abs(v), 1.0
    if v < 1000 or v != int(v):
        return 0.0
    while v % (g * 10) == 0:
        g *= 10
    return min(g, 0.001 * v)


def fits(known, cells):
    """(periods that agree, periods that differ, sign) of a row against the values found so far; sign 0 = no shared period."""
    good = bad = flip = 0
    for c in cells:
        k = known.get(c["p"])
        if not k:
            continue
        x = next((x for x in k if same(c["v"], x["v"], max(c["res"], x["res"]))), None)
        if x:
            good += digits(c["s"]) >= 3
            flip += (c["v"] * x["v"] < 0) - (c["v"] * x["v"] > 0)
        elif c["v"] or any(x["v"] for x in k):
            bad += 1
    return good, bad, -1 if flip > 0 else 1 if flip < 0 else 0


def view(row, col):
    """The cells of a row that belong to this line: all of them, or the ones under the line's column."""
    if not row["matrix"]:
        return row["cells"]
    return [c for c in row["cells"] if col and c["col"] == col]


def follow(line, store):
    """Values of one line in every document: {period: [{v, res, doc, t, r, how}]}."""
    known, unsure, used, wording = defaultdict(list), defaultdict(list), set(), []
    col = frozenset(words(line.get("column"))) or None
    pct = None

    def take(row, cells, how, sign):
        for c in cells:
            (unsure if how == "twin" else known)[c["p"]].append(
                {"v": c["v"] * (sign or 1), "res": c["res"], "s": c["s"], "doc": row["doc"], "t": row["t"], "r": row["r"],
                 "how": how, "raw": c["raw"], "row": row, "sign": sign})
        used.add((row["doc"], row["t"], row["r"]))
        key = (row["w"], row["cw"], frozenset(row["tw"]))
        if key not in wording and how != "twin":
            wording.append(key)

    seeds = [store.by_cell[(s["doc"], s["t"], s["r"])] for s in line["from"]]
    for s in seeds:
        cells = view(s, col)
        take(s, cells, "chosen", 1)
        pct = any(c["pct"] for c in cells) if pct is None else pct
    seed_tables = {(s["doc"], s["t"]) for s in seeds}
    order = sorted(store.docs, key=lambda d: store.docs[d]["when"], reverse=True)
    start = max(store.docs[s["doc"]]["when"] for s in seeds)
    order = [d for d in order if store.docs[d]["when"] <= start] + [d for d in reversed(order) if store.docs[d]["when"] > start]
    shared_label = False                           # some document prints this label for two different things
    for doc in order:
        pool = set()
        for w in {k[0] for k in wording}:
            pool.update(store.by_words.get((doc, w), ()))
        for p, vs in list(known.items()):
            for v, res in {(abs(x["v"]), x["res"]) for x in vs if digits(x["s"]) >= 3}:
                pool.update(store.near_value(doc, p, v, res))
        best, printed = [], defaultdict(list)
        for i in pool:
            row = store.rows[i]
            cells = view(row, col)
            if not cells or any(c["pct"] for c in cells) != bool(pct):
                continue
            lab = max(jaccard(row["w"], k[0]) for k in wording)
            exact = [k for k in wording if k[0] == row["w"]]
            ctx = max((overlap(row["cw"], k[1]) for k in exact or wording), default=0)
            title = max((overlap(row["tw"], k[2]) for k in exact or wording), default=0)
            named = not col or row["matrix"] or col <= set(row["w"]) | set(row["cw"]) | row["tw"]
            label = lab == 1 and ctx >= 0.99 and title >= 0.5 and named and (row["picture"] or not store.docs[doc]["plain"])
            if label:
                for c in cells:
                    printed[c["p"]].append(c)
            if (row["doc"], row["t"], row["r"]) in used:
                continue
            good, bad, sign = fits(known, cells)
            by_label = label and (bad == 0 or good >= bad)
            by_past = bad == 0 and ((good >= 2 and (lab >= 0.34 or title >= 0.5)) or (good == 1 and title >= 0.5 and (
                lab >= 0.6 or (lab >= 0.25 and title >= 0.75 and any(digits(c["s"]) >= 4 and c["p"] in known for c in cells)))))
            by_label = by_label and (good or not bad)
            restated = label and title >= 0.75 and bad and not good
            if restated and (doc, row["t"]) in seed_tables:
                continue                           # the other row with this label in the chosen table
            if by_label or by_past or restated:
                best.append((2 * lab + ctx + title + min(good, 3) - bad, "label" if by_label else "past" if by_past else "restated", i, sign, good))
        shared_label |= any(not same(a["v"], b["v"], max(a["res"], b["res"])) for cs in printed.values() for a in cs[:1] for b in cs[1:])
        best.sort(key=lambda x: (-x[0], x[2]))
        top = best[0][0] if best else 0
        for score, how, i, sign, good in best:
            if score >= top - 0.75:
                how = "twin" if shared_label and not good else how
                take(store.rows[i], view(store.rows[i], col), how, sign)
    for p, xs in unsure.items():
        if p not in known:
            known[p] = xs
    return known


# ---------------------------------------------------------------- feeds as the check
def compare(ln, probe):
    """(periods that agree, periods that differ, distinct strong values, factor) of a feed line against documents."""
    hit, miss, seen, factor = set(), set(), set(), None
    for p, k, strong in probe:
        cells = ln["values"].get(p)
        if not cells:
            continue
        ok = None
        for f in ((factor,) if factor else FACTORS):
            ok = next((x for v, _ in cells for x in k if v and same(v * f, x["v"], max(x["res"], grain(v) * f, abs(v * f) * 1e-6))), None)
            if ok:
                factor = factor or (f if strong else None)
                break
        if ok and strong:
            seen.add("%.4g" % abs(ok["v"]))
            hit.add(p)
        elif not ok and any(v for v, _ in cells):
            miss.add(p)
        if len(miss) > 3 and not hit:
            break
    return hit, miss, seen, factor


def feed_lines(known, all_feeds):
    """Feed lines that belong to this line: they agree with the row the agent chose, agree in two or more
    periods and rarely differ. A line that covers other years joins when it agrees with two periods an
    earlier one already confirmed (the SEC tag of a line can change over the years)."""
    probe = [(p, k, any(digits(x["s"]) >= 3 for x in k)) for p, k in known.items() if k[0]["how"] != "twin"]
    chosen = {p for p, k in known.items() if any(x["how"] == "chosen" for x in k)}
    pool = []
    for name, lines in all_feeds.items():
        for ln in lines:
            hit, miss, seen, f = compare(ln, probe)
            if len(hit) >= 2 and len(seen) >= 2 and len(miss) <= MISS * len(hit):
                pool.append((name, ln, f or 1.0, hit, miss))
    sure, out = set(chosen), []
    for need in (1, 2, 2):
        for x in [x for x in pool if x not in out]:
            if len(x[3] & sure) >= need and not x[4] & sure:
                out.append(x)
        sure = sure | set().union(*[x[3] for x in out]) if out else sure
    return [x[:3] for x in out]


def feed_signs(known, matched):
    """{line id: +1/-1}: does an SEC tag carry the sign the chosen row prints?"""
    out = {}
    for name, ln, f in matched:
        if name != "sec_xbrl":
            continue
        n = 0
        for p, xs in known.items():
            for v, _ in ln["values"].get(p, ()):
                n += sum((v * x["v"] > 0) - (v * x["v"] < 0) for x in xs if x["how"] == "chosen" and same(v * f, x["v"], max(x["res"], grain(v) * f)))
        if n:
            out[ln["id"]] = 1 if n > 0 else -1
    return out


def feed_says(period, x, matched, signs):
    """('agree' | 'older' (only a figure filed before a later one agrees) | 'differ' | None (no feed has the
    period), what the feeds print, sign of the number by the SEC tag or 0)."""
    state, shown, sign = None, [], 0
    for name, ln, f in matched:
        cells = [(v * f, filed, grain(v) * f) for v, filed in ln["values"].get(period, ())]
        if not cells:
            continue
        ok = [(filed, v) for v, filed, g in cells if same(v, x["v"], max(x["res"], g, abs(v) * 1e-6))]
        if ok:
            last = max(filed for _, filed, _ in cells)
            s = "agree" if not last or max(ok)[0] == last else "older"
            if signs.get(ln["id"]) and max(ok)[1] and x["raw"]["v"]:
                sign = signs[ln["id"]] * (1 if max(ok)[1] * x["raw"]["v"] > 0 else -1)
        else:
            s = "differ"
            shown.append("%s %s = %s" % (name, ln["label"][:40], show(cells[-1][0], x)))
        state = "agree" if "agree" in (s, state) else "older" if "older" in (s, state) else "differ"
    return state, shown, sign


def show(v, x):
    scale = 1.0 if x["raw"].get("pct") else x["row"]["scale"] or 1.0
    return ("%.6f" % (v / scale)).rstrip("0").rstrip(".")


# ---------------------------------------------------------------- one choice file
def settle(known, matched, store):
    """{period: result}: the number, where it is printed, and why it is or is not accepted."""
    signs = feed_signs(known, matched)
    home = {r["title"]: r["tw"] for r in (x["row"] for xs in known.values() for x in xs if x["how"] == "chosen")}.values()
    out = {}
    for p, xs in known.items():
        xs = sorted(xs, key=lambda x: (store.docs[x["doc"]]["when"], -x["res"]), reverse=True)
        groups = []
        for x in xs:                               # newest print first; prints of one number stay together
            g = next((g for g in groups if same(g[0]["v"], x["v"], max(g[0]["res"], x["res"])) and g[0]["v"] * x["v"] >= 0), None)
            groups.append([x]) if g is None else g.append(x)
        lead = groups[0]
        # which print to cite: the chosen row, then the same kind of table with the same sign, then the most exact
        x = min(lead, key=lambda c: (c["how"] != "chosen", c["sign"] < 0, max((overlap(c["row"]["tw"], h) for h in home), default=0) < 0.6, c["res"]))
        state, shown, tag_sign = feed_says(p, x, matched, signs)
        if not x["sign"] and tag_sign:
            x = {**x, "sign": tag_sign, "v": x["raw"]["v"] * abs(x["v"] / x["raw"]["v"]) * tag_sign}
        sure_sign = bool(x["sign"]) or not x["v"] or all(o["raw"]["v"] >= 0 for xs2 in known.values() for o in xs2)
        docs = len({c["doc"] for c in lead})
        why = []
        if len(groups) > 1:
            why.append("documents differ: " + "; ".join("%s in %s t%d r%d" % (g[0]["s"], g[0]["doc"], g[0]["t"], g[0]["r"]) for g in groups[1:4]))
        if state == "older":
            why.append("a later filing gives another number")
        elif state == "differ":
            why.append("feed differs: " + "; ".join(shown[:2]))
        elif state is None:
            why.append("no feed has this number" + (", two or more documents print it" if docs > 1 else ""))
        if x["how"] in UNSURE:
            why.append(UNSURE[x["how"]])
        if not sure_sign:
            why.append("the sign is not confirmed: this line prints both signs over the years")
        read_twice = bool(x["row"].get("picture")) and state in (None, "agree")
        out[p] = {"x": x, "feed": state, "docs": docs, "read_twice": read_twice,
                  "accept": (state == "agree" or read_twice) and len(groups) == 1 and x["how"] not in UNSURE and sure_sign,
                  "why": why, "groups": groups}
    return out


def record(line, p, x, store, check):
    d = store.docs[x["doc"]]
    row, c = x["row"], x["raw"]
    return {"candidate_key": line["line"], "caption": row["label"], "section": row["ctx"], "table_title": row["title"], "period": p,
            "column_header": c.get("h", ""), "value": c["v"], "reported_text": c["s"], "value_kind": "approximate" if c.get("approx") else "exact", "raw_scale": row["scale"],
            "unit": "%" if c.get("pct") else None, "doc_id": x["doc"], "locator": "table %d row %d (%s%s)" % (x["t"], x["r"], "picture %s: " % row["picture"].split("#")[-1] if row.get("picture") else "", row["title"][:60]),
            "source_url": d.get("url"), "source_sha256": d.get("sha256"), "transcribed_by": "row_fill.py", "check": check,
            "line_sign": -1 if x.get("sign", 1) < 0 else 1,
            **({"sign_note": "printed with the opposite sign of the chosen row: value x -1 on this line"} if x.get("sign", 1) < 0 else {})}


def order_key(p):
    m = re.match(r"^FY(20\d\d)$", p)
    if m:
        return (0, int(m.group(1)), 9)
    m = re.match(r"^([1-4])Q(\d\d)$", p)
    return (1, int(m.group(2)), int(m.group(1))) if m else (2, int(p[2:]), int(p[0]))


def write_lines(path, records):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in records), encoding="utf-8")


def choices(root, ids):
    d = Path(root) / "raw" / "row_choices"
    files = [d / (i + ".json") for i in ids] if ids else sorted(d.glob("*.json"))
    for f in files:
        yield f.stem, json.loads(f.read_text(encoding="utf-8"))


def fill(root, data, store, all_feeds):
    """[(line, results)] for the lines of one choice file; lines with one name are one line."""
    by = {}
    for ln in data["lines"]:
        by.setdefault(ln["line"], {**ln, "from": []})["from"].extend(ln["from"])
    for ln in by.values():
        known = follow(ln, store)
        yield ln, settle(known, feed_lines(known, all_feeds), store)


def window_of(root, annual_from=None, quarters_from=None):
    """The model's columns: fiscal years from one year on, quarters and year-to-date periods from another.
    The first run states them; later runs reuse raw/row_fill/window.json."""
    p = Path(root) / "raw" / "row_fill" / "window.json"
    w = json.loads(p.read_text(encoding="utf-8")) if p.is_file() else {}
    w = {"annual_from": annual_from or w.get("annual_from"), "quarters_from": quarters_from or w.get("quarters_from")}
    if not all(w.values()):
        raise SystemExit("state the model's window once: --annual-from 2015 --quarters-from 2024")
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(w) + "\n", encoding="utf-8")
    return lambda q: int(q[2:]) >= w["annual_from"] if q.startswith("FY") else 2000 + int(q[-2:]) >= w["quarters_from"]


def cmd_run(root, ids, annual_from=None, quarters_from=None):
    root = Path(root)
    store, all_feeds = Rows(root), feeds.load(root)
    if not all_feeds:
        print("no data feed in raw/feeds: every number goes to the review page (run feeds.py first)")
    inside = window_of(root, annual_from, quarters_from)
    total = defaultdict(int)
    for cid, data in choices(root, ids):
        accepted, review, state = [], ["# Numbers to look at: %s" % cid, "",
            "For each number: right row, right period, right version? Decide in raw/row_fill/decisions-%s.json "
            "(row_fill.py, top of the file). `table_store.py show` prints a table." % cid, ""], {}
        for ln, res in fill(root, data, store, all_feeds):
            res = {p: r for p, r in res.items() if inside(p)}
            if data.get("accept") is False:        # the audit found the feed check too weak for this company
                for r in res.values():
                    r["accept"], r["why"] = False, r["why"] or ["a feed agrees; a reader must confirm"]
            todo = sorted((p for p, r in res.items() if not r["accept"]), key=order_key)
            for p in sorted((p for p in res if p not in todo), key=order_key):
                accepted.append(record(ln, p, res[p]["x"], store, {"feed": "agree", "documents": res[p]["docs"]} if res[p]["feed"] == "agree" else
                                       {"feed": "none", "read_by": "two readers of the picture", "documents": res[p]["docs"]}))
            state[ln["line"]] = {"accepted": len(res) - len(todo), "open": {p: {k: res[p]["x"][k] for k in ("doc", "t", "r", "sign")} | {
                "n": res[p]["x"]["row"]["all"].index(res[p]["x"]["raw"]) + 1} for p in todo}}
            total["accepted"] += len(res) - len(todo)
            total["review"] += len(todo)
            total["lines"] += 1
            if todo:
                ok = [p for p in sorted(res, key=order_key) if res[p]["accept"]]
                review.append("## %s | %s%s" % (ln["line"], (ln.get("section") + " > ") if ln.get("section") else "", ln["caption"]))
                if ok:
                    review.append("accepted: " + ", ".join("%s %s" % (p, res[p]["x"]["s"]) for p in ok))
                same_reason = defaultdict(list)
                for p in todo:
                    x = res[p]["x"]
                    zero = "printed as zero or a dash; " if not x["v"] else ""
                    same_reason[zero + "; ".join(res[p]["why"])].append("%s %s [%s t%d r%d]" % (p, x["s"], x["doc"], x["t"], x["r"]))
                for reason, cells in same_reason.items():
                    review.append("- %s: %s" % (reason, ", ".join(cells)))
                review.append("")
        write_lines(root / "raw" / "candidates" / ("rowfill-%s.jsonl" % cid), accepted)
        out = root / "raw" / "row_fill"
        out.mkdir(parents=True, exist_ok=True)
        (out / ("review-%s.md" % cid)).write_text("\n".join(review) + "\n", encoding="utf-8")
        (out / ("state-%s.json" % cid)).write_text(json.dumps(state, ensure_ascii=False) + "\n", encoding="utf-8")
        n = sum(len(s["open"]) for s in state.values())
        print("%s: %d lines, %d numbers accepted, %d to look at -> raw/row_fill/review-%s.md" % (
            cid, len(state), sum(s["accepted"] for s in state.values()), n, cid))
    print("total: %(lines)d lines, %(accepted)d accepted, %(review)d to look at" % total)
    return 0 if total["lines"] else 3


def tables_of_schedules(root, keys):
    """[(document, [tables])] that together print every row of the schedules: the newest annual and the newest
    quarterly document, then each older one that still adds a row."""
    from schedules import row_key
    known = {s["key"]: s for s in json.loads((Path(root) / "raw" / "schedules.json").read_text(encoding="utf-8"))["schedules"]}
    _, docs = table_store.plan_docs(Path(root))
    annual = {d["id"]: any(p.startswith("FY") for p in table_store.doc_periods(d)) for d in docs}
    out = []
    for k in keys:
        if k not in known:
            raise SystemExit("no schedule %s in raw/schedules.json" % k)
        by = {}
        for doc, t in known[k]["tables"]:
            by.setdefault(doc, []).append(t)
        seen, kinds = set(), set()
        for doc, ts in by.items():                 # newest first
            rows = {row_key(r) for r in table_store.load(root, doc) if r["t"] in ts}
            if rows - seen or annual.get(doc) not in kinds:
                out.append((doc, ts))
                seen |= rows
                kinds.add(annual.get(doc))
    return out


def cmd_choose(root, cid, pairs):
    root = Path(root)
    by, order, unnamed, undated = {}, [], [], []
    for doc, tables in pairs:
        rows = [r for r in table_store.load(root, doc) if r["t"] in tables]
        if not rows:
            print("no number row in %s tables %s" % (doc, ",".join(map(str, tables))))
            return 3
        for r in rows:
            cells = [c for c in r["cells"] if c["p"] and PERIOD.match(c["p"]) and c["v"] is not None]
            if not cells:
                undated.append("%s t%d r%d %s" % (doc, r["t"], r["r"], r["label"][:40]))
                continue
            cols = [None]
            if many_columns(cells):
                cols = list(dict.fromkeys(column_name(c.get("h", "")) for c in cells))
                if frozenset() in cols or len(cols) < 2:
                    unnamed.append("%s t%d r%d %s" % (doc, r["t"], r["r"], r["label"][:40]))
                    continue
            for col in cols:
                name = " ".join(w for w in words(next(c.get("h", "") for c in cells if col is None or column_name(c.get("h", "")) == col))
                                if col and w in col)
                key = (words(r["label"]), words(r["ctx"]), col)
                if key not in by:
                    order.append(key)
                    by[key] = {"line": "%s-%03d" % (cid, len(order)), "caption": r["label"], "section": r["ctx"],
                               **({"column": name} if col else {}), "from": []}
                by[key]["from"].append({"doc": doc, "t": r["t"], "r": r["r"]})
    p = root / "raw" / "row_choices" / (cid + ".json")
    p.parent.mkdir(parents=True, exist_ok=True)
    if p.exists():
        print("%s exists; use another --id or edit it" % p.relative_to(root))
        return 2
    p.write_text(json.dumps({"id": cid, "lines": [by[k] for k in order]}, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print("%d lines -> %s (delete the ones you do not want, then: row_fill.py run)" % (len(order), p.relative_to(root)))
    if unnamed:
        print("%d rows print several numbers per period under columns without a name; read them in the document: %s" % (
            len(unnamed), "; ".join(unnamed[:6]) + (" ..." if len(unnamed) > 6 else "")))
    if undated:
        print("%d rows have no dated column; an agent reads them (table_store.py show) and writes candidate records: %s" % (
            len(undated), "; ".join(undated[:6]) + (" ..." if len(undated) > 6 else "")))
    return 0 if order else 3


def cmd_apply(root, ids):
    root = Path(root)
    store, bad = Rows(root), 0
    for cid, data in choices(root, ids):
        dp = root / "raw" / "row_fill" / ("decisions-%s.json" % cid)
        if not dp.is_file():
            continue
        dec = json.loads(dp.read_text(encoding="utf-8"))
        who = str(dec.get("reviewer") or "").strip()
        state = json.loads((root / "raw" / "row_fill" / ("state-%s.json" % cid)).read_text(encoding="utf-8"))
        lines = {ln["line"]: ln for ln in data["lines"]}
        if not who:
            print("%s: name the reviewer in the decisions file" % cid)
            return 2
        recs, done = [], set()
        for item in dec.get("take") or []:
            line, _, p = item["cell"].partition("|")
            row = store.by_cell.get((item["doc"], item["t"], item["r"]))
            cell = row["all"][item["c"] - 1] if row and 1 <= item.get("c", 1) <= len(row["all"]) else None
            if line not in lines or not cell or not PERIOD.match(p):
                print("%s: cannot take %s: no such line, row or column" % (cid, item))
                bad += 1
                continue
            x = {"doc": item["doc"], "t": item["t"], "r": item["r"], "row": row, "raw": cell, "sign": item.get("sign", 1)}
            recs.append(record(lines[line], p, x, store, {"feed": "not used", "read_by": who, "how": "take"}))
            done.add((line, p))
        for ref in dec.get("accept") or []:
            line, _, p = ref.partition("|")
            cells = state.get(line, {}).get("open", {})
            hits = [q for q in cells if p in ("*", q)]
            if not hits:
                print("%s: %s is not waiting for a decision" % (cid, ref))
                bad += 1
            for q in hits:
                if (line, q) in done or "%s|%s" % (line, q) in (dec.get("reject") or []):
                    continue
                c = cells[q]
                row = store.by_cell[(c["doc"], c["t"], c["r"])]
                x = {"doc": c["doc"], "t": c["t"], "r": c["r"], "row": row, "raw": row["all"][c["n"] - 1], "sign": c.get("sign") or 1}
                recs.append(record(lines[line], q, x, store, {"feed": "see review page", "read_by": who, "how": "accept"}))
                done.add((line, q))
        write_lines(root / "raw" / "candidates" / ("rowfill-%s-read.jsonl" % cid), recs)
        print("%s: %d numbers added after a reader's check by %s" % (cid, len(recs), who))
    return 1 if bad else 0


def counts(root):
    """{choice id: (accepted, read, rejected, open)}: what the pipeline and RESULT.md report."""
    root, out = Path(root), {}
    for f in sorted((root / "raw" / "row_fill").glob("state-*.json")):
        cid = f.stem[6:]
        state = json.loads(f.read_text(encoding="utf-8"))
        dp = f.with_name("decisions-%s.json" % cid)
        dec = json.loads(dp.read_text(encoding="utf-8")) if dp.is_file() else {}
        waiting = {(ln, p) for ln, s in state.items() for p in s["open"]}
        read = set()
        rf = root / "raw" / "candidates" / ("rowfill-%s-read.jsonl" % cid)
        if rf.is_file():
            read = {(r["candidate_key"], r["period"]) for r in map(json.loads, rf.read_text(encoding="utf-8").splitlines()) if r}
        rejected = set()
        for ref in dec.get("reject") or []:
            line, _, p = ref.partition("|")
            rejected |= {(ln, q) for ln, q in waiting if ln == line and p in ("*", q)}
        out[cid] = (sum(s["accepted"] for s in state.values()), len(read), len(rejected - read), len(waiting - read - rejected))
    return out


def verify(root):
    """Problems of the script-filled records: a number that is not the printed cell, or one nobody and nothing checked."""
    root, bad = Path(root), []
    files = sorted((root / "raw" / "candidates").glob("rowfill-*.jsonl")) if (root / "raw" / "candidates").is_dir() else []
    tables = {}
    for f in files:
        for n, line in enumerate(f.read_text(encoding="utf-8").splitlines(), 1):
            r = json.loads(line)
            ref = "%s line %d (%s %s)" % (f.name, n, r.get("candidate_key"), r.get("period"))
            m = re.match(r"^table (\d+) row (\d+)\b", r.get("locator", ""))
            if r["doc_id"] not in tables:
                tables[r["doc_id"]] = {(x["t"], x["r"]): x for x in table_store.load(root, r["doc_id"])}
            row = tables[r["doc_id"]].get((int(m.group(1)), int(m.group(2)))) if m else None
            if not row or not any(c["v"] == r["value"] and c["s"] == r["reported_text"] for c in row["cells"]):
                bad.append(ref + ": the document's table does not print this number there")
            check = r.get("check") or {}
            if check.get("feed") != "agree" and not check.get("read_by"):
                bad.append(ref + ": neither a feed nor a reader checked it")
    return bad


def summary(root):
    """One line for RESULT.md, and whether delivery may go on."""
    c, bad = counts(root), verify(root)
    if not c and not bad:
        return "Numbers filled by script (row_fill.py): not used", True
    a, r, x, o = (sum(v[i] for v in c.values()) for i in range(4))
    text = "Numbers filled by script (row_fill.py): %d accepted because a data feed agrees, %d after a reader's check, %d rejected, %d still open" % (a, r, x, o)
    return text + ("" if not bad else "; %d records FAIL: %s" % (len(bad), "; ".join(bad[:3]))), not bad and not o


def cmd_status(root):
    c = counts(root)
    for cid, (a, r, x, o) in c.items():
        print("%s: %d accepted with a feed, %d after a reader's check, %d rejected, %d open" % (cid, a, r, x, o))
    if not c:
        print("no row fill yet")
    return 3 if any(o for *_, o in c.values()) else 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("choose"); c.add_argument("workspace"); c.add_argument("--id", required=True)
    c.add_argument("--doc", action="append"); c.add_argument("--table", type=int, action="append"); c.add_argument("--schedule", action="append")
    for name in ("run", "apply"):
        s = sub.add_parser(name); s.add_argument("workspace"); s.add_argument("--id", action="append")
        if name == "run":
            s.add_argument("--annual-from", type=int); s.add_argument("--quarters-from", type=int)
    s = sub.add_parser("status"); s.add_argument("workspace")
    s = sub.add_parser("verify"); s.add_argument("workspace")
    argv = list(sys.argv[1:] if argv is None else argv)
    a = ap.parse_args(argv)
    if a.cmd == "choose":
        pairs = []                                 # each --table belongs to the --doc before it
        it = iter(argv[1:])
        for tok in it:
            if tok == "--doc":
                pairs.append((next(it), []))
            elif tok == "--table":
                if not pairs:
                    ap.error("--table comes after its --doc")
                pairs[-1][1].append(int(next(it)))
        if bool(pairs) == bool(a.schedule):
            ap.error("give either --doc with --table, or --schedule")
        return cmd_choose(a.workspace, a.id, pairs or tables_of_schedules(a.workspace, a.schedule))
    if a.cmd == "run":
        return cmd_run(a.workspace, a.id, a.annual_from, a.quarters_from)
    if a.cmd == "apply":
        return cmd_apply(a.workspace, a.id)
    if a.cmd == "verify":
        bad = verify(a.workspace)
        print("\n".join(bad[:40]) if bad else "every script-filled record equals its printed cell and has a check")
        return 1 if bad else 0
    return cmd_status(a.workspace)


if __name__ == "__main__":
    sys.exit(main())
