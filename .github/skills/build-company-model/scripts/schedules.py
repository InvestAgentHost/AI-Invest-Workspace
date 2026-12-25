#!/usr/bin/env python3
"""List every schedule the company prints BEFORE the sheets are designed, and measure the finished model
against that list.

A schedule is a group of rows the company prints together: reserves by state, revenue by product line,
the lease table. Missing data comes in whole schedules, so the decision is made per schedule and the
rows follow. (Martin Marietta, Nov 2026: 857 rows were missing from a model that had passed its own
check; they sat in 37 schedules, and no list had ever shown the largest one.)

  schedules.py list WORKSPACE [--annual-from 2015 --quarters-from 2024]
      Groups the tables of all documents (raw/tables/) into schedules and writes
        raw/schedules.json           every schedule: key, name, rows, periods, documents, tables
        raw/schedule_list.md         the same for a reader; the ones without a decision come first
      The two years are the first columns of the model; state them once.
  schedules.py show WORKSPACE KEY
      Row names, columns and one sample document of one schedule.
  schedules.py check WORKSPACE [--stage plan] [--values RUN/model_values.json] [--out FILE]
      --stage plan  before the sheets are designed: every recurring schedule has a decision, every
                    decision is allowed, and every schedule that is in names its sheet.
      otherwise     the same, and each schedule that is in is compared with the model by value:
                    complete (90% of its rows held or decided), partly, or missing.
      Exit 0 pass, 3 blocked, 1 a decision is not allowed, 2 unreadable input.

Decisions: raw/schedule_decisions.json
  {"decisions": [
    {"schedules": ["S1a2b3c4d5"], "decision": "in", "sheet": "Reserves", "tier": "supplement", "by": "<agent>"},
    {"schedules": ["S..."], "decision": "in", "sheet": "Product Lines", "tier": "main", "by": "<agent>"},
    {"schedules": ["S..."], "decision": "out", "reason_code": "held", "home": ["Segments:east_rev"], "note": "...", "by": "<agent>"}]}

IN is the default. tier "main": the statement, segment and KPI sheets. tier "supplement": its own sheet or
a shared sheet after them, for schedules that are not central; mark a doubtful one `"close_call": true`,
so the analyst sees it in one list and can have it removed. An agent may leave a schedule OUT only for:
  one_off            one event; refused when the company prints new numbers for it in three or more periods
  guidance           outlook, targets: they belong to the guide records
  market_statistic   not a figure of this company (industry totals, share-price performance)
  held               rows that exist hold it: name them in `home`; checked by value
  no_data            page lists, exhibit index, addresses, signatures: no company figure in it
"Not core" is the analyst's word alone: {"decision": "out", "reason_code": "not_core", "by": "analyst",
"answer": "<his words>"}, and the answer must stand in raw/decisions.md (model_pipeline.py decide).
"""
import argparse
import collections
import hashlib
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import table_check  # noqa: E402
import table_store  # noqa: E402
from disclosure_inventory import label_set, model_labels, norm_words  # noqa: E402
from row_fill import column_name, window_of  # noqa: E402

OUT_CODES = ("one_off", "guidance", "market_statistic", "held", "no_data")
ANALYST_CODES = OUT_CODES + ("not_core",)
FURNITURE = re.compile(r"\bpage\s+\d|\bform\s+(?:10|20|40|8|6)-?[a-z]\b|^\W*more\W*$|^\W*\*|table of contents|annual report (?:on form|\d{4})|"
                       r"^\W*(?:part\s+[ivx]+|item\s+\d+[a-c]?)\b.{0,30}$|^\W*\(?(?:continued|unaudited|in (?:millions|thousands)[^)]*|dollars[^)]*)\)?\W*$|"
                       r"^\W*(?:quarter|year|(?:three|six|nine|twelve) months) ended\b.{0,40}$|^\W*[a-z]+ \d{1,2}, \d{4}\W*$", re.I)
STATEMENT = re.compile(r"\bstatements? of (?:earnings|income|operations|comprehensive|cash flows?|financial position|(?:total |shareholders'? |stockholders'? )?equity)|"
                       r"\bbalance sheets?\b", re.I)
NO_DATA = re.compile(r"\bexhibits?\b|incorporated by reference|^\W*(?:part\s+[ivx]+|items?\s+\d+[a-c]?)\b|signatures?|^\W*form\s+\d+-?\w\W*$|check mark", re.I)
COMPLETE = 0.9


# ---------------------------------------------------------------- tables -> schedules
def whole(v, scale):
    """A number in whole units with three significant digits: the release prints millions, the filing thousands."""
    return "%.2e" % abs(v * (scale or 1.0))


def text_key(words):
    return " ".join(sorted(words))


def row_key(r):
    """What a row is, whatever the year: its name and its sub-heading, without numbers and dates."""
    return text_key(label_set(r["label"])) + "|" + text_key(set(norm_words(re.sub(r"\d", " ", r["ctx"])))) if \
        label_set(r["label"]) or r["ctx"] else ""


def jaccard(a, b):
    return len(a & b) / len(a | b) if a or b else 1.0


def contained(a, b):
    return len(a & b) / min(len(a), len(b)) if a and b else 0.0


def names_of(rows, running):
    """(title or "", title words) of a table; a running head, a page line or a footnote is no title."""
    t = re.sub(r"\s+", " ", rows[0]["title"]).strip()
    if not t or FURNITURE.search(t) or re.sub(r"\d", "", t) in running:
        return "", frozenset()
    words = frozenset(norm_words(table_check.TITLE_NOISE.sub(" ", re.sub(r"\d", " ", t))))
    return (t, words) if words else ("", frozenset())


def blocks_of(doc, rows):
    """The tables of one document; a table that continues on the next page is one block."""
    by = collections.OrderedDict()
    for r in rows:
        by.setdefault(r["t"], []).append(r)
    seen = collections.Counter(re.sub(r"\d", "", re.sub(r"\s+", " ", rs[0]["title"])).strip() for rs in by.values())
    running = {t for t, n in seen.items() if n >= 5 and not re.search(r"following|as follows", t, re.I)}
    out = []
    for t, rs in by.items():
        title, words = names_of(rs, running)
        cols = set()
        for r in rs:
            for c in r["cells"]:
                cols |= column_name(c.get("h", ""))
        b = {"doc": doc["id"], "tables": [t], "title": title, "words": words, "cols": cols,
             "rows": {k for k in map(row_key, rs) if k}, "all": rs}
        last = out[-1] if out else None
        if last and t - last["tables"][-1] <= 2 and len(b["rows"] & last["rows"]) < 0.5 * max(1, len(b["rows"])):
            same_head = title and title == last["title"]
            if (same_head and jaccard(cols, last["cols"]) >= 0.5) or \
                    (not title and len(cols) >= 2 and jaccard(cols, last["cols"]) >= 0.6):
                last["tables"].append(t)
                last["rows"] |= b["rows"]
                last["all"] += rs
                continue
        out.append(b)
    return [b for b in out if b["rows"]]


def fit(b, s):
    """How well a block fits a schedule; 0 = another schedule. Row names alone are not enough: the revenue
    and the assets by segment have the same rows, so a title or the columns must not contradict them."""
    rows = contained(b["rows"], s["rows"])
    shared = len(b["rows"] & s["rows"])
    title = max((jaccard(b["words"], w) for w in s["titles"]), default=None) if b["words"] and s["titles"] else None
    cols = jaccard(b["cols"], s["cols"]) if len(b["cols"]) >= 2 and len(s["cols"]) >= 2 else None
    if title is not None and title >= 0.6 and rows >= 0.2:
        return 1 + rows + title
    if rows < 0.5 or (shared < 2 and not (title and title >= 0.34)):
        return 0
    if title is not None and title < 0.3 and not (rows >= 0.8 and shared >= 6):
        return 0
    if cols is not None and cols < 0.3:
        return 0
    return rows + (title or 0) + (cols or 0)


def build(root, inside):
    """Every schedule of the planned documents, newest document first. inside: is a printed period in the model's window?"""
    root = Path(root)
    docs = [(d, rows) for d, rows in table_store.all_rows(root, None) if rows and d.get("status") != "inaccessible"]
    from row_fill import when_of
    docs.sort(key=lambda x: when_of(x[0], x[1]), reverse=True)
    found = []
    for doc, rows in docs:
        primary = [p for p in table_store.doc_periods(doc) if p]
        for b in blocks_of(doc, rows):
            ps = {c["p"] for r in b["all"] for c in r["cells"] if c["p"]}
            undated = not ps
            ps = {p for p in (ps or set(primary[:1])) if inside(p)}
            if not ps:
                continue
            best = max(found, key=lambda s: fit(b, s), default=None)
            if best is None or fit(b, best) <= 0:
                best = {"rows": set(), "titles": [], "cols": set(), "names": [], "periods": set(), "docs": [], "tables": [],
                        "labels": collections.OrderedDict(), "undated": True, "numbers": collections.defaultdict(set), "whole": set()}
                found.append(best)
            best["rows"] |= b["rows"]
            best["cols"] |= b["cols"]
            best["periods"] |= ps
            best["undated"] &= undated
            if b["words"] and b["words"] not in best["titles"]:
                best["titles"].append(b["words"])
                best["names"].append(b["title"])
            best["docs"].append(doc["id"])
            best["tables"] += [[doc["id"], t] for t in b["tables"]]
            for r in b["all"]:
                best["labels"].setdefault(row_key(r), (r["ctx"] + " > " if r["ctx"] else "") + r["label"])
                for c in r["cells"]:
                    p = c["p"] or (primary[0] if primary else None)
                    if c["v"] and p in ps:
                        best["numbers"][row_key(r)].add((p, c["v"]))
                        if table_check.digits(c["s"]) >= 3:
                            best["whole"].add((p, whole(c["v"], r["scale"])))
    out, used = [], set()
    for s in found:
        labels = [v for k, v in s["labels"].items() if k]
        name = s["names"][0] if s["names"] else "Rows: " + "; ".join(x[:40] for x in labels[:4])
        ident = text_key(set(name.lower().split())) if s["names"] else text_key(set(list(s["labels"])[:12]))
        key = "S" + hashlib.sha1(ident.encode()).hexdigest()[:9]
        while key in used:
            key = "S" + hashlib.sha1((key + "+").encode()).hexdigest()[:9]
        used.add(key)
        real = {table_period(p) for p in s["periods"]}
        text = " ".join(s["names"][:3]) + " " + " ".join(labels[:3])
        auto = next(((code, why) for rx, code, why in table_check.AUTO_SCOPE if rx.search(text)), None)
        if auto is None and re.search(r"index of exhibits|into which incorporated", " ".join(s["names"]), re.I):
            auto = ("no_data", "list of exhibits, items or pages")
        if auto is None and sum(bool(NO_DATA.search(x)) for x in labels) >= 0.6 * len(labels):
            auto = ("no_data", "list of exhibits, items or pages")
        moving = sum(1 for v in s["numbers"].values() if len({p for p, _ in v}) >= 3 and len({x for _, x in v}) >= 3)
        out.append({"key": key, "name": name[:200], "rows": len(labels), "row_names": labels, "periods": sorted(s["periods"], key=order),
                    "documents": list(dict.fromkeys(s["docs"])), "tables": s["tables"], "columns": sorted(s["cols"])[:20],
                    "undated_columns": s["undated"], "recurring": len(real) >= 2 or len(set(s["docs"])) >= 2, "moving_rows": moving,
                    "statement": bool(STATEMENT.search(" ".join(s["names"][:2]))) and len(labels) >= 6,
                    "auto_out": {"reason_code": auto[0], "note": auto[1]} if auto else None, "same_as": None, "_whole": s["whole"]})
    out.sort(key=lambda s: (-s["rows"] * len(s["periods"]), s["name"]))
    lead = []                                      # a release repeats the filing's statement: one decision covers both
    for s in out:
        mine = s.pop("_whole")
        if len(mine) >= 6 and not s["auto_out"]:
            twin = max(lead, key=lambda x: len(mine & x[1]), default=None)
            if twin and len(mine & twin[1]) >= 0.8 * len(mine):
                s["same_as"] = twin[0]
                continue
        if not s["auto_out"]:
            lead.append((s["key"], mine))
    return out


def table_period(p):
    """A quarter and its own year-to-date or trailing column are one period."""
    m = re.match(r"^(6|9)M(\d\d)$", p)
    return "%dQ%s" % (int(m.group(1)) // 3, m.group(2)) if m else p[3:] if p.startswith("TTM") else p


def order(p):
    q = table_period(p)
    m = re.match(r"^FY(\d{4})$", q)
    if m:
        return int(m.group(1)) + 0.99, p
    m = re.match(r"^([1-4])Q(\d\d)$", q)
    return (2000 + int(m.group(2)) + int(m.group(1)) / 5.0, p) if m else (0, p)


# ---------------------------------------------------------------- decisions
def of(decided, s):
    """The decision that covers a schedule: its own, or the one of the schedule whose numbers it repeats."""
    return decided.get(s["key"]) or (decided.get(s["same_as"]) if s.get("same_as") else None)


def read_json(path, default):
    return json.loads(Path(path).read_text(encoding="utf-8")) if Path(path).is_file() else default


def analyst_said(root, answer):
    """The analyst's words must stand in raw/decisions.md; an agent cannot write them for him."""
    p = Path(root) / "raw" / "decisions.md"
    a = re.sub(r"\s+", " ", str(answer or "")).strip()
    return len(a) >= 2 and p.is_file() and a in re.sub(r"\s+", " ", p.read_text(encoding="utf-8"))


def read_decisions(root, found, rows=None):
    """({key: decision}, [not allowed], [no longer found]). rows: model row references, when a workbook exists."""
    by, bad, stale = {s["key"]: s for s in found}, [], []
    decided = {}
    for i, d in enumerate(read_json(Path(root) / "raw" / "schedule_decisions.json", {}).get("decisions", [])):
        keys = d.get("schedules") or ([d["schedule"]] if d.get("schedule") else [])
        where = "decision %d (%s)" % (i + 1, ", ".join(map(str, keys[:3])))
        who, kind, code = str(d.get("by") or "").strip(), d.get("decision"), d.get("reason_code")
        if not keys or not who:
            bad.append(where + ": needs `schedules` and `by`")
            continue
        if kind == "in":
            if not str(d.get("sheet") or "").strip():
                bad.append(where + ": name the `sheet` that will hold it")
                continue
            if d.get("tier") not in ("main", "supplement"):
                bad.append(where + ": tier must be main or supplement")
                continue
        elif kind == "out":
            analyst = who.lower().startswith(("analyst", "chenyu", "user"))
            if analyst and not analyst_said(root, d.get("answer")):
                bad.append(where + ": the analyst's `answer` is not in raw/decisions.md (model_pipeline.py decide)")
                continue
            if code not in (ANALYST_CODES if analyst else OUT_CODES):
                bad.append(where + ": %r is not a reason an agent may use (%s). Put it in, tier supplement, with close_call"
                           % (code, ", ".join(OUT_CODES)))
                continue
            if len(str(d.get("note") or d.get("answer") or "").strip()) < 10:
                bad.append(where + ": say why in `note`, with the evidence")
                continue
            moving = [k for k in keys if k in by and code in ("one_off", "no_data") and by[k]["moving_rows"] >= 1 and not analyst]
            if code == "one_off" and moving:
                bad.append(where + ": not a single event: the company prints new numbers for it in three or more periods (%s)" % ", ".join(moving[:4]))
                continue
            if code == "held":
                home = [d["home"]] if isinstance(d.get("home"), str) else list(d.get("home") or [])
                gone = [h for h in home if rows is not None and h not in rows]
                if not home or gone:
                    bad.append(where + (": name the rows in `home`" if not home else ": home rows not in the workbook: " + ", ".join(gone[:4])))
                    continue
        else:
            bad.append(where + ": decision must be in or out")
            continue
        for k in keys:
            if k not in by:
                stale.append("%s: %s is no longer found" % (where, k))
            elif k in decided:
                bad.append("%s: %s already has a decision" % (where, k))
            else:
                decided[k] = d
    return decided, bad, stale


def decision_of_tables(root):
    """{(document id, table number): (schedule key, decision)} for disclosure_inventory.py."""
    data = read_json(Path(root) / "raw" / "schedules.json", None)
    if not data:
        return {}
    decided, _, _ = read_decisions(root, data["schedules"])
    out = {}
    for s in data["schedules"]:
        d = of(decided, s)
        for doc, t in s["tables"]:
            out[(doc, t)] = (s["key"], d)
    return out


# ---------------------------------------------------------------- the model against the list
def coverage(root, found, values):
    """{key: (rows held by value, rows decided one by one, rows that print a number in the window)}."""
    index = table_check.ModelIndex(values, label_set)
    where = {(doc, t): s["key"] for s in found for doc, t in s["tables"]}
    done = decided_rows(root)
    seen, held = collections.defaultdict(set), collections.defaultdict(collections.Counter)
    for doc, rows in table_store.all_rows(root, None):
        info = table_store.doc_periods(doc)
        primary = next((p for p in info if p in index.window), None)
        for r in rows:
            key = where.get((doc["id"], r["t"]))
            if key is None:
                continue
            words = label_set(r["label"]) or frozenset(norm_words(r["ctx"]))
            nonzero = [c for c in r["cells"] if c["v"]]
            cells = [(c["p"], c) for c in nonzero if index.on_grid(c["p"])]
            guessed = not cells and not any(c["p"] for c in nonzero)
            if guessed and primary:
                cells = [(primary, c) for c in nonzero]
            if not words or not cells or table_check.noise(r["label"], cells, guessed):
                continue
            by_period = collections.Counter(p for p, _ in cells)
            several = guessed and len(cells) > 1 or max(by_period.values()) > 1
            row, _, _ = (table_check.cover_each(index, words | frozenset(norm_words(r["ctx"])), cells, r["scale"]) if several
                         else table_check.cover(index, words, cells, r["scale"]))
            k = row_key(r)
            seen[key].add(k)
            held[(key, k)]["yes" if row is not None else "no"] += 1
    out = {}
    for s in found:
        ks = seen.get(s["key"], set())
        ok = {k for k in ks if held[(s["key"], k)]["yes"] * 2 >= sum(held[(s["key"], k)].values())}
        by_hand = {k for k in ks - ok if k.split("|")[0] in done}
        out[s["key"]] = (len(ok), len(by_hand), len(ks))
    return out


def decided_rows(root):
    """Row names decided one by one in raw/candidate_decisions.json (through the last inventory)."""
    inv = read_json(Path(root) / "raw" / "disclosure_inventory.json", {})
    return {text_key(label_set(c["phrase"])) for c in inv.get("candidates", [])
            if c.get("kind") == "table_row" and c.get("decision") and not (c["decision"] or {}).get("schedule")}


def check(root, stage=None, values_path=None):
    root = Path(root)
    values, rows, sha = None, None, None
    if not values_path:
        data = read_json(root / "raw" / "schedules.json", None)
        if data is None:
            return {"status": "blocked", "reason": "raw/schedules.json is missing: run schedules.py list"}, 3
        found = data["schedules"]
    else:                                          # documents may have come since: list them again, on the model's own columns
        values = json.loads(Path(values_path).read_text(encoding="utf-8"))
        index = table_check.ModelIndex(values, label_set)
        table_store.build(root)
        found = build(root, lambda p: index.on_grid(p) is not None)
        book = Path(values_path).parent / "model.xlsx"
        if book.is_file():
            labels, sha = model_labels(book, None)
            rows = set(labels)
    decided, bad, stale = read_decisions(root, found, rows)
    if values:
        save(root, found, decided)
    need = [s for s in found if s["recurring"] and not s["auto_out"]]
    open_ = [s for s in need if not of(decided, s)]
    report, counts = [], collections.Counter()
    cov = coverage(root, found, values) if values else {}
    for s in need:
        d = of(decided, s)
        held, by_hand, total = cov.get(s["key"], (0, 0, 0))
        share = (held + by_hand) / total if total else None
        if d and d["decision"] == "out":
            state = "out"
            if values and d["reason_code"] == "held" and total and held * 2 < total:
                bad.append("%s %s: said to be held, but the model holds %d of its %d rows" % (s["key"], s["name"][:60], held, total))
        elif not values:
            state = "in" if d else "undecided"
        else:
            state = "complete" if share is None or share >= COMPLETE else "partly" if share > 0.1 else "missing"
            if not d and state == "complete":      # the model holds it: nothing left to decide
                open_ = [x for x in open_ if x["key"] != s["key"]]
        counts[state] += 1
        report.append({"key": s["key"], "name": s["name"], "state": state, "rows": s["rows"], "rows_compared": total, "rows_held": held,
                       "rows_decided": by_hand, "periods": [s["periods"][0], s["periods"][-1], len(s["periods"])],
                       "sheet": (d or {}).get("sheet"), "tier": (d or {}).get("tier"), "close_call": bool((d or {}).get("close_call")),
                       "reason_code": (d or {}).get("reason_code"), "note": (d or {}).get("note") or (d or {}).get("answer"),
                       "by": (d or {}).get("by")})
    missing = [r for r in report if r["state"] == "missing"]
    blocked = open_ or (values and missing)
    result = {"status": "fail" if bad else "blocked" if blocked else "pass", "workbook_sha256": sha,
              "schedules_printed": len(need), "states": dict(counts), "undecided": len(open_),
              "in_model": counts["complete"], "partly": counts["partly"], "missing": counts["missing"], "left_out": counts["out"],
              "close_calls": sum(r["close_call"] for r in report), "one_period_only": sum(not s["recurring"] and not s["auto_out"] for s in found),
              "left_out_by_script": sum(bool(s["auto_out"]) for s in found),
              "not_allowed": bad, "no_longer_found": stale, "schedules": report}
    return result, 1 if bad else 3 if blocked else 0


def headline(result):
    """The one sentence about completeness: what the documents print against what the model holds."""
    if not result or "schedules_printed" not in result:
        return "Schedules: not listed (schedules.py list)"
    n = result["schedules_printed"]
    if not result.get("in_model") and not result.get("partly") and not result.get("missing"):
        return "Schedules the company prints in two or more periods: %d. Not compared with a model yet." % n
    return ("Schedules the company prints in two or more periods: %d. In the model: %d complete, %d partly, %d missing. "
            "Left out with a reason: %d." % (n, result["in_model"], result["partly"], result["missing"], result["left_out"]))


# ---------------------------------------------------------------- pages
def line(s, d=None):
    span = "%s to %s, %d" % (s["periods"][0], s["periods"][-1], len(s["periods"]))
    said = "" if not d else " **%s**%s%s" % (d["decision"], " → " + d["sheet"] if d.get("sheet") else "", " (" + d["reason_code"] + ")" if d.get("reason_code") else "")
    return "- `%s`%s %s | %d rows | periods %s | %d documents, newest %s t%s | rows: %s%s" % (
        s["key"], said, s["name"][:110], s["rows"], span, len(s["documents"]), s["tables"][0][0], s["tables"][0][1],
        "; ".join(x[:34] for x in s["row_names"][:4]), " | columns: " + ", ".join(s["columns"][:8]) if len(s["columns"]) >= 2 else "")


def save(root, found, decided):
    text = json.dumps({"schedules": found}, indent=1, ensure_ascii=False) + "\n"
    p = Path(root) / "raw" / "schedules.json"
    if not p.is_file() or p.read_text(encoding="utf-8") != text:
        p.write_text(text, encoding="utf-8")
    return write_list(root, found, decided)


def write_list(root, found, decided):
    need = [s for s in found if s["recurring"] and not s["auto_out"]]
    todo = [s for s in need if not of(decided, s) and not s["same_as"]]
    out = ["# Schedules the company prints", "",
           "%d schedules in two or more periods; %d still need a decision. IN is the default (schedules.py explains the reasons "
           "for OUT). See one in full: `schedules.py show WORKSPACE KEY`." % (len(need), len(todo)), ""]
    for head, group in (("Statements", [s for s in todo if s["statement"]]), ("Decide", [s for s in todo if not s["statement"]]),
                        ("Decided", [s for s in need if s["key"] in decided]),
                        ("Same numbers as another schedule: that decision covers it", [s for s in need if s["same_as"] and s["key"] not in decided])):
        out += ["## %s (%d)" % (head, len(group)), ""] + [line(s, of(decided, s)) + (" | same numbers as `%s`" % s["same_as"] if s["same_as"] else "")
                                                          for s in group] + [""]
    once = [s for s in found if not s["recurring"] and not s["auto_out"]]
    out += ["## Printed for one period only (%d): no decision needed; put one in when it starts a new series" % len(once), ""]
    out += [line(s) for s in once] + ["", "## Left out by the script", ""]
    out += ["- %s | %s: %s" % (s["name"][:100], s["auto_out"]["reason_code"], s["auto_out"]["note"]) for s in found if s["auto_out"]]
    (Path(root) / "raw" / "schedule_list.md").write_text("\n".join(out) + "\n", encoding="utf-8")
    return len(need), len(todo)


def analyst_lines(root):
    """For raw/exclusions_for_analyst.md: schedules left out, and close calls that are in the workbook."""
    data = read_json(Path(root) / "raw" / "schedules.json", None)
    if not data:
        return []
    decided, _, _ = read_decisions(root, data["schedules"])
    by = {s["key"]: s for s in data["schedules"]}
    cell = lambda x, n: re.sub(r"[|\n]", " ", str(x or ""))[:n]
    row = lambda s, d, last: "| %s | %d | %s to %s (%d) | %s |" % (cell(s["name"], 90), s["rows"], s["periods"][0], s["periods"][-1],
                                                                 len(s["periods"]), last)
    gone = [(by[k], d) for k, d in decided.items() if d["decision"] == "out"]
    calls = [(by[k], d) for k, d in decided.items() if d["decision"] == "in" and d.get("close_call")]
    out = ["## Schedules left out", "", "| Schedule | Rows | Periods | Why |", "|---|---|---|---|"]
    out += [row(s, d, "%s: %s" % (d["reason_code"], cell(d.get("note") or d.get("answer"), 140))) for s, d in
            sorted(gone, key=lambda x: -x[0]["rows"] * len(x[0]["periods"]))] or ["| none | | | |"]
    out += ["", "## Close calls that are IN the workbook (say which ones to remove)", "", "| Schedule | Rows | Periods | Sheet |", "|---|---|---|---|"]
    out += [row(s, d, cell(d["sheet"], 40)) for s, d in sorted(calls, key=lambda x: -x[0]["rows"])] or ["| none | | | |"]
    return out + [""]


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    li = sub.add_parser("list"); li.add_argument("workspace"); li.add_argument("--annual-from", type=int); li.add_argument("--quarters-from", type=int)
    s = sub.add_parser("show"); s.add_argument("workspace"); s.add_argument("key")
    c = sub.add_parser("check"); c.add_argument("workspace"); c.add_argument("--stage", choices=("plan",)); c.add_argument("--values"); c.add_argument("--out")
    a = ap.parse_args(argv)
    root = Path(a.workspace)
    try:
        if a.cmd == "list":
            table_store.build(root)
            found = build(root, window_of(root, a.annual_from, a.quarters_from))
            decided, bad, stale = read_decisions(root, found)
            need, todo = save(root, found, decided)
            print("%d schedules in two or more periods, %d without a decision -> raw/schedule_list.md%s%s" % (
                need, todo, "; %d decisions are not allowed" % len(bad) if bad else "", "; %d decisions name schedules no longer found" % len(stale) if stale else ""))
            return 0 if need else 3
        if a.cmd == "show":
            hit = [s for s in read_json(root / "raw" / "schedules.json", {"schedules": []})["schedules"] if s["key"] == a.key]
            if not hit:
                print("no schedule %s" % a.key)
                return 3
            print(line(hit[0]) + "\nAll rows: " + "; ".join(x[:60] for x in hit[0]["row_names"]) +
                  "\nTables: " + "; ".join("%s t%d" % (d, t) for d, t in hit[0]["tables"][:40]))
            return 0
        result, code = check(root, a.stage, None if a.stage == "plan" else a.values)
    except (OSError, ValueError, KeyError) as exc:
        print(json.dumps({"status": "error", "error": "%s: %s" % (type(exc).__name__, exc)}))
        return 2
    if a.out:
        Path(a.out).write_text(json.dumps(result, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print(headline(result))
    for x in result.get("not_allowed", [])[:20]:
        print("NOT ALLOWED: " + x)
    for r in [r for r in result.get("schedules", []) if r["state"] in ("missing", "undecided")][:20]:
        print("%s: %s %s (%d rows, %s to %s)" % (r["state"].upper(), r["key"], r["name"][:80], r["rows"], *r["periods"][:2]))
    print(json.dumps({k: v for k, v in result.items() if k not in ("schedules", "not_allowed", "no_longer_found")}, ensure_ascii=False))
    return code


if __name__ == "__main__":
    sys.exit(main())
