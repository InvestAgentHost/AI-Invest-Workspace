#!/usr/bin/env python3
"""The reader's words for a document and for a place in it. Used in row notes, Guide History and Blank Cell Audit.

  doc_names.py WORKSPACE      print id -> name for every document of raw/document_plan.json

A name comes from the plan: `reader_name` when the entry has one, else its kind (document_types.py), its latest
period or its date, and its title. Two different documents never share a name: the filing date, or the id in
brackets, tells them apart. Parts of one filing (the same accession, or `parent_doc_id`) share it on purpose.
The exact place, with row, column and text line, stays in raw/workbook_cell_map.json.
"""
import collections
import datetime as dt
import json
import re
import sys
from pathlib import Path

FORMS = ((r"\b20-?f", "Form 20-F"), (r"\b40-?f", "Form 40-F"), (r"\b10-?k", "Form 10-K"), (r"\b10-?q", "Form 10-Q"))
PERIOD = re.compile(r"(?<![a-z0-9])(?:fy[- ]?(20\d\d|\d\d)|([1-4])q[- ]?(?:20)?(\d\d)|q([1-4])[- ]?(?:20)?(\d\d))(?![a-z0-9])", re.I)
QUOTED = r"(?:'(?:[^']|'(?=\w))*'|\"[^\"]*\"|“[^”]*”)"
KEEP_UPPER = {"cmd": "Capital Markets Day", "invday": "Investor Day", "iday": "Investor Day", "jpm": "J.P. Morgan"}


def _day(text):
    m = re.search(r"(20\d\d)-(\d\d)-(\d\d)", str(text or ""))
    try:
        d = dt.date(*map(int, m.groups())) if m else None
    except ValueError:
        d = None
    return f"{d.day} {d:%b %Y}" if d else ""


def _period_in(text):
    m = PERIOD.search(str(text).replace("_", "-"))
    if not m:
        return ""
    if m[1]:
        return "FY" + (m[1] if len(m[1]) == 4 else "20" + m[1])
    return f"{m[2] or m[4]}Q{m[3] or m[5]}"


def _kinds(doc):
    from document_types import kinds_of
    return kinds_of(doc)


def _period(doc, annual):
    try:
        from document_types import own_periods
        own = own_periods(doc) if doc.get("periods") else set()
    except Exception:  # noqa: BLE001 - a name never stops a build
        own = set()
    fy = sorted(p for p in own if p.startswith("FY"))
    q = sorted(p for p in own if re.fullmatch(r"[1-4QHM0-9]*[QH]\d\d", p))
    pick = (fy or q) if annual else (q or fy)
    return pick[0] if pick else _period_in(doc.get("id"))


def _human(doc_id):
    """An id nobody described: raymond-james-2016 -> Raymond James 2016."""
    words = [w for w in re.split(r"[-_ ]+", str(doc_id)) if w]
    return " ".join(KEEP_UPPER.get(w.lower(), w if re.search(r"\d", w) or w.isupper() else w.capitalize()) for w in words)


def _title(doc, limit=90):
    t = re.sub(r"\s+", " ", str(doc.get("title") or "")).strip(" .")
    return t if 6 <= len(t) <= limit else ""


def _year(doc):
    m = re.search(r"(?<!\d)(20\d\d)(?!\d)", str(doc.get("id") or "")) or \
        re.search(r"(?<!\d)(20\d\d)(?!\d)", " ".join(str(doc.get(k) or "") for k in ("title", "date", "category", "filed")))
    return m[1] if m else ""


def describe(doc):
    """One document in words. `doc` is a plan entry, or only {"id": ...}."""
    if doc.get("reader_name"):
        return str(doc["reader_name"]).strip()
    i, cat = str(doc.get("id") or ""), str(doc.get("category") or "")
    text = f"{cat} | {i}"
    day = _day(doc.get("filed")) or _day(doc.get("date")) or _day(i)
    if re.match(r"^8-?k-20\d\d-\d\d-\d\d(?:-|$)", i, re.I):
        ex = re.search(r"ex[-_]?99[-_.]?(\d)", i, re.I)
        return "Form 8-K, " + _day(i) + (f", exhibit 99.{ex[1]}" if ex else "")
    if re.match(r"^(?:recast)[-_]", i, re.I):
        return "8-K recast (" + re.sub(r"\bfy", "FY", re.sub(r"10k fy", "Form 10-K FY", i[7:].replace("-", " "))) + ")"
    part = re.search(r"[-_](deck|fs|pr|call)$", i, re.I)      # q4Q21-deck: the id says which part of the package
    k = {{"deck": "deck", "fs": "quarterly report", "pr": "release", "call": "call"}[part[1].lower()]} \
        if part and re.match(r"^q?[1-4]q\d\d", i, re.I) else _kinds(doc)
    if "investor day" in k:
        name = "Capital Markets Day" if re.search(r"capital markets day|\bcmd[-_]", text, re.I) else "Investor Day"
        what = "transcript" if re.search(r"transcript", text, re.I) else "materials" if re.search(r"materials|exhibit", text, re.I) else "presentation"
        return _title(doc) or " ".join(x for x in (name, _year(doc), what) if x)
    if "conference presentation" in k:
        return _title(doc) or (_human(i) + ("" if re.search(r"conference", i, re.I) else " conference") + " presentation")
    if "call" in k:
        p = _period(doc, False)
        return f"{p} earnings call" if p else _title(doc) or _human(i)
    routine = bool(re.search(r"earnings|results|quarter|\brel[-_]|\brelease[-_]|\bdeck[-_]|-deck\b|-pr\b", text, re.I))
    if k & {"annual report", "quarterly report"} and not re.match(r"^(?:rel|release|deck)[-_]", i, re.I):
        annual = "annual report" in k
        p = _period(doc, annual)
        head = re.split(r"\s+[(—]", cat)[0] + " | " + i        # not a form that the category only mentions
        form = next((f for rx, f in FORMS if re.search(rx, head, re.I)), "")
        if form:
            return f"{p} {form}".strip()
        if annual:
            return f"{p} annual report".strip()
        return f"{p} " + ("half-year report" if re.search(r"half-?year", text, re.I) else "financial statements")
    if "release" in k:
        p = _period(doc, False)
        if p and routine and not re.search(r"\bsupplement(?:al)?\b|ex-?99-?2", text, re.I):
            return f"{p} earnings release"
        if p and routine:
            return f"{p} earnings release supplement"
        return _title(doc) or ("Press release" + (", " + day if day else ""))
    if "standing presentation" in k:
        m = re.search(r"\b(January|February|March|April|May|June|July|August|September|October|November|December) 20\d\d", f"{doc.get('title') or ''} {cat}")
        return "Investor presentation" + (", " + m[0] if m else ", " + day if day else "")
    if "deck" in k:
        p = _period(doc, False)
        return f"{p} earnings presentation" if p and routine else _title(doc) or (_human(i) + " presentation" + (", " + day if day else ""))
    first = re.split(r"\s*[(;—|]\s*", cat)[0].strip()
    return _title(doc) or (first[:80] + (", " + day if day else "") if len(first) > 5 else _human(i))


def _filing(doc):
    m = re.search(r"/(\d{18})/", str(doc.get("url") or ""))
    return re.sub(r"\D", "", str(doc.get("accession") or "")) or (m[1] if m else "") or str(doc.get("parent_doc_id") or doc.get("id"))


def names(plan):
    """{doc id: name} for every document of a plan; different documents get different names."""
    docs = plan.get("documents", []) if isinstance(plan, dict) else list(plan or [])
    by_id = {str(d.get("id")): d for d in docs}
    out = {i: describe(d) for i, d in by_id.items()}
    same = collections.defaultdict(list)
    for i, n in out.items():
        same[n].append(i)
    for n, ids in same.items():
        parent = {i: _filing(by_id.get(str(by_id[i].get("parent_doc_id")), by_id[i])) for i in ids}
        exhibits = {i: re.search(r"ex(?:hibit)?[-_ ]?(99\d{1,2}|99\.\d{1,2})", i, re.I) for i in ids}
        if len(set(parent.values())) == 1 and not any(exhibits.values()):
            continue
        days = {i: _day(by_id[i].get("filed")) or _day(by_id[i].get("date")) for i in ids}
        dated = all(days.values()) and len(set(days.values())) == len(ids)
        for i in ids:
            tail = "filed " + days[i] if dated else "exhibit " + re.sub(r"^99\.?", "99.", exhibits[i][1]) if exhibits[i] else i
            out[i] = f"{n} ({tail})"
    again = collections.Counter(out.values())      # the exhibit number was not enough
    for i, n in out.items():
        others = [j for j in out if j != i and out[j] == n]
        if again[n] > 1 and any(_filing(by_id[j]) != _filing(by_id[i]) and str(by_id[j].get("parent_doc_id")) != i
                                and str(by_id[i].get("parent_doc_id")) != j for j in others):
            out[i] = n + (f" [{i}]")
    return out


def words(doc_id, known=None):
    """The name of one document: from the plan's names, else from its id alone."""
    d = str(doc_id or "")
    return (known or {}).get(d) or (describe({"id": d}) if d else "")


_NOISE = [re.compile(p, re.I) for p in (
    r"\(\s*slide image [^()]*\)", r"\(embedded text layer\)", r"\(\s*HTML table #(?:[^()]|\([^()]*\))*\)", r"\s*\(prior-year comparative column[^()]*\)", r"\(table #\d+\)", r"HTML tables? \d+(?: of \d+)?\s*,?\s*(?=[^()]*\))",
    r"\(\s*statement lines? [\d ,–-]+\)", r"\(\s*(?:docs/\S+|[\w.-]+), ?(?:cached )?text lines? [\d ,–and-]+\)",
    r"\(\s*(?:docs/)?\S+\.(?:txt|htm|html|pdf|md)(?:,? ~?lines? [\d ,–and~-]+)?\s*\)", r"\(\s*~?(?:text )?lines? [\d ,–and~-]+\)",
    r"[,;]?\s*(?:cached text|full text)\s+\S+?(?:,?\s*~?lines? ~?[\d ,–and~-]+)?(?=[,;)\s]|$)",
    r"[,;]?\s*docs/\S+?\.(?:txt|htm|html|pdf|md)\b(?:,?\s*~?(?:text )?lines? ~?[\d–-]+(?:(?:, ?| and )\d[\d–-]*)*)?",
    r"[,;]?\s*~?(?:text )?lines? ~?\d[\d–-]*(?:(?:, ?| and )\d[\d–-]*)*",
    r"[,;]?\s*printed\s+" + QUOTED, r"[,;]?\s*heading\s+" + QUOTED, r"[,;]?\s*table header at\b")]
_COLUMN = re.compile(r"[,;]?\s*(?:column/period|period axis/header|year block|columns?)\s*(?:" + QUOTED + r"(?:\s+[1-4]Q\d\d)?|[^,;()]+)", re.I)
_ROW = re.compile(r"[,;]?\s*(?:\b(?:rows?|caption|label)\b\s*(?:#?\d+\s*)?(" + QUOTED + r")|\bline\s*(" + QUOTED + r")|\brow\s+#?\d+\b)", re.I)


def place(locator, doc_id=None):
    """(place, printed row name) of a recorded place: the table or section and page, without the text-file line
    numbers, the table counters of our own copy, and the column (the note names the period)."""
    s = re.sub(r"\s+", " ", str(locator or "")).strip()
    if doc_id:
        s = re.sub(r"^" + re.escape(str(doc_id)) + r"(?:\.\w{3,4})?\b[\s,:/-]*", "", s, flags=re.I)
        s = re.sub(r"\b" + re.escape(str(doc_id)) + r"\b(?=, text line)", "", s, flags=re.I)
    s = re.sub(r"^R\d+\.htm\s*\((.*?)\)(?=,|;|$)", r"\1", s)
    for rx in _NOISE:
        s = rx.sub("", s)
    s = _COLUMN.sub("", s)
    row = _ROW.search(s)
    printed = next((g for g in row.groups() if g), "").strip("'\"“” ") if row else ""
    s = _ROW.sub("", s)
    s = re.sub(r"\(\s*[,;]?\s*\)", "", s)
    s = re.sub(r"\s+([,;:)])", r"\1", re.sub(r"\s{2,}", " ", s))
    return re.sub(r"(?:\s*[,;:—–/-])+\s*$", "", s).strip(" ,;:"), printed


def _same(a, b):
    f = lambda t: re.sub(r"[^a-z]", "", re.sub(r"\(.*?\)", "", str(t).lower()))  # noqa: E731
    a, b = f(a), f(b)
    return bool(a) and bool(b) and (a in b or b in a)


def basis_words(basis_id, unit):
    """'vmc_consolidated_us_gaap', 'USD millions' -> 'Basis: vmc consolidated US GAAP; unit: USD millions'."""
    b = re.sub(r"\b(us|gaap|ifrs|eu|xbrl)\b", lambda m: m[1].upper(), str(basis_id or "").replace("_", " "))
    return f"Basis: {b}; unit: {unit}"


def note_line(sources, known=None, label=""):
    """'Sources: FY2024, FY2025: FY2025 Form 10-K, Consolidated Balance Sheets (Item 8); ...' for one row.
    sources: [(period, doc_id, locator)]. The row name is added where the document prints another one."""
    said = collections.OrderedDict()
    for period, doc_id, locator in sources:
        where, printed = place(locator, doc_id)
        if printed and label and not _same(printed, label):
            where += (", " if where else "") + f'line "{printed}"'
        said.setdefault((words(doc_id, known), where), []).append(period)
    return "Sources:\n" + "\n".join(f"{', '.join(p)}: {d}" + (f", {w}" if w else "") for (d, w), p in said.items()) if said else ""


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) != 1:
        print(__doc__)
        return 2
    for i, n in names(json.loads((Path(argv[0]) / "raw" / "document_plan.json").read_text(encoding="utf-8"))).items():
        print(f"{i}\t{n}")
    return 0


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    sys.exit(main())
