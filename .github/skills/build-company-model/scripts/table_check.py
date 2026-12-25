#!/usr/bin/env python3
"""Compare every printed table row with the model BY VALUE AND PERIOD (used by disclosure_inventory.py).

The denominator is what the documents print, not what the build planned. For each row of
raw/tables/*.jsonl the script looks for ONE model row that holds the printed values in the same
periods (thousands, millions and percent forms allowed, sign ignored, tolerance = the printed
rounding). A name match alone never counts: "Gross profit" of one segment is not covered by the
company total. Rows nothing covers are grouped by row name and table heading; a group that prints
two or more periods is recurring and needs a row or a decision.

Also returned, for rows the model does hold: `fillable` -- the model cell is blank and a document
prints a number for the row of the same name in that period; `differs` -- the model holds a value
that no document prints for that name and period (a possible wrong value; look at each once).
"""
import bisect
import collections
import hashlib
import json
import re
from pathlib import Path

import table_store

FORMULA_SHEETS = {"Revenue Model", "Cost Structure", "Unit Economics", "Algorithm"}
TITLE_NOISE = re.compile(r"\((?:in|amounts|dollars|unaudited)[^)]*\)|\b(?:continued|unaudited|and subsidiary companies|"
                         r"the following (?:table|tables)|as follows|are detailed|is detailed|set forth|sets forth|below)\b", re.I)


PAGE_FURNITURE = re.compile(r"^(?:part\s+[ivx]+|item\s+\d+[a-c]?\.?|form\s+(?:10|20|8|6|40)-?\w*(?:\s+summary)?|page|table of contents|"
                            r"exhibit\b.*|\(?\d+[a-z]?\)?\.?|signatures?)$", re.I)
# standard disclosures that are not model rows for any company; each is listed as auto-excluded, never hidden
AUTO_SCOPE = (
    (re.compile(r"projected adjusted|projected ebitda|\boutlook\b|\bguidance\b", re.I), "guidance",
     "projection table: belongs to the guide records, not to actuals"),
    (re.compile(r"comparing the performance of our common stock|cumulative total (?:shareholder |stockholder )?return|performance graph", re.I),
     "market_statistic", "share-price performance graph"),
    (re.compile(r"risk[- ]free (?:interest )?rate|expected (?:term|volatility|life)|dividend yield|"
                r"fair value of (?:performance|restricted|stock|options|sosars)[^.]*estimated", re.I), "valuation_input",
     "valuation inputs of share-based awards"),
    (re.compile(r"positions? and ages?|executive officers", re.I), "boilerplate", "list of officers"),
    (re.compile(r"documents incorporated by reference|indicate by check mark|exhibit index|cross.reference (?:sheet|index|table)", re.I),
     "boilerplate", "cover page, contents or exhibit list"),
)


def noise(label, cells, guessed):
    """Page furniture, footnote markers and lists: a row whose only number is a page, a marker or an age."""
    if PAGE_FURNITURE.match(label.strip()):
        return True
    small = all(re.fullmatch(r"\(?\d{1,3}\)?", c["s"].strip()) and abs(c["v"]) < 200 for _, c in cells)
    return guessed and small and len(cells) == 1


def marks(label):
    """Years and rates inside a row name ("4.50% notes due 2025"): two rows that differ in them are two rows."""
    return frozenset(re.findall(r"\b(?:19|20)\d\d\b|\d+(?:\.\d+)?%", label))


def digits(text):
    d = re.sub(r"[^\d.]", "", text)
    d = d.replace(".", "").lstrip("0")
    return len(d.rstrip("0")) if "." not in re.sub(r"[^\d.]", "", text) else len(d)


class ModelIndex:
    """Values of every model row by period, with year-to-date and trailing-twelve-month sums."""

    def __init__(self, values, label_set):
        self.annual, self.quarterly = values["periods"]["annual"], values["periods"]["quarterly"]
        self.window = set(self.annual) | set(self.quarterly)
        self.scale = float((values.get("spec") or {}).get("money_scale") or 1e6)
        self.rows, self.by = [], collections.defaultdict(list)
        for r in values["rows"]:
            if r["sheet"] in FORMULA_SHEETS or r["type"] in ("check", "label", "spacer"):
                continue
            i = len(self.rows)
            self.rows.append({"token": r["token"], "sheet": r["sheet"], "label": r["label"],
                              "words": label_set(r["label"]), "values": r["values"]})
            own = {p: v for p, v in r["values"].items() if isinstance(v, (int, float)) and not isinstance(v, bool) and v}
            for p, v in own.items():
                self.by[p].append((abs(v), i))
            for q in self.quarterly:               # sums of the quarters, for year-to-date and trailing columns
                m = re.match(r"^([1-4])Q(\d\d)$", q)
                if not m:
                    continue
                n, yy = int(m.group(1)), m.group(2)
                if n in (2, 3) and all("%dQ%s" % (k, yy) in own for k in range(1, n + 1)):
                    self.by["%dM%s" % (3 * n, yy)].append((abs(sum(own["%dQ%s" % (k, yy)] for k in range(1, n + 1))), i))
                at = self.quarterly.index(q)
                if at >= 3 and all(x in own for x in self.quarterly[at - 3:at + 1]):
                    self.by["TTM" + q].append((abs(sum(own[x] for x in self.quarterly[at - 3:at + 1])), i))
                if q in own:                       # a year-to-date or trailing row keeps its value in the quarter column
                    self.by["%dM%s" % (3 * n, yy)].append((abs(own[q]), i))
                    self.by["TTM" + q].append((abs(own[q]), i))
        for p in self.by:
            self.by[p].sort()

    def on_grid(self, p):
        """The window column a printed period belongs to, or None when it lies outside the window."""
        if p is None:
            return None
        if p in self.window:
            return p
        m = re.match(r"^(6|9)M(\d\d)$", p)
        if m:
            q = "%dQ%s" % (int(m.group(1)) // 3, m.group(2))
            half = "1H" + m.group(2)
            return q if q in self.window else half if half in self.window and m.group(1) == "6" else None
        m = re.match(r"^TTM([1-4]Q\d\d)$", p)
        return m.group(1) if m and m.group(1) in self.window else None

    def hits(self, p, cell, scale):
        """Model rows whose value at period p equals the printed number."""
        periods = [p]
        m = re.match(r"^4Q(\d\d)$", p)
        if m:
            periods.append("FY20" + m.group(1))
        if p.startswith("FY"):
            periods.append("4Q" + p[-2:])
        m = re.match(r"^6M(\d\d)$", p)
        if m:
            periods.append("1H" + m.group(1))
        factors = (0.01, 1.0) if cell.get("pct") else \
            tuple(dict.fromkeys(((scale / self.scale) if scale else 1.0, 1.0, 1e-3, 1e-6, 1e3, 0.01)))
        out = set()
        for q in periods:
            seq = self.by.get(q)
            if not seq:
                continue
            for f in factors:
                y = abs(cell["v"]) * f
                tol = max(0.5 * 10 ** -cell["d"] * f * 1.001, 0.0006 * y, 1e-9)
                i = bisect.bisect_left(seq, (y - tol, -1))
                while i < len(seq) and seq[i][0] <= y + tol:
                    out.add(seq[i][1])
                    i += 1
        return out


def similarity(a, b):
    return len(a & b) / len(a | b) if a and b else 0.0


def cover(index, words, cells, scale):
    """(row index or None, matched cells, similarity). One model row must hold the values."""
    found, strength = collections.Counter(), collections.Counter()
    for p, c in cells:
        for i in index.hits(p, c, scale):
            found[i] += 1
            strength[i] += min(digits(c["s"]), 5)
    best = None
    for i, n in found.items():
        s = similarity(words, index.rows[i]["words"])
        ok = (s >= 0.6
              or (n * 2 >= len(cells) and (strength[i] >= 8 or (s >= 0.3 and strength[i] >= 2)))
              or (len(cells) == 1 and strength[i] >= 5 and s > 0))
        if ok and (best is None or (n, s) > (best[1], best[2])):
            best = (i, n, s)
    return best or (None, 0, 0.0)


def cover_each(index, words, cells, scale):
    """A row whose columns name measures, not periods (reserves by state, a rollforward by segment):
    covered when three quarters of its numbers sit in model rows that share a word with it."""
    held, last = 0, None
    for p, c in cells:
        rows = [i for i in index.hits(p, c, scale) if index.rows[i]["words"] & words or digits(c["s"]) >= 5]
        if rows:
            held, last = held + 1, rows[0]
    return (last, held, 0.0) if held >= 0.75 * len(cells) else (None, 0, 0.0)


def readings(primary):
    """What an undated column of a quarterly document can be: the quarter, its year to date, trailing
    twelve months, and each a year earlier."""
    out = [primary]
    m = re.match(r"^([1-4])Q(\d\d)$", primary)
    if m:
        for yy in (int(m.group(2)), (int(m.group(2)) - 1) % 100):
            q = "%sQ%02d" % (m.group(1), yy)
            out += [q, "TTM" + q] + (["%dM%02d" % (3 * int(m.group(1)), yy)] if m.group(1) in "23" else [])
    elif primary.startswith("FY"):
        out.append("FY%d" % (int(primary[2:]) - 1))
    return list(dict.fromkeys(out))


def left_over(index, r, primary, row):
    """Numbers of a row the model already holds that sit in columns the model does not hold: trailing
    twelve months of a ratio, a proven-tons column beside the total. Yields (kind, period, cell)."""
    dated = [c["v"] for c in r["cells"] if c["p"] and c["v"]]
    moves = [abs(a - b) for a in dated for b in dated if a != b]
    for c in r["cells"]:
        p = c["p"]
        if not c["v"] or c.get("pct"):
            continue
        if p and p.startswith("TTM") and index.on_grid(p):
            hits = index.hits(p, c, r["scale"])
            if row in hits or not hits:
                yield "trailing held" if hits else "trailing", p, c
        elif p is None and primary and digits(c["s"]) >= 4:
            near = 0.6 * 10 ** -c["d"]
            if any(abs(abs(c["v"]) - m) <= near for m in moves) or any(index.hits(q, c, r["scale"]) for q in readings(primary)):
                continue
            if any(abs(c["v"]) == abs(v) for v in dated):
                continue
            yield "undated column", primary, c


def key_of(kind, words):
    return kind + hashlib.sha1(" ".join(words).encode()).hexdigest()[:11]


def heading(row, norm_words):
    """Words that name the table: its sub-heading when it has one, and its title."""
    title = norm_words(TITLE_NOISE.sub(" ", re.sub(r"\d", " ", row["title"])))[:7]
    return norm_words(re.sub(r"\d", " ", row["ctx"]))[:6], title


def compare(root, values, label_set, norm_words, keep=("reviewed",)):
    """Every printed row against the model: groups of uncovered rows, counts, `differs`, `fillable`."""
    index = ModelIndex(values, label_set)
    groups, partly, stats = {}, {}, collections.Counter()
    names = collections.defaultdict(collections.Counter)   # model row -> printed names its values were found under
    summed = collections.defaultdict(set)          # rows whose trailing figure is the sum of four model quarters
    printed = collections.defaultdict(set)         # (row index, period) -> did any document print the model's value?
    others = collections.defaultdict(dict)
    for doc, rows in table_store.all_rows(root, keep):
        info = table_store.doc_periods(doc)
        primary = next((p for p in info if p in index.window), None)
        if table_store.TRANSCRIPT_RE.search(str(doc.get("category") or doc["id"])) and not rows:
            continue
        for r in rows:
            stats["rows"] += 1
            words = label_set(r["label"]) or frozenset(norm_words(r["ctx"]))
            nonzero = [c for c in r["cells"] if c["v"]]
            if not words:
                stats["rows_without_words"] += 1
                continue
            if not nonzero:
                stats["rows_all_zero"] += 1
                continue
            cells = [(c["p"], c) for c in nonzero if index.on_grid(c["p"])]
            guessed = False
            if not cells:
                if any(c["p"] for c in nonzero):
                    stats["rows_outside_window"] += 1
                    continue
                if primary is None:
                    stats["rows_without_period"] += 1
                    continue
                cells, guessed = [(primary, c) for c in nonzero], True
            if guessed and len(cells) > 1:         # columns are different measures of one date: judge each number
                row, n, s = cover_each(index, words | frozenset(norm_words(r["ctx"])), cells, r["scale"])
            else:
                row, n, s = cover(index, words, cells, r["scale"])
            if row is not None:
                stats["rows_in_model"] += 1
                names[index.rows[row]["token"]][(words, frozenset(norm_words(r["ctx"])[:8]), marks(r["label"]))] += max(n, 1)
                for p, c in cells:
                    if row in index.hits(p, c, r["scale"]):
                        printed[(row, index.on_grid(p))].add(doc["id"])
                    elif s >= 0.75 and p in index.window and not guessed:
                        others[(row, p)].setdefault(c["s"], doc["id"])
                extra = {}
                for kind, p, c in left_over(index, r, primary, row):
                    extra.setdefault(kind, []).append((p, c))
                for _, p, _ in [(k, p, c) for k, f in extra.items() if k == "trailing held" for p, c in f]:
                    summed[index.rows[row]["token"]].add(p)
                extra.pop("trailing held", None)
                for kind, found in extra.items():
                    ctx, title = heading(r, norm_words)
                    key = key_of("P", [kind, index.rows[row]["token"]] + (sorted(words) if kind != "trailing" else []))
                    g = partly.setdefault(key, {"key": key, "kind": kind, "row": index.rows[row]["token"], "label": r["label"],
                                                "words": words, "ctx": r["ctx"], "title": r["title"], "family": key_of("T", title or ctx),
                                                "periods": set(), "docs": set(), "kinds": {"ttm" if kind == "trailing" else "period"},
                                                "examples": [], "all": [], "auto": None, "tables": set()})
                    g["periods"].update(p for p, _ in found)
                    g["docs"].add(doc["id"])
                    g["tables"].add((doc["id"], r["t"]))
                    g["all"].extend((p, c["v"], c["d"], "", c["s"], r["scale"]) for p, c in found)
                    if len(g["examples"]) < 3:
                        g["examples"].append({"doc_id": doc["id"], "table": r["t"], "row": r["r"], "period": found[0][0],
                                              "values": [c["s"] for _, c in found][:8], "scale": r["scale"]})
                continue
            if noise(r["label"], cells, guessed):
                stats["rows_page_furniture"] += 1
                continue
            if guessed:                            # no column says when: report it, never let it vanish
                stats["rows_without_period"] += 1
            ctx, title = heading(r, norm_words)
            head = ctx or title
            key = key_of("R", sorted(words) + ["|"] + head)
            g = groups.setdefault(key, {"key": key, "label": r["label"], "words": words, "ctx": r["ctx"], "title": r["title"],
                                        "family": key_of("T", title or ctx), "periods": set(), "docs": set(), "guessed": True,
                                        "examples": [], "kinds": set(), "all": [], "tables": set()})
            g["periods"].update(p for p, _ in cells)
            g["docs"].add(doc["id"])
            g["tables"].add((doc["id"], r["t"]))
            g["guessed"] &= guessed
            g["all"].extend((p, c["v"], c["d"], "pct" if c.get("pct") else "", c["s"], r["scale"]) for p, c in cells)
            if not guessed and primary:            # columns of the same row whose header names no period
                g["all"].extend((primary, c["v"], c["d"], "pct" if c.get("pct") else "", c["s"], r["scale"])
                                for c in nonzero if c["p"] is None)
            g["kinds"].update("ttm" if p.startswith("TTM") else "ytd" if re.match(r"^[69]M", p) else "period" for p, _ in cells)
            if len(g["examples"]) < 3 and not any(e["doc_id"] == doc["id"] for e in g["examples"]):
                g["examples"].append({"doc_id": doc["id"], "table": r["t"], "row": r["r"], "period": cells[0][0],
                                      "values": [c["s"] for c in nonzero][:8], "scale": r["scale"]})
    partly = {k: g for k, g in partly.items() if len(g["periods"]) >= 3
              and not (g["kind"] == "trailing" and len(summed[g["row"]]) >= 2)}
    differs, fillable = [], []
    for (row, p), seen in sorted(others.items()):
        if (row, p) in printed:
            continue
        m = index.rows[row]
        item = {"row": m["token"], "label": m["label"], "period": p, "model": m["values"].get(p),
                "printed": [{"value": v, "doc_id": d} for v, d in list(seen.items())[:4]]}
        (fillable if m["values"].get(p) is None else differs).append(item)
    for g in groups.values():
        text = " ".join((g["title"], g["ctx"], g["label"]))
        g["auto"] = next(((code, why) for rx, code, why in AUTO_SCOPE if rx.search(text)), None)
    groups.update(partly)
    return {"groups": groups, "partly": partly, "names": names, "stats": dict(stats), "differs": differs, "fillable": fillable, "index": index}


def recurring(g, min_periods=2):
    """Two different periods. A quarter and its own year-to-date column are one period."""
    ends = set()
    for p in g["periods"]:
        m = re.match(r"^(6|9)M(\d\d)$", p)
        ends.add("%dQ%s" % (int(m.group(1)) // 3, m.group(2)) if m else p[3:] if p.startswith("TTM") else p)
    return len(ends) >= min_periods


def exact_rows(index, value, decimals, period, pct):
    """Model rows holding one number quoted in a sentence."""
    return index.hits(period, {"v": value, "d": decimals, "pct": pct}, None)


def read_values(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))
