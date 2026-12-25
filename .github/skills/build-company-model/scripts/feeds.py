#!/usr/bin/env python3
"""Save the data feeds in one layout, so scripts can check the model's numbers against them.

A feed is a CHECK, never the cited source: every number in the model comes from a company document.
Feed results never go through the conversation: the tool result is saved to a file, and this script reads
the file.

  feeds.py sec WORKSPACE (--cik N | --file companyfacts.json) [--fye MONTH]
      The SEC's tagged filing numbers (company facts). Downloads one file from the shell; with --file it
      reads a copy saved through the browser.
  feeds.py focusalpha WORKSPACE SAVED_RESULT [SAVED_RESULT ...] [--fye MONTH]
      FocusAlpha get_8k_operating_metrics results (figures printed in earnings releases).
  feeds.py calls WORKSPACE SAVED_LIST [--since YEAR]
      FocusAlpha list_documents result: writes raw/feeds/calls.json and prints one line per call or
      conference with the document id to fetch.
  feeds.py transcript WORKSPACE SAVED_SEGMENTS --id DOC_ID [--title T] [--date YYYY-MM-DD]
      FocusAlpha get_document_segments result -> docs/<DOC_ID>.txt, ready for `model_pipeline.py cache`.
      Exit 3 when the text is cut (fewer segments than the document has).
  feeds.py missing WORKSPACE FEED --why TEXT
      Record that a feed could not be used (no tools, company not on the plan, no filer).
  feeds.py status WORKSPACE
      One line per feed. Read this instead of the files.

A refusal ("credits used up", "limit reached", "invalid api key") exits 4 and is recorded: tell the
analyst at once, because calls and releases may then be missing from the model.

Layout of raw/feeds/<feed>.json: {"feed", "saved_at", "lines": [{"id", "label", "group",
"values": {period: [[value, filed-date or ""], ...]}}]}; values are in whole units (dollars, tons), as the
feed gives them. Periods use the model's labels: FY2025, 3Q26, 6M26, 9M26, TTM3Q26. A year-end balance is FY.
"""
import argparse
import datetime as dt
import hashlib
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from table_store import label_period  # noqa: E402

FEEDS = ("sec_xbrl", "focusalpha")
# Fiscal.ai is disabled in this install. The former feed name and parser are retained only in comments.
REFUSED = re.compile(r"credits?\s+(?:are\s+)?(?:used up|exhausted|exceeded)|out of credits|insufficient credits|quota (?:exceeded|reached)|"
                     r"(?:rate|request|daily|weekly) limit|limit reached|too many requests|invalid api key|not on (?:the|your) plan|"
                     r"upgrade (?:your|to)|payment required|unauthori[sz]ed", re.I)


class Refused(Exception):
    pass


def read_saved(path):
    """The JSON of a saved tool result: the file itself, a {"text"/"content"} wrapper or a list of blocks."""
    raw = Path(path).read_text(encoding="utf-8", errors="replace").strip()

    def unwrap(x, depth=0):
        if isinstance(x, str) and depth < 4:
            s = x.strip()
            i = min((k for k in (s.find("{"), s.find("[")) if k >= 0), default=-1)
            if i < 0:
                return x
            try:
                return unwrap(json.JSONDecoder().raw_decode(s[i:])[0], depth + 1)
            except ValueError:
                return x
        if isinstance(x, list) and x and all(isinstance(b, dict) and b.get("type") == "text" for b in x):
            return unwrap(x[0].get("text", ""), depth + 1)
        if isinstance(x, dict) and depth < 4 and set(x) <= {"content", "result", "text", "type", "isError"}:
            for k in ("text", "result", "content"):
                if x.get(k):
                    return unwrap(x[k], depth + 1)
        return x
    return unwrap(raw), raw


def need(data, raw, key):
    """The saved result must hold `key`; a refusal text is reported as one."""
    if isinstance(data, dict) and key in data:
        return data
    m = REFUSED.search(raw[:20000])
    if m:
        a = max(0, m.start() - 60)
        raise Refused(re.sub(r"\s+", " ", raw[a:m.end() + 80]).strip())
    raise ValueError("the file holds no '%s'; first characters: %s" % (key, re.sub(r"\s+", " ", raw[:160])))


def feed_dir(root):
    d = Path(root) / "raw" / "feeds"
    d.mkdir(parents=True, exist_ok=True)
    return d


def note_status(root, feed, status, **more):
    p = feed_dir(root) / "status.json"
    s = json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}
    s[feed] = {"status": status, "at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"), **more}
    p.write_text(json.dumps(s, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")


def fye_of(root, given):
    if given:
        return int(given)
    p = Path(root) / "raw" / "document_plan.json"
    return int((json.loads(p.read_text(encoding="utf-8")).get("fye_month") if p.exists() else 0) or 12)


def save(root, feed, lines, **meta):
    lines = [x for x in lines if x["values"]]
    body = {"feed": feed, "saved_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"), **meta, "lines": lines}
    p = feed_dir(root) / (feed + ".json")
    p.write_text(json.dumps(body, ensure_ascii=False) + "\n", encoding="utf-8")
    n = sum(len(x["values"]) for x in lines)
    note_status(root, feed, "ok" if lines else "empty", lines=len(lines), values=n,
                sha256=hashlib.sha256(p.read_bytes()).hexdigest(), **{k: v for k, v in meta.items() if isinstance(v, (str, int))})
    print("%s: %d lines, %d line-periods -> %s" % (feed, len(lines), n, p.relative_to(Path(root))))
    return 0 if lines else 3


def end_month(day):
    """Month a period ends in; a 52/53-week year that closes in the first days of a month belongs to the one before."""
    d = dt.date.fromisoformat(day)
    if d.day <= 7:
        d = d.replace(day=1) - dt.timedelta(days=1)
    return d.year, d.month


def dated_period(end, fye, start=None):
    y, m = end_month(end)
    if start is None:
        return label_period(y, m, fye)
    n = (dt.date.fromisoformat(end) - dt.date.fromisoformat(start)).days
    months = 3 if 80 <= n <= 100 else 6 if 170 <= n <= 195 else 9 if 260 <= n <= 290 else 12 if 350 <= n <= 380 else 0
    return label_period(y, m, fye, months) if months else None


def put(values, period, value, filed=""):
    if period and isinstance(value, (int, float)) and not isinstance(value, bool):
        cell = values.setdefault(period, [])
        if [value, filed] not in cell:
            cell.append([value, filed])


# ---------------------------------------------------------------- SEC company facts
def sec_lines(facts, fye):
    for space, tags in facts.get("facts", {}).items():
        for tag, body in tags.items():
            for unit, rows in body.get("units", {}).items():
                values = {}
                for r in rows:
                    put(values, dated_period(r["end"], fye, r.get("start")), r.get("val"), r.get("filed") or "")
                yield {"id": "%s:%s:%s" % (space, tag, unit), "label": body.get("label") or tag, "group": tag, "values": values}


def cmd_sec(root, cik, file, fye):
    fye = fye_of(root, fye)
    if file:
        data, raw = read_saved(file)
    else:
        from fetch_free import get
        cik = str(cik).zfill(10)
        raw = get("https://data.sec.gov/api/xbrl/companyfacts/CIK%s.json" % cik).decode("utf-8")
        data = json.loads(raw)
    need(data, raw if isinstance(raw, str) else "", "facts")
    return save(root, "sec_xbrl", sec_lines(data, fye), entity=data.get("entityName") or "", cik=str(data.get("cik") or cik or ""),
                source="https://data.sec.gov/api/xbrl/companyfacts/CIK%s.json" % str(data.get("cik") or cik).zfill(10))


# # ---------------------------------------------------------------- Fiscal.ai
# def cmd_fiscal(root, files):
#     by, key, failed = {}, "", {}
#     for f in files:
#         data, raw = read_saved(f)
#         data = need(data, raw, "lines")
#         key = data.get("companyKey") or key
#         failed.update(data.get("failed") or {})
#         for x in data["lines"]:
#             line = by.setdefault(x["id"], {"id": x["id"], "label": x.get("label") or "", "group": x.get("group") or "", "values": {}})
#             for cell in x["values"]:
#                 p = re.sub(r"^3M(\d\d)$", r"1Q\1", re.sub(r"^12M(\d\d)$", r"FY20\1", str(cell[0])))
#                 put(line["values"], p, cell[1])
#     if failed:
#         print("not served: " + "; ".join("%s: %s" % (k, str(v)[:120]) for k, v in failed.items()))
#     return save(root, "fiscal_ai", list(by.values()), companyKey=key, not_served=", ".join(failed))
#

# ---------------------------------------------------------------- FocusAlpha release figures
def focus_period(x, fye):
    p, end = str(x.get("period") or ""), x.get("period_end")
    m = re.match(r"^Q([1-4])-FY(\d\d)$", p)
    if m:
        return "%sQ%s" % m.groups()
    m = re.match(r"^(H1|9M)-FY(\d\d)$", p)
    if m:
        return ("6M" if m.group(1) == "H1" else "9M") + m.group(2)
    if re.match(r"^FY\d\d$", p):
        return "FY20" + p[2:]
    if p.startswith("TTM") and end:
        y, mo = end_month(end)
        return label_period(y, mo, fye, 12)
    if p == "AS_OF" and end:
        return dated_period(end, fye)
    return None


def cmd_focusalpha(root, files, fye):
    fye, by, seen = fye_of(root, fye), {}, set()
    for f in files:
        data, raw = read_saved(f)
        data = need(data, raw, "data")
        for x in data["data"]:
            if x.get("is_change") or x.get("is_forward") or x.get("value") is None or x.get("fact_id") in seen:
                continue
            seen.add(x.get("fact_id"))
            seg = x.get("segment") or " ".join(x.get("row_path") or [])
            key = "|".join(str(k or "") for k in (seg, x.get("metric_key"), x.get("basis"), x.get("unit")))
            line = by.setdefault(key, {"id": key, "label": x.get("row_label") or x.get("metric") or "", "group": seg, "values": {}})
            put(line["values"], focus_period(x, fye), x["value"], (x.get("published_at") or "")[:10])
    return save(root, "focusalpha", list(by.values()))


# ---------------------------------------------------------------- calls and conferences
def cmd_calls(root, file, since):
    data, raw = read_saved(file)
    docs = need(data, raw, "documents")["documents"]
    keep = [d for d in docs if not since or int(d.get("year") or 0) >= since]
    out = [{"focusalpha_id": d["id"], "title": d.get("documentTitle"), "type": d.get("documentType"),
            "period": "%sQ%02d" % (str(d.get("quarter") or "")[-1:], int(d["year"]) % 100) if d.get("quarter") and d.get("year") else None,
            "date": d.get("eventDate")} for d in keep]
    (feed_dir(root) / "calls.json").write_text(json.dumps(out, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    note_status(root, "focusalpha_calls", "ok" if out else "empty", documents=len(out))
    for d in out:
        print("%s | %s | %s | %s" % (d["period"] or "-", d["date"] or "no date", d["title"], d["focusalpha_id"]))
    total = (data.get("meta") or {}).get("total")
    if total and total > len(docs):
        print("LIST CUT: %d of %d documents; fetch the next page (offset)" % (len(docs), total))
        return 3
    return 0 if out else 3


def cmd_transcript(root, file, doc_id, title, date):
    data, raw = read_saved(file)
    segs = sorted(need(data, raw, "segments")["segments"], key=lambda s: s.get("sequence") or 0)
    total = (data.get("meta") or {}).get("total") or len(segs)
    fid = segs[0].get("documentId") if segs else ""
    known = Path(root) / "raw" / "feeds" / "calls.json"
    if known.exists() and not (title and date):
        hit = next((d for d in json.loads(known.read_text(encoding="utf-8")) if d["focusalpha_id"] == fid), {})
        title, date = title or hit.get("title"), date or hit.get("date")
    text = ["TRANSCRIPT %s | %s | company call text obtained through FocusAlpha, document %s" % (title or doc_id, date or "date not given", fid)]
    who = None
    for s in segs:
        name = " ".join(filter(None, (s.get("speakerName"), "(%s)" % s["speakerTitle"] if s.get("speakerTitle") else "")))
        if name and name != who:
            text.append("\n" + name + ":")
            who = name
        text.append(s.get("content") or "")
    out = Path(root) / "docs" / (re.sub(r"[^A-Za-z0-9_.-]+", "_", doc_id) + ".txt")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(text) + "\n", encoding="utf-8")
    cut = total > len(segs) or not segs
    print("%s: %d of %d parts, %d characters -> %s%s" % (doc_id, len(segs), total, sum(len(t) for t in text), out.relative_to(Path(root)),
                                                        "  CUT: not the whole call; use another route for the rest" if cut else ""))
    return 3 if cut else 0


def load(root):
    """{feed: [line, ...]} of the feeds that were saved."""
    out = {}
    for f in FEEDS:
        p = Path(root) / "raw" / "feeds" / (f + ".json")
        if p.is_file():
            out[f] = json.loads(p.read_text(encoding="utf-8"))["lines"]
    return out


def cmd_status(root):
    p = Path(root) / "raw" / "feeds" / "status.json"
    s = json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}
    bad = 0
    for f in FEEDS + ("focusalpha_calls",):
        e = s.get(f)
        if not e:
            print("%-16s not pulled yet" % f)
            bad = 1
            continue
        more = "; ".join("%s %s" % (v, k) for k, v in e.items() if k in ("lines", "values", "documents"))
        print("%-16s %s  %s%s" % (f, e["status"], more, "  " + e["why"] if e.get("why") else ""))
        if e["status"] == "refused":
            print("                 -> TELL THE ANALYST NOW: %s refused the request. Calls or release figures may be missing." % f)
    return 3 if bad else 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("sec"); s.add_argument("workspace"); s.add_argument("--cik"); s.add_argument("--file"); s.add_argument("--fye", type=int)
    # Fiscal.ai CLI route disabled: do not register `fiscal`.
    s = sub.add_parser("focusalpha"); s.add_argument("workspace"); s.add_argument("files", nargs="+"); s.add_argument("--fye", type=int)
    s = sub.add_parser("calls"); s.add_argument("workspace"); s.add_argument("file"); s.add_argument("--since", type=int)
    s = sub.add_parser("transcript"); s.add_argument("workspace"); s.add_argument("file"); s.add_argument("--id", required=True)
    s.add_argument("--title"); s.add_argument("--date")
    s = sub.add_parser("missing"); s.add_argument("workspace"); s.add_argument("feed", choices=FEEDS + ("focusalpha_calls",)); s.add_argument("--why", required=True)
    s = sub.add_parser("status"); s.add_argument("workspace")
    a = ap.parse_args(argv)
    feed = {"sec": "sec_xbrl", "focusalpha": "focusalpha", "calls": "focusalpha_calls",
            "transcript": "focusalpha_calls"}.get(a.cmd)
    try:
        if a.cmd == "sec":
            if not (a.cik or a.file):
                ap.error("sec needs --cik or --file")
            return cmd_sec(a.workspace, a.cik, a.file, a.fye)
        # Fiscal.ai branch disabled in this FocusAlpha-only install.
        if a.cmd == "focusalpha":
            return cmd_focusalpha(a.workspace, a.files, a.fye)
        if a.cmd == "calls":
            return cmd_calls(a.workspace, a.file, a.since)
        if a.cmd == "transcript":
            return cmd_transcript(a.workspace, a.file, a.id, a.title, a.date)
        if a.cmd == "missing":
            note_status(a.workspace, a.feed, "not used", why=a.why)
            print("%s: recorded as not used (%s)" % (a.feed, a.why))
            return 0
        return cmd_status(a.workspace)
    except Refused as exc:
        note_status(a.workspace, feed, "refused", why=str(exc)[:200])
        print("%s REFUSED THE REQUEST: %s\nTell the analyst now; it is recorded in raw/feeds/status.json." % (feed, exc))
        return 4
    except Exception as exc:  # noqa: BLE001 - network and file problems are reported in one line
        print("%s: %s: %s" % (feed, type(exc).__name__, str(exc)[:300]))
        return 2


if __name__ == "__main__":
    sys.exit(main())
