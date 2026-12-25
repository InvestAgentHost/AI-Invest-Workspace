#!/usr/bin/env python3
"""Read every table of every planned document ONCE, by script, and keep the rows for the whole run.

Agents then ask for rows instead of opening documents, and the completeness check compares every
printed row with the model (disclosure_inventory.py).

  table_store.py build WORKSPACE [--doc ID ...] [--fye MONTH] [--force]
      Writes raw/tables/<doc_id>.jsonl (one line per table row) and raw/tables/index.json.
      A document is re-read only when its cached file changed. Exit 3 when a document gave no
      table row and the plan does not say why (see "readability" below).
  table_store.py list WORKSPACE --doc ID [--grep REGEX]
      One line per table: number, title, rows, periods. Read this instead of the document.
  table_store.py show WORKSPACE --doc ID --table N [--table N ...]
      The rows of those tables, tab separated, with the period of each column.
  table_store.py find WORKSPACE --grep REGEX [--doc ID ...] [--limit 60]
      Rows whose label, sub-heading or table title matches, across documents.
  table_store.py records WORKSPACE --doc ID --table N [--table N ...] --out raw/candidates/X.jsonl
      Candidate records (shared-rules.md section 9) for those tables: value, period, caption,
      locator, raw text, scale. The agent adds the metric identity; it never retypes a number.

Readability: each document is `tables` (rows found), `text_only` (text, no table row) or `no_text`.
A text_only or no_text document needs `image_pages` (pages an agent must look at) or
`no_table_reason` (15+ characters: a transcript, a letter) in raw/document_plan.json. Call
transcripts are exempt. Otherwise it is listed as unreadable: the document may be made of
pictures, or its tables were lost when the text was made.

Periods come from the column headers. FY2025 = fiscal year or fiscal year-end balance; 3Q26 = the
quarter or the quarter-end balance; 6M26 / 9M26 = year to date; TTM3Q26 = trailing twelve months;
null = the header gave no period (the row keeps its number and position). The script never guesses
a period: check a null column in the document.
"""
import argparse
import hashlib
import html
import json
import re
import sys
from html.parser import HTMLParser
from pathlib import Path

VERSION = 8
NUM_RE = re.compile(r"^\(?\s*[-+−–]?\s*(?:US\$|[$€£¥])?\s*\(?\s*(\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?|\.\d+)\s*"
                    r"(%|x|pp|bps?)?\s*\)?\s*(%|x)?\s*(?:\*+|[a-z]\)?|\(\w\))?$", re.I)
DASH_RE = re.compile(r"^(?:US\$|[$€£¥])?\s*[-—–−]+\s*%?$")
YEAR_RE = re.compile(r"^(?:FY\s*)?((?:19|20)\d\d)\s*(?:[A-Z]|\d|\(\w\))?\*?$")   # 2016, FY2016, 2016A, "20161" (footnote 1)
MONTHS = {m: i for i, m in enumerate(
    "january february march april may june july august september october november december".split(), 1)}
MONTH_RE = re.compile(r"\b(" + "|".join(m if len(m) < 4 else m[:3] + "(?:" + m[3:] + ("|t" if m == "september" else "") + r")?" for m in MONTHS) + r")\b\.?", re.I)
WORD_NUM = {"three": 3, "six": 6, "nine": 9, "twelve": 12, "3": 3, "6": 6, "9": 9, "12": 12}
DUR_RE = re.compile(r"\b(three|six|nine|twelve|3|6|9|12)[\s-]*months?\b", re.I)
TTM_RE = re.compile(r"trailing[\s-]*(?:twelve|12|four)|\bttm\b|\bltm\b", re.I)
QTR_RE = re.compile(r"\b(?:q([1-4])|([1-4])q)\s*[-'’]?\s*(?:fy)?\s*((?:20)?\d\d)?\b|"
                    r"\b(first|second|third|fourth)\s+quarter\b", re.I)
ORD = {"first": 1, "second": 2, "third": 3, "fourth": 4}
YTD_RE = re.compile(r"\bytd\b|year[\s-]*to[\s-]*date", re.I)
ANNUAL_RE = re.compile(r"\b(?:fiscal\s+)?years?\s+ended\b|\bfiscal\s+years?\b|\bfor\s+the\s+years?\b|\bfull[\s-]*year\b|\bannual\b", re.I)
SCALE_RE = re.compile(r"\b(?:in|expressed in|amounts? in|dollars in|\$ in|€ in)\s+(thousands|millions|billions)\b|"
                      r"\((thousands|millions|billions)\b|\b(thousands|millions|billions)\s+(?:of\s+)?(?:u\.?s\.?\s+)?(?:dollars|euros?)", re.I)
SCALES = {"thousands": 1e3, "millions": 1e6, "billions": 1e9}
TRANSCRIPT_RE = re.compile(r"call|transcript|remarks|conference|fireside", re.I)
TEXT_SUFFIXES = {".txt", ".md", ".csv", ".tsv"}


# ---------------------------------------------------------------- HTML -> tables and text blocks
class Tables(HTMLParser):
    """Innermost tables as rows of (text, colspan), with the text blocks that come before each."""
    BLOCK = {"p", "div", "tr", "li", "br", "h1", "h2", "h3", "h4", "h5", "h6", "table"}
    VOID = {"br", "img", "hr", "meta", "link", "input", "col", "wbr"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.tables, self.stack, self.open, self.skip = [], [], [], 0
        self.blocks, self.cur, self.images = [], [], 0

    def _flush(self):
        t = re.sub(r"\s+", " ", "".join(self.cur)).strip()
        self.cur = []
        if t:
            self.blocks.append(t)

    def handle_starttag(self, tag, attrs):
        if tag == "img":
            self.images += 1
        if tag in self.VOID:
            if tag == "br" and not self.skip:
                self.handle_data(" ")
            return
        a = dict(attrs)
        hide = tag in ("script", "style", "ix:header", "head") or \
            "display:none" in (a.get("style") or "").replace(" ", "").lower()
        self.stack.append((tag, hide))
        if hide:
            self.skip += 1
        if self.skip:
            return
        if tag == "table":
            if not self.open:
                self._flush()
            self.open.append({"rows": [], "row": None, "cell": None, "before": self.blocks[-8:], "nested": False,
                              "at": len(self.blocks)})
            if len(self.open) > 1:
                self.open[-2]["nested"] = True
        elif tag == "tr" and self.open:
            self.open[-1]["row"] = []
        elif tag in ("td", "th") and self.open and self.open[-1]["row"] is not None:
            try:
                span = max(1, min(60, int(re.sub(r"\D", "", a.get("colspan") or "1") or 1)))
            except ValueError:
                span = 1
            self.open[-1]["cell"] = [[], span]

    def handle_endtag(self, tag):
        if tag in self.VOID or not any(t == tag for t, _ in self.stack):
            return
        hidden = False
        while self.stack:
            t, hide = self.stack.pop()
            if hide:
                self.skip -= 1
                hidden = True
            if t == tag:
                break
        if hidden or self.skip:
            return
        if not self.open:
            if tag in self.BLOCK:
                self._flush()
            return
        cur = self.open[-1]
        if tag in ("td", "th") and cur["cell"] is not None and cur["row"] is not None:
            text = re.sub(r"\s+", " ", "".join(cur["cell"][0]).replace("\u200b", "")).strip()
            cur["row"].append((text, cur["cell"][1]))
            cur["cell"] = None
        elif tag == "tr" and cur["row"] is not None:
            if any(t for t, _ in cur["row"]):
                cur["rows"].append(cur["row"])
            cur["row"] = None
        elif tag == "table":
            self.open.pop()
            if cur["rows"]:
                self.tables.append({"rows": cur["rows"], "before": cur["before"]})
                if not self.open:
                    # the last text of a layout table is the title of the next one
                    for row in cur["rows"][-2:]:
                        t = " ".join(x for x, _ in row if x)
                        if len(row) and t and not any(is_num(x) for x, _ in row):
                            self.blocks.append(t[:300])
        elif tag in self.BLOCK and cur["cell"] is not None:
            cur["cell"][0].append(" ")

    def handle_data(self, d):
        if self.skip:
            return
        d = d.replace("\u00a0", " ").replace("\u2009", " ").replace("\u202f", " ")
        if self.open:
            if self.open[-1]["cell"] is not None:
                self.open[-1]["cell"][0].append(d)
        else:
            self.cur.append(d)


def is_num(text):
    return bool(NUM_RE.match(text)) and not YEAR_RE.match(text)


def to_value(text):
    """(value, decimals, is_pct) of a printed number; a dash is 0; None when it is not a number."""
    if DASH_RE.match(text):
        return 0.0, 0, False
    m = NUM_RE.match(text)
    if not m:
        return None
    digits = m.group(1).replace(",", "")
    neg = "(" in text.split(m.group(1))[0] or bool(re.match(r"^\(?\s*(?:US\$|[$€£¥])?\s*[-−–]", text))
    return (-float(digits) if neg else float(digits)), len(digits.split(".")[1]) if "." in digits else 0, "%" in text


def grid_row(cells):
    """[(text, first_col, last_col)] of the non-empty cells; '$', ')', '%' and '(' cells join the number."""
    out, col = [], 0
    for text, span in cells:
        a, b = col, col + span - 1
        col += span
        if not text:
            continue
        if out and re.match(r"^[)%x]+\*?$|^\)\s*%$|^%\s*\)$", text) and re.search(r"\d", out[-1][0]):
            out[-1] = (out[-1][0] + text, out[-1][1], b)
            continue
        if out and re.match(r"^(?:US\$|[$€£¥])?\s*\(?$", out[-1][0]) and out[-1][0]:
            out[-1] = (out[-1][0] + text, out[-1][1], b)
            continue
        out.append((text, a, b))
    return out


# ---------------------------------------------------------------- periods
RUNNING_HEAD = re.compile(r"table of contents|^\W*(?:part\s+[ivx]+\b|item\s+\d+[a-c]?\b)|\bpart\s+[ivx]+\s*$|annual report (?:on form|\d{4})|^page\b|"
                          r"\b(?:continued)\)?\s*$|^\W*\d+\W*$|^(?:notes?\b.{0,60}statements)\b", re.I)


def spell_dates(text):
    """12/31/19 and 9/30/2026 -> "December 31 2019": numeric dates read like printed ones."""
    def one(m):
        mo, y = int(m.group(1)), int(m.group(3))
        if not 1 <= mo <= 12:
            return m.group(0)
        return "%s %s %d" % (list(MONTHS)[mo - 1], m.group(2), y + 2000 if y < 100 else y)
    return re.sub(r"\b(\d{1,2})/(\d{1,2})/(\d{4}|\d{2})\b", one, text)


def month_of(text):
    m = MONTH_RE.search(text)
    return MONTHS[next(k for k in MONTHS if k.startswith(m.group(1).lower()[:3]))] if m else None


def label_period(year, month, fye, months=None, ttm=False):
    """The model's period label. months: 3, 6, 9, 12 for a flow; None for a balance or unknown length."""
    if ttm:
        months = 12
    if month is None:
        return "FY%d" % year if months in (None, 12) and not ttm else None
    back = (month - fye) % 12                      # months since the last fiscal year end
    fy = year if month <= fye else year + 1
    if back == 0:
        q = 4
    elif back % 3 == 0:
        q = back // 3
    else:
        return None
    yy = "%02d" % (fy % 100)
    if months == 12:
        return "FY%d" % fy if q == 4 else "TTM%dQ%s" % (q, yy)
    if months == 3:
        return "%dQ%s" % (q, yy)
    if months in (6, 9):
        return "%dM%s" % (months, yy) if q * 3 == months else None
    return "FY%d" % fy if q == 4 else "%dQ%s" % (q, yy)


def header_period(col_text, head_text, near, doc, fye):
    """Period of a column from its header words, then from the words over the whole table."""
    t = col_text = spell_dates(col_text)
    years = re.findall(r"\b((?:19|20)\d\d)(?=\d?\b)", t)
    q = QTR_RE.search(t)
    if q and (q.group(1) or q.group(2) or q.group(4)):
        n = int(q.group(1) or q.group(2) or ORD[q.group(4).lower()])
        y = int(years[-1]) if years else (2000 + int(q.group(3)[-2:]) if q.group(3) else None)
        if y:
            if TTM_RE.search(t):
                return "TTM%dQ%02d" % (n, y % 100)
            if YTD_RE.search(t):
                return {1: "1Q%02d", 2: "6M%02d", 3: "9M%02d"}[n] % (y % 100) if n < 4 else "FY%d" % y
            return "%dQ%02d" % (n, y % 100)
    if not years:
        m = re.search(r"\bfy\s*'?(\d\d)\b", t, re.I)
        return "FY%d" % (2000 + int(m.group(1))) if m else None
    year = int(years[-1])
    if len(set(years)) > 1 and re.search(r"\bvs\.?\b|versus|change|compared|/", t, re.I):
        return None                                # a comparison column, not a period
    if re.search(r"\b(?:change|increase|decrease)s?\b.*\b(?:from|since|over|versus|vs)\b", t, re.I):
        return None                                # "change in tonnage from 2017" is this year's change, not 2017
    month, dur = month_of(t), DUR_RE.search(t)
    annual, ttm, ytd = bool(ANNUAL_RE.search(t)), bool(TTM_RE.search(t)), bool(YTD_RE.search(t))
    table_text = head_text if month else head_text + " " + near   # a dated column is not re-dated by the prose
    if not (dur or annual or ttm or ytd):
        dur, annual, ttm = DUR_RE.search(table_text), bool(ANNUAL_RE.search(table_text)), bool(TTM_RE.search(table_text))
        if len({x.lower() for x in DUR_RE.findall(table_text)}) > 1:
            dur = None                             # the table holds two lengths; the column does not say which
            if month is None:
                return None
    if month is None:
        month = month_of(table_text) if (dur or ttm or not annual) else None
        if month is None and doc["interim_month"] and (dur or ttm):
            month = doc["interim_month"]
    months = WORD_NUM[dur.group(1).lower()] if dur else 12 if annual else None
    if ytd and not dur and month:
        months = (month - fye) % 12 or 12
    if month is None and months in (3, 6, 9):
        return None
    if months is None and month is None and doc["interim_month"] and not doc["annual"]:
        return None                                # a bare year in a quarterly report says nothing about the length
    return label_period(year, month, fye, months, ttm)


def own_period(text, doc, fye):
    """Period named by a row's own words: a date with its year, or "year ended ..."."""
    if not re.search(r"\b(?:19|20)\d\d\b", text) or len(text) > 90:
        return None
    if not (month_of(text) or re.fullmatch(r"\W*(?:19|20)\d\d\W*", text)):
        return None
    if len(set(re.findall(r"\b(?:19|20)\d\d\b", text))) > 1:
        return None
    first = re.search(r"\b([A-Za-z]{3,9})\.?\s+1,?\s+((?:19|20)\d\d)\b", text)
    if first and month_of(first.group(0)) == fye % 12 + 1:       # an opening balance is last year's closing one
        return "FY%d" % (int(first.group(2)) - (1 if fye == 12 else 0))
    return header_period(text, "", "", doc, fye)


def header_row(cells):
    """True for a row that only names columns: years, dates, lengths, units; no number of its own."""
    filled = [spell_dates(t) for t, _, _ in cells]
    if any(is_num(t) for t in filled):
        return False
    return any(YEAR_RE.match(t) or re.search(r"\b(?:19|20)\d\d\b", t) or DUR_RE.search(t) or QTR_RE.search(t)
               or ANNUAL_RE.search(t) or TTM_RE.search(t) or (month_of(t) and len(t) < 40) for t in filled)


def above(cells, a, b, label_end):
    """The one cell of a header row that stands over columns a..b: the largest overlap, else the
    nearest within two columns. A cell that ends inside the label column is a stub, not a header."""
    best, key = "", None
    for text, x, y in cells:
        if y <= label_end:
            continue
        shared = min(b, y) - max(a, x) + 1
        k = (0, -shared, abs((x + y) - (a + b))) if shared > 0 else (1, -shared, abs((x + y) - (a + b)))
        if shared < -1:
            continue
        if key is None or k < key:
            best, key = text, k
    return best


def read_tables(tables, doc, fye):
    """Yield one record per table row that prints a number."""
    for n, tab in enumerate(tables, 1):
        before = [b for b in tab["before"] if len(b) <= 300]
        words = [b for b in reversed(before) if re.search(r"[A-Za-z]{3}", b)]
        title = next((b for b in words if not RUNNING_HEAD.search(b)), words[0] if words else "")
        near = " ".join(before[-3:])
        heads, ctx, dated_ctx, body, fresh = [], "", None, False, True
        scale = None
        for text in [r for row in tab["rows"][:6] for r, _ in row] + before[-3:]:
            m = SCALE_RE.search(text)
            if m:
                scale = SCALES[next(g for g in m.groups() if g).lower()]
                break
        for i, raw in enumerate(tab["rows"]):
            cells = grid_row(raw)
            if not cells:
                continue
            nums = [(c, to_value(c[0])) for c in cells if is_num(c[0]) or DASH_RE.match(c[0])]
            label = next((c for c in cells if re.search(r"[A-Za-z]{2,}", c[0]) and not is_num(c[0])), None)
            beyond = [c for c in cells if c[1] > 0]
            if len(cells) == 1 and cells[0][1] == 0 and own_period(cells[0][0], doc, fye) and any(header_period(
                    above(h, x, y, -1), "", "", doc, fye) is None for h in heads[-1:] for _, x, y in h[1:]):
                ctx, dated_ctx = cells[0][0][:120], own_period(cells[0][0], doc, fye)
                continue
            if header_row(cells) and not (nums and label) and (not body or header_row(beyond)):
                if body and fresh:
                    heads, fresh = [], False       # a second header block inside the table starts again
                heads.append(cells)
                continue
            if not nums:
                if label and len(cells) <= 2:
                    ctx = label[0][:120]           # a sub-heading; a dated one holds until the next dated one
                    dated_ctx = own_period(ctx, doc, fye) or dated_ctx
                    if not body and SCALE_RE.search(ctx):
                        ctx = ""
                elif not body:
                    heads.append(cells)
                continue
            if label is None:
                continue
            nums = [(c, v) for c, v in nums if c[1] > label[1]] or nums
            body, fresh = True, True
            head_text = " ".join(t for h in heads for t, _, _ in h)
            row = []
            for (text, a, b), (value, dec, pct) in nums:
                over = " ".join(filter(None, (above(h, a, b, label[2]) for h in heads)))
                row.append({"v": value, "s": text, "d": dec, "p": header_period(over, head_text, near, doc, fye),
                            **({"pct": 1} if pct else {}), **({"h": over[-60:]} if over else {})})
            notes = [c for c in row if re.match(r"^notes?\b", c.get("h", ""), re.I) and not c["p"]]
            row = [c for c in row if c not in notes]
            if not row:
                continue
            if not any(c["p"] for c in row) and not re.search(r"\b(?:19|20)\d\d\b", " ".join(c.get("h", "") for c in row)):
                dated = own_period(label[0], doc, fye) or dated_ctx
                for c in row:                      # "Balance at December 31, 2025 | Aggregates | Asphalt": the row is dated
                    c["p"] = dated
            yield {"doc": doc["id"], "t": n, "r": i + 1, "label": label[0][:200], "ctx": ctx, "title": title[:200],
                   "scale": scale, "cells": row}


# ---------------------------------------------------------------- plain text (PDF decks, transcripts)
def split_cells(line):
    if "\t" in line:
        cells = line.split("\t")
    elif line.count("|") >= 2:
        cells = line.strip().strip("|").split("|")
    else:
        cells = re.split(r"\s{2,}", line.strip())
    return [c.strip() for c in cells if c.strip()]


def text_rows(text, doc, fye):
    """Table rows of a text layer: cells separated by tabs, bars or two spaces. Headers are read only
    when they hold one period per number."""
    title, heads, n, last = "", [], 1, -9
    for i, line in enumerate(text.splitlines(), 1):
        cells = split_cells(line) if line.strip() else []
        if not cells:
            continue
        nums = [c for c in cells if is_num(c)]
        labels = [c for c in cells if re.search(r"[A-Za-z]{2,}", c) and not NUM_RE.match(c)]
        if nums and labels and len(labels) <= 2:
            if i - last > 12:
                n += 1
            last = i
            vals = [c for c in cells if is_num(c) or DASH_RE.match(c)]
            per = heads if len(heads) == len(vals) else [None] * len(vals)
            row = []
            for c, p in zip(vals, per):
                v, d, pct = to_value(c)
                row.append({"v": v, "s": c, "d": d, "p": p, **({"pct": 1} if pct else {})})
            yield {"doc": doc["id"], "t": n, "r": i, "label": labels[0][:200], "ctx": "", "title": title[:200],
                   "scale": None, "cells": row}
            continue
        if not nums:
            found = [header_period(c, " ".join(cells), "", doc, fye) for c in cells]
            if len([p for p in found if p]) >= 2:
                heads = [p for p in found if p]
            elif len(line.strip()) <= 120 and re.search(r"[A-Za-z]{3}", line):
                title = line.strip()


# ---------------------------------------------------------------- workspace
def plan_docs(root):
    plan = json.loads((root / "raw" / "document_plan.json").read_text(encoding="utf-8"))
    return plan, [d for d in plan.get("documents", []) if isinstance(d, dict) and d.get("id")]


def doc_periods(doc):
    p = doc.get("periods")
    return [p] if isinstance(p, str) else [x for x in (p or []) if isinstance(x, str)]


def doc_info(doc, fye):
    ps = doc_periods(doc)
    interim = next((re.match(r"^([1-4])Q", p) for p in ps if re.match(r"^[1-4]Q", p)), None)
    q = int(interim.group(1)) if interim else None
    return {"id": doc["id"], "annual": any(p.startswith("FY") for p in ps),
            "interim_month": ((fye + 3 * q - 1) % 12 + 1) if q else None}


def source_of(root, doc):
    """(kind, path): the original HTML when it is cached, else the parsed text."""
    c = doc.get("cached_path")
    if c and (root / c).is_file() and (root / c).suffix.lower() in (".htm", ".html", ".xml"):
        return "html", root / c
    for f in ("parsed_path", "cached_path"):
        p = doc.get(f)
        if p and (root / p).is_file() and (root / p).suffix.lower() in TEXT_SUFFIXES:
            return "text", root / p
    return None, None


def safe(doc_id):
    return re.sub(r"[^A-Za-z0-9_.-]+", "_", doc_id)


def read_document(root, doc, fye):
    kind, path = source_of(root, doc)
    info = doc_info(doc, fye)
    if kind is None:
        return [], {"method": None, "images": 0}
    raw = path.read_text(encoding="utf-8", errors="replace")
    if kind == "html":
        p = Tables()
        p.feed(raw)
        rows = list(read_tables(p.tables, info, fye))
        images = p.images
        if rows:
            return rows, {"method": "html", "images": images}
        parsed = doc.get("parsed_path")            # pictures with an OCR or filer text layer
        if parsed and (root / parsed).is_file():
            return list(text_rows((root / parsed).read_text(encoding="utf-8", errors="replace"), info, fye)), \
                {"method": "text", "images": images}
        return [], {"method": "html", "images": images}
    return list(text_rows(raw, info, fye)), {"method": "text", "images": 0}


def readability(doc, entry):
    if entry["rows"]:
        return "tables"
    if TRANSCRIPT_RE.search(str(doc.get("category") or doc["id"])):
        return "transcript"
    if doc.get("image_pages") or len(str(doc.get("no_table_reason", "")).strip()) >= 15 \
            or len(str(doc.get("no_text_reason", "")).strip()) >= 15:
        return "declared"
    return "unreadable"


def build(root, only=None, fye=None, force=False):
    root = Path(root)
    plan, docs = plan_docs(root)
    fye = int(fye or plan.get("fye_month") or 12)
    out = root / "raw" / "tables"
    out.mkdir(parents=True, exist_ok=True)
    ipath = out / "index.json"
    index = json.loads(ipath.read_text(encoding="utf-8")) if ipath.exists() else {}
    if index.get("version") != VERSION or index.get("fye_month") != fye:
        index = {"version": VERSION, "fye_month": fye, "documents": {}}
    entries, read = index["documents"], 0
    for d in docs:
        if only and d["id"] not in only:
            continue
        kind, path = source_of(root, d)
        if path is None:
            if d.get("status") == "reviewed":
                entries[d["id"]] = {"sha256": None, "rows": 0, "tables": 0, "images": 0, "method": None}
            continue
        sha = hashlib.sha256(path.read_bytes()).hexdigest()
        key = hashlib.sha256((sha + "|" + ",".join(doc_periods(d))).encode()).hexdigest()
        f = out / (safe(d["id"]) + ".jsonl")
        old = entries.get(d["id"])
        if not force and old and old.get("key") == key and f.is_file():
            continue
        rows, meta = read_document(root, d, fye)
        with open(f, "w", encoding="utf-8") as fh:
            for r in rows:
                fh.write(json.dumps(r, ensure_ascii=False) + "\n")
        read += 1
        entries[d["id"]] = {"sha256": sha, "key": key, "rows": len(rows), "tables": len({r["t"] for r in rows}),
                            "with_period": sum(any(c["p"] for c in r["cells"]) for r in rows), **meta}
    ids = {d["id"]: d for d in docs}
    for i in [i for i in entries if i not in ids]:
        del entries[i]
    for i, e in entries.items():
        e["readability"] = readability(ids[i], e)
    ipath.write_text(json.dumps(index, indent=1, ensure_ascii=False), encoding="utf-8")
    unreadable = sorted(i for i, e in entries.items() if e["readability"] == "unreadable"
                        and ids[i].get("status") != "inaccessible")
    look = sorted(i for i, e in entries.items() if ids[i].get("image_pages"))
    return {"status": "blocked" if unreadable else "pass", "documents": len(entries), "read_now": read,
            "rows": sum(e["rows"] for e in entries.values()),
            "rows_with_period": sum(e.get("with_period", 0) for e in entries.values()),
            "unreadable": unreadable, "documents_with_image_pages": look}


def load(root, doc_id):
    """The number rows of a document: its tables, and the charts two readers read (pictures.py merge)."""
    out = []
    for p in (Path(root) / "raw" / "tables" / (safe(doc_id) + ".jsonl"), Path(root) / "raw" / "tables" / "pictures" / (safe(doc_id) + ".jsonl")):
        if p.is_file():
            out += [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines() if x.strip()]
    return out


def all_rows(root, statuses=("reviewed",)):
    """(plan document, its rows) for every planned document with a table file."""
    _, docs = plan_docs(Path(root))
    for d in docs:
        if statuses and d.get("status") not in statuses:
            continue
        yield d, load(root, d["id"])


def line_of(r):
    ctx = (r["ctx"] + " > ") if r["ctx"] else ""
    return "%s t%d r%d | %s%s | %s" % (r["doc"], r["t"], r["r"], ctx, r["label"],
                                      " ; ".join("%s=%s" % (c["p"] or "?", c["s"]) for c in r["cells"]))


def cmd_list(root, doc, grep):
    rows, by = load(root, doc), {}
    for r in rows:
        by.setdefault(r["t"], []).append(r)
    rx = re.compile(grep, re.I) if grep else None
    for t, rs in by.items():
        text = rs[0]["title"] + " " + " ".join(r["label"] + " " + r["ctx"] for r in rs)
        if rx and not rx.search(text):
            continue
        ps = list(dict.fromkeys(c["p"] for r in rs for c in r["cells"] if c["p"]))
        print("t%d | %s | %d rows: %s … | %s" % (t, rs[0]["title"][:80], len(rs),
                                                "; ".join(r["label"][:28] for r in rs[:3]), ",".join(ps[:6]) or "no period"))
    return 0


def cmd_show(root, doc, tables):
    for r in load(root, doc):
        if r["t"] in tables:
            print(line_of(r))
    return 0


def cmd_find(root, grep, docs, limit):
    rx, n = re.compile(grep, re.I), 0
    for d, rows in all_rows(root, None):
        if docs and d["id"] not in docs:
            continue
        for r in rows:
            if rx.search(r["label"]) or rx.search(r["ctx"]) or rx.search(r["title"]):
                n += 1
                if n <= limit:
                    print(line_of(r))
    if n > limit:
        print("... %d more rows; narrow --grep or --doc" % (n - limit))
    return 0 if n else 3


def cmd_records(root, doc, tables, out):
    root = Path(root)
    _, docs = plan_docs(root)
    meta = next(d for d in docs if d["id"] == doc)
    recs = []
    for r in load(root, doc):
        if r["t"] not in tables:
            continue
        for c in r["cells"]:
            recs.append({"candidate_key": None, "caption": r["label"], "section": r["ctx"], "table_title": r["title"],
                         "period": c["p"], "column_header": c.get("h", ""), "value": c["v"], "reported_text": c["s"],
                         "value_kind": "exact", "raw_scale": r["scale"], "unit": "%" if c.get("pct") else None,
                         "doc_id": doc, "locator": "table %d row %d (%s%s)" % (r["t"], r["r"], "picture %s: " % r["picture"].split("#")[-1] if r.get("picture") else "", r["title"][:60]),
                         "source_url": meta.get("url"), "source_sha256": meta.get("sha256"), "transcribed_by": "table_store.py"})
    p = root / out
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, "a", encoding="utf-8") as fh:
        for x in recs:
            fh.write(json.dumps(x, ensure_ascii=False) + "\n")
    print("%d records from %s tables %s -> %s (%d without a period)" % (
        len(recs), doc, ",".join(map(str, tables)), out, sum(x["period"] is None for x in recs)))
    return 0 if recs else 3


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build"); b.add_argument("workspace"); b.add_argument("--doc", action="append")
    b.add_argument("--fye", type=int); b.add_argument("--force", action="store_true")
    li = sub.add_parser("list"); li.add_argument("workspace"); li.add_argument("--doc", required=True); li.add_argument("--grep")
    s = sub.add_parser("show"); s.add_argument("workspace"); s.add_argument("--doc", required=True)
    s.add_argument("--table", type=int, action="append", required=True)
    f = sub.add_parser("find"); f.add_argument("workspace"); f.add_argument("--grep", required=True)
    f.add_argument("--doc", action="append"); f.add_argument("--limit", type=int, default=60)
    r = sub.add_parser("records"); r.add_argument("workspace"); r.add_argument("--doc", required=True)
    r.add_argument("--table", type=int, action="append", required=True); r.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    if a.cmd == "build":
        if a.fye is not None and not 1 <= a.fye <= 12:
            ap.error("--fye must be 1-12")
        try:
            res = build(a.workspace, a.doc, a.fye, a.force)
        except (OSError, ValueError, KeyError) as exc:
            print(json.dumps({"status": "error", "error": "%s: %s" % (type(exc).__name__, exc)}))
            return 2
        print(json.dumps(res, ensure_ascii=False))
        return 0 if res["status"] == "pass" else 3
    if a.cmd == "list":
        return cmd_list(a.workspace, a.doc, a.grep)
    if a.cmd == "show":
        return cmd_show(a.workspace, a.doc, set(a.table))
    if a.cmd == "find":
        return cmd_find(a.workspace, a.grep, a.doc, a.limit)
    return cmd_records(a.workspace, a.doc, a.table, a.out)


if __name__ == "__main__":
    sys.exit(main())
