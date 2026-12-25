#!/usr/bin/env python3
"""Does the document plan hold every kind of document for every period of the model?

  document_types.py WORKSPACE [--annual-from 2015 --quarters-from 2024 --latest 3Q26] [--out FILE]

A figure that stands only in a document nobody collected cannot be found later. (Martin Marietta: 36 of the
857 rows its first model missed stood only in investor decks that were not in the plan.) Wanted:
  every fiscal year     annual report; results release and results deck of the fourth quarter
  every quarter         results release, results deck, call (transcript or prepared remarks); quarterly report for 1Q-3Q
  once                  an investor day or capital markets day, a presentation at a broker or industry conference, and
                        the standing investor presentation
  every SEC filing      Form 8-K with item 7.01 (Regulation FD: conference slides, investor days, recasts) in
                        raw/filings.json, filed in the model's years. (Cencora: seven conference presentations of
                        2016-2023 were not in the plan.) In the plan = the same accession, or a document of the same day
A document counts when its plan status is not `inaccessible`. Settle what cannot be had in raw/document_plan.json:
  "not_available": [{"type": "deck", "periods": ["FY2015", "FY2016"], "reason": "none_published",
                     "evidence": "IR page lists no deck before 2017 (URL, date looked)"}]
  periods may be "all"; reason: none_published, site_refused or not_found; evidence: 15 characters or more, with
  the places looked (company site, SEC exhibits, FocusAlpha's kept copies).
Settle an 8-K that holds no figures for the model after opening it:
  "filings_read": [{"accession": "0001140361-26-001234", "holds": "press release on a new director; no figures"}]
Exit 0 pass; 3 a document is missing and not settled; 2 unreadable input. site_refused and not_found pass, and
RESULT.md and the delivery name them.
"""
import argparse
import collections
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import table_store  # noqa: E402

KINDS = collections.OrderedDict((
    ("investor day", r"investor[ _-]?day|capital markets day|analyst[ _-]?day|aggregates day|\binvday|\biday|\bcmd[-_]"),
    ("conference presentation", r"\bconference\b(?! call)|\bfireside|\bjpm[-_]|healthcare symposium"),
    ("call", r"\bcall\b|transcript|prepared remarks|\bcall[-_]"),
    ("release", r"release|exhibit 99\.?1|ex-?99\.?1|\brel[-_]|results package"),
    ("standing presentation", r"standing|investor presentation|deck-extra"),
    ("deck", r"\bdecks?\b|slides|presentation|supplemental information|earnings supplement|-deck\b"),
    ("annual report", r"\b10-?k|\b20-?f|\b40-?f|annual report|\bar-fy"),
    ("quarterly report", r"\b10-?q|half-?year report|interim report|quarterly report|quarterly (?:consolidated )?financial statements|summary .*financial statements"),
))
RX = {k: re.compile(v, re.I) for k, v in KINDS.items()}
REASONS = ("none_published", "site_refused", "not_found")


def kinds_of(doc):
    """Every kind a plan entry can stand for; its category decides, its id helps."""
    text = "%s | %s" % (doc.get("category") or "", doc.get("id"))
    hit = {k for k, rx in RX.items() if rx.search(text)}
    if "investor day" in hit or "standing presentation" in hit:
        hit.discard("deck")
    if "conference presentation" in hit:           # its slides or transcript are not a results deck, call or release
        hit -= {"deck", "call", "release", "standing presentation"}
    if "call" in hit and len(hit) > 1:             # "investor day transcript" is the day, not a results call
        hit = {"investor day"} if "investor day" in hit else {"call"}
    return hit


def own_periods(doc):
    """The periods a document reports first: the latest ones in its list (FY2025 and 4Q25 are one end)."""
    from disclosure_inventory import period_end
    ps = [(period_end(p), p) for p in table_store.doc_periods(doc)]
    ends = [e for e, _ in ps if e is not None]
    return {p for e, p in ps if e is not None and e == max(ends)} if ends else set()


def fourth(p):
    """FY2025 and 4Q25 are the same period end."""
    m = re.match(r"^FY20(\d\d)$", p)
    return "4Q" + m.group(1) if m else p


def wanted(annual, quarterly):
    for y in annual:
        yield "annual report", y
    for q in sorted({fourth(y) for y in annual} | set(quarterly), key=lambda p: (p[-2:], p)):
        for kind in ("release", "deck") + (("call",) if q in quarterly else ()) + (("quarterly report",) if q in quarterly and q[0] != "4" else ()):
            yield kind, q
    yield "investor day", None
    yield "conference presentation", None
    yield "standing presentation", None


def fd_filings(root, plan, docs, annual):
    """(8-Ks with item 7.01 that are neither in the plan nor read, problems). [] when there is no filing list to read."""
    digits = lambda t: re.sub(r"\D", "", str(t or ""))  # noqa: E731
    path = Path(root) / "raw" / "filings.json"
    sec = any(re.search(r"\b10-?[kq]", "%s | %s" % (d.get("category") or "", d.get("id")), re.I) for d in docs)
    if not path.is_file():
        return (["raw/filings.json is missing: fetch_free.py filings CIK --since YYYY-01-01 --out raw/filings.json"] if sec else []), []
    have = {digits(d.get("accession")) for d in docs} | {m for d in docs for m in re.findall(r"/(\d{18})/", str(d.get("url") or ""))}
    days = {str(d.get(k))[:10] for d in docs for k in ("filed", "date") if d.get(k) and "investor day" in kinds_of(d) | kinds_of({"id": d.get("title")})
            or d.get(k) and "conference presentation" in kinds_of(d)}
    read, bad = set(), []
    for i, x in enumerate(plan.get("filings_read") or []):
        if len(digits(x.get("accession"))) != 18 or len(str(x.get("holds") or "").strip()) < 15:
            bad.append("filings_read entry %d: needs accession and holds (what the filing is, 15 characters or more)" % (i + 1))
        else:
            read.add(digits(x["accession"]))
    since = "%s-01-01" % min((y[-4:] for y in annual), default="0000")
    return ["%s %s" % (f["filed"], f["acc"]) for f in json.loads(path.read_text(encoding="utf-8")).get("filings", [])
            if str(f.get("form", "")).startswith("8-K") and "7.01" in str(f.get("items") or "") and f["filed"] >= since
            and digits(f["acc"]) not in have | read and f["filed"] not in days], bad


def check(root, annual, quarterly):
    plan, docs = table_store.plan_docs(Path(root))
    have, settled, bad = collections.defaultdict(set), {}, []
    for d in docs:
        if d.get("status") == "inaccessible":      # tried and recorded in the plan: told, not missing
            if len(str(d.get("reason") or "").strip()) >= 15:
                for k in kinds_of(d):
                    for p in own_periods(d):
                        settled[(k, fourth(p))] = {"reason": "not_found"}
            continue
        for k in kinds_of(d):
            have[k] |= {fourth(p) for p in own_periods(d)} or {None}
            have[k].add(None)
    for i, x in enumerate(plan.get("not_available") or []):
        if x.get("type") not in KINDS or x.get("reason") not in REASONS or len(str(x.get("evidence") or "").strip()) < 15:
            bad.append("not_available entry %d: needs type (%s), reason (%s) and evidence" % (i + 1, ", ".join(KINDS), ", ".join(REASONS)))
            continue
        ps = x.get("periods") or "all"
        for p in ["all"] if ps == "all" else [ps] if isinstance(ps, str) else ps:
            settled[(x["type"], p if p == "all" else fourth(p))] = x
    missing, told = collections.defaultdict(list), collections.defaultdict(list)
    unread, wrong = fd_filings(root, plan, docs, annual)
    bad += wrong
    if unread:
        missing["8-K with item 7.01"] = unread
    for kind, p in wanted(annual, quarterly):
        q = fourth(p) if p else None
        if q in have[kind]:
            continue
        x = settled.get((kind, q)) or settled.get((kind, "all"))
        if x is None:
            missing[kind].append(p or "none in the plan")
        elif x["reason"] != "none_published":
            told["%s, %s" % (kind, x["reason"])].append(p or "any")
    return {"status": "fail" if bad else "blocked" if missing else "pass", "missing": dict(missing), "not_obtained": dict(told), "invalid": bad}


def spread(latest):
    n, yy = int(latest[0]), int(latest[-2:])
    return n, 2000 + yy


def window(root, annual_from=None, quarters_from=None, latest=None):
    """The model's columns: from the last build's values, else from the arguments."""
    runs = sorted((Path(root) / "outputs").glob("*/model_values.json"))
    if runs and not annual_from:
        p = json.loads(runs[-1].read_text(encoding="utf-8"))["periods"]
        return p["annual"], [q for q in p["quarterly"] if re.match(r"^[1-4]Q\d\d$", q)]
    w = Path(root) / "raw" / "row_fill" / "window.json"
    w = json.loads(w.read_text(encoding="utf-8")) if w.is_file() else {}
    a, q = annual_from or w.get("annual_from"), quarters_from or w.get("quarters_from")
    if not latest:
        _, docs = table_store.plan_docs(Path(root))
        ends = [p for d in docs for p in table_store.doc_periods(d) if re.match(r"^[1-4]Q\d\d$", p)]
        latest = max(ends, key=lambda p: (p[-2:], p[0]), default=None)
    if not (a and q and latest):
        raise ValueError("state the window: --annual-from 2015 --quarters-from 2024 --latest 3Q26")
    n, y = spread(latest)
    quarters = ["%dQ%02d" % (k, yr % 100) for yr in range(q, y + 1) for k in range(1, 5) if (yr, k) <= (y, n)]
    return ["FY%d" % yr for yr in range(a, y + (n == 4))], quarters


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("workspace"); ap.add_argument("--annual-from", type=int); ap.add_argument("--quarters-from", type=int)
    ap.add_argument("--latest"); ap.add_argument("--out")
    a = ap.parse_args(argv)
    try:
        result = check(a.workspace, *window(a.workspace, a.annual_from, a.quarters_from, a.latest))
    except (OSError, ValueError, KeyError) as exc:
        print(json.dumps({"status": "error", "error": "%s: %s" % (type(exc).__name__, exc)}))
        return 2
    if a.out:
        Path(a.out).write_text(json.dumps(result, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    for x in result["invalid"]:
        print("INVALID: " + x)
    for k, ps in result["missing"].items():
        print("MISSING %s: %s" % (k, ", ".join(ps)))
    print(json.dumps(result, ensure_ascii=False))
    return {"pass": 0, "blocked": 3, "fail": 1}[result["status"]]


if __name__ == "__main__":
    sys.exit(main())
