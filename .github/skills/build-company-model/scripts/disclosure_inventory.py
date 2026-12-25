#!/usr/bin/env python3
"""Disclosure inventory: list what the company's own documents repeatedly quantify, and require every
recurring item to be in the model or excluded with a recorded reason.

Without this check the KPI list is whatever the research agents happen to notice in tables. This script
reads the text of every reviewed planned document (`parsed_path` in raw/document_plan.json, or a
text/HTML/JSON/CSV `cached_path`) and extracts two kinds of candidates:

  1. table rows: every row of every table (raw/tables/, written once by table_store.py), compared with
     the model BY VALUE AND PERIOD (table_check.py). A row is covered only when one model row holds its
     numbers. Rows nothing covers are listed by table, statements and notes included; page furniture,
     rows outside the window and rows without a period are counted, never dropped in silence. Before a
     workbook exists (no --model or --values) rows are listed by name only;
  2. quantities in sentences: every number whose nearby words (up to four content words before it, or
     after it as in "EUR 2.4 billion of EUV sales") contain a driver word -- price, volume, mix,
     productivity, inflation, orders, backlog, organic/core growth, units, shipments, deliveries,
     aftermarket, OE, margin, leverage, conversion, headcount, dividends, repurchases, interest rate,
     maturity, liquidity, royalties, ... -- or a company keyword (segment,
     product-line, technology and end-market names). Each number in a sentence is its own candidate, so
     the other quantities in a sentence or table the model already uses ("siblings") are listed too.
     For call transcripts only the prepared remarks are read; the Q&A is cut off.

Candidates with the same wording (numbers, dates and period words removed; plurals and revenue/sales
synonyms normalised; word order ignored) are grouped across documents. A group is RECURRING when it
appears in documents for two or more distinct periods (the latest period in each document's plan
`periods`), or when a table row shows two or more values (comparative columns). Forward-looking
statements are listed as guidance and do not block.

Every recurring group must end in one of:
  - matched: a model row holds the printed values (table rows and sentences). A sentence whose
    wording equals a row name but whose value is not in that row is listed again ("name only");
  - a decision in raw/candidate_decisions.json:
      {"decisions": [
        {"keys": ["<key>", ...], "decision": "in_model", "row": "<Sheet>:<row label or row_id>", "by": "<reviewer>"},
        {"keys": ["<key>"], "decision": "admitted", "metric_id": "<register id>", "by": "<reviewer>"},
        {"keys": ["<key>"], "decision": "excluded", "reason_code": "<code>", "note": "<why, with the evidence>",
         "by": "<reviewer>"}]}
    reason codes: one_off, guidance, market_statistic, out_of_perimeter, boilerplate, and three
    codes that say the item is held elsewhere -- duplicate, statement_line, other_schedule. These three
    need `home`: "<Sheet>:<row label or row_id>" of a row that EXISTS in the workbook; without it the
    item stays unresolved. For table rows `keys` also takes a table key (T...), which decides every
    listed row of that table.
    `not_core` and `not_operating` are the ANALYST'S decision, never an agent's: they count only with
    "by": "analyst" and "answer": "<his words>" that stand in raw/decisions.md. Otherwise the item stays
    unresolved; put it in the model (a supplementary sheet when it is not central). `one_off` is refused
    for a table row or repeated sentence whose numbers change over three or more periods.
A whole schedule left out in raw/schedule_decisions.json (schedules.py) covers the rows of its tables.
raw/kpi_admission.json (the admission agent's list) is checked the same way: an entry excluded because
another schedule holds it needs `homes`: {"<source_key>": "<Sheet>:<row>"} for each of its source keys.
Everything left out that the company prints in three or more periods, and every close call that is in, is
written to raw/exclusions_for_analyst.md: one list for the analyst; it does not block.
Anything else is unresolved and blocks finalization.

Company keywords come from --keywords, raw/inventory_keywords.json ({"keywords": [...]}) and the
register's segment names.

Usage:
  disclosure_inventory.py WORKSPACE [--workbook outputs/RUN/model.xlsx] [--model outputs/RUN/model.json |
      --values outputs/RUN/model_values.json] [--keywords "Aerospace,Marine,EUV"]
      [--decisions raw/candidate_decisions.json] [--out raw/disclosure_inventory.json]
      [--worklist raw/candidate_worklist.md] [--min-periods 2]

Exit codes: 0 pass; 3 blocked (unresolved recurring candidates, reviewed documents without text, or no
document text at all); 1 invalid decisions; 2 unreadable input.
"""
import argparse
import collections
import csv
import hashlib
import html
import io
import json
import re
import sys
from pathlib import Path

ROW_MAP_SHEET = "_Model Row Map"
NOT_GRID = ("Cover", "Charts", "Sources", "Guide Scorecard", "Guide History", "Definition Changes", "Blank Cell Audit", "Checkpoint Scope")
REASON_CODES = {"one_off", "guidance", "market_statistic", "not_core", "not_operating", "out_of_perimeter", "duplicate",
                "boilerplate", "statement_line", "other_schedule"}
ANALYST_CODES = {"not_core", "not_operating"}      # only the analyst may say that a printed series does not belong
HOME_CODES = {"duplicate", "statement_line", "other_schedule"}   # "held elsewhere": the row must exist
ADMISSION_HOME = {"financial_schedule", "duplicate_of", "duplicate", "statement_line", "other_schedule"}
TEXT_SUFFIXES = {".txt", ".md", ".htm", ".html", ".xml", ".csv", ".tsv", ".json"}

DRIVERS = {
    "V": r"units?|shipments?|shipped|ships|deliver(?:y|ies|ed)|installed base|capacity|utili[sz]ation|"
         r"production rates?|build rates?|per month|shipsets?|flight hours|shop visits?|wafers?|aircraft|"
         r"engines?|fleet|load factor|tonnes|tons|volumes?|systems? (?:sold|shipped|recogni[sz]ed)|"
         r"subscribers?|users?|stores?|locations|sites|facilities|plants|square feet|footprint",
    "P": r"pric(?:e|es|ing)|net price|average selling prices?|asps?|yield|mix|realization|realisation",
    "B": r"organic(?:ally)?|core|comparable|constant currency|foreign exchange|fx|currency|acquisitions?|"
         r"acquired|divestitures?|productivity|inflation|tariffs?|cost savings|savings|synerg(?:y|ies)|"
         r"incrementals?|decrementals?|operating leverage|restructuring|legacy",
    "O": r"orders?|order intake|bookings?|booked|backlog|book-to-bill|remaining performance obligations?|"
         r"rpo|pipeline|awards?|funded|unfunded",
    "S": r"aftermarket|oe|oem|original equipment|commercial|military|defen[cs]e|end[- ]markets?|segments?|"
         r"services?|spares?|space|marine|distribution|channel|geograph(?:y|ic)|region|customers?",
    "H": r"employees|headcount|research and development|r&d|leverage|conversion|free cash flow|margins?|"
         r"ebitda|attrition|engagement|satisfaction|sole[- ]sourced|single[- ]sourced|concentration",
    "F": r"dividends?|repurchas(?:e|ed|es|ing)|buybacks?|purchased and retired|remaining (?:under|authori[sz]ation)|"
         r"authori[sz]ation|maturit(?:y|ies)|interest rates?|effective rate|average rate|fixed[- ]rate|floating[- ]rate|"
         r"liquidity|borrowing capacity|credit (?:facility|line)|line of credit|total capital|royalt(?:y|ies)|"
         r"lease (?:cost|expense)|cash paid|stripping|purchase obligations?",
}
DRIVER_RE = {k: re.compile(r"\b(?:" + v + r")\b", re.I) for k, v in DRIVERS.items()}
CATEGORY_ORDER = "VPBOSHF"
CATEGORY_NAMES = {"V": "Volume and capacity", "P": "Price and mix", "B": "Growth bridges and cost drivers",
                  "O": "Orders and backlog", "S": "Segment, channel and end-market detail",
                  "H": "Other operating and non-GAAP measures",
                  "F": "Capital returns, debt and other financing measures"}

NUM = r"\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?"
QUANTITY_RE = re.compile(
    r"(?<![\w.,])(?P<cur>US\$|[$€£¥]|USD |EUR |GBP |JPY )?\s?(?P<num>" + NUM + r")\s?"
    r"(?P<unit>%|percent(?:age points?)?\b|pp\b|ppts?\b|bps?\b|basis points?\b|million\b|billion\b|"
    r"thousand\b|trillion\b|bn\b|mn\b|mm\b|m\b|k\b|x\b|times\b)?", re.I)
YEAR_RE = re.compile(r"^(?:19|20)\d\d$")
MONTHS = r"jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|jul(?:y)?|aug(?:ust)?|" \
         r"sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?"
MASK_RE = [
    re.compile(r"\b(?:[1-4]q|q[1-4])\s?['’]?\d{2,4}\b|\bfy\s?['’]?\d{2,4}\b|\b[12]h\s?['’]?\d{2,4}\b|"
               r"\bh[12]\s?['’]?\d{2,4}\b|\b[369]m\s?['’]?\d{2,4}\b|\b(?:19|20)\d\d-\d\dm\b", re.I),
    re.compile(r"\b(?:" + MONTHS + r")\.?\s+\d{1,2},?\s+(?:19|20)\d\d\b", re.I),
    re.compile(r"\b(?:notes?|items?|pages?|sections?|parts?|exhibits?|tables?|slides?|footnotes?|figures?|"
               r"chapters?|rule|form)\s+\d+[a-z]?(?:\s*(?:and|,|-|–|to)\s*\d+[a-z]?)*", re.I),
    re.compile(r"\(\d\)|\[\d+\]|\b\d+(?:st|nd|rd|th)\b", re.I),
]
# forward-looking only when a forward VERB or phrase governs the number in
# the same sentence; nouns ("projects", "targets") and comparisons
# ("than expected") describe history and never make a figure guidance
FORWARD_RE = re.compile(r"\b(?:expects?|expected to|(?:is|are|was|were) expected|expecting|guidance|outlook|"
                        r"anticipat\w+|targeting|target(?:s)? (?:of|for)|forecast(?:s|ing)?|plans? to|"
                        r"projected to|aims? to|intends? to|going forward|next year|will (?:be|reach|grow|deliver)|"
                        r"by (?:19|20)\d\d|long[- ]term (?:target|goal|framework))\b", re.I)
BOILER_RE = re.compile(r"forward-looking|safe harbor|non-gaap financial measures? (?:is|are|should)|"
                       r"webcast|www\.|investor relations|cautionary|risk factors|is not a substitute|"
                       r"copyright|all rights reserved", re.I)
YTD_RE = re.compile(r"\b(?:ytd|year[- ]to[- ]date|through (?:the )?(?:q[1-4]|[1-4]q|first|second|third|fourth)|"
                    r"nine months|six months|first (?:half|nine months)|9m|6m|h1|1h|9 months|6 months)\b", re.I)
# where the Q&A actually begins: the first question being taken — never the
# operator's opening mention that "there will be a question-and-answer session"
QA_RE = re.compile(r"(?:our|the) first question|first question (?:comes|is) from|"
                   r"question comes from the line of|"
                   r"we(?:'ll| will) now (?:take|begin|open)[^.\n]{0,40}questions|"
                   r"(?:open|opening) (?:up )?the (?:line|lines|floor|call) (?:for|to) questions|"
                   r"operator\s*[:\n].{0,200}?(?:first|next) question", re.I | re.S)
TRANSCRIPT_RE = re.compile(r"call|transcript|remarks|conference|fireside", re.I)
FILING_RE = re.compile(r"(?<![a-z0-9])(?:10-?k|10-?q|20-?f|40-?f|s-1|def[_ -]?14a)(?![a-z])|"
                       r"\b(?:annual[_ -]?report|quarterly[_ -]?report|filing|proxy|prospectus)\b", re.I)
NO_TEXT_OK_RE = re.compile(r"xbrl|api|dataset|data[_ -]?file|database", re.I)
TABLE_NUM_CELL = re.compile(r"^\(?[-+−]?(?:[$€£¥]|US\$)?\s?(?:" + NUM + r")\s?(?:%|x|pp|bps?)?\)?\*?$|^[—–-]$|^n/?[ma]$",
                            re.I)
SENTENCE_BREAK = re.compile(r"\d|[;:•]|\.\s")

STOP = set("""
a an the of by to at in on for from with and or as is are was were be been being has have had our we us its it
their they this that these those which who while also both each approximately approx about around roughly nearly
almost over under more less than up down higher lower increased increase increases increasing decreased decrease
decreases decreasing rose rise rises risen fell fall falls fallen grew grow grows growing declined decline declines
declining improved improve improvement compared comparison versus vs prior previous same period periods last year
years quarter quarters month months week weeks half fiscal fy ytd reported reporting totaled totaling totalled
totalling total reached amounted ended ending end million billion thousand trillion bn mn mm percent percentage basis
point points record led driven primarily mainly mostly largely partially partly due reflecting reflected reflects
respectively including included includes just only still now then here there will would could should may might can
expect expects expected first second third fourth q1 q2 q3 q4 sequentially sequential consolidated company
company's overall slightly strong strength solid robust another additional further new year-over-year yoy y-o-y
jan january feb february mar march apr april jun june jul july aug august sep sept september oct october nov november
dec december dollars dollar euro euros usd eur
""".split())
SYNONYMS = {"revenue": "sale", "revenu": "sale", "turnover": "sale", "r&d": "research development",
            "organically": "organic", "defence": "defense", "realisation": "realization",
            "utilisation": "utilization"}
PCT_NEUTRAL = ({"growth"}, {"change"}, {"growth", "rate"})


def stem(word):
    if len(word) > 4 and word.endswith("ies"):
        return word[:-3] + "y"
    if len(word) > 3 and word.endswith("s") and not word.endswith(("ss", "us", "is")):
        return word[:-1]
    return word


def norm_words(text):
    t = re.sub(r"\by\s?/\s?y\b|\by-o-y\b", " ", str(text).lower().replace("’", "'"))
    out = []
    for w in re.findall(r"[a-z][a-z0-9&'\-]*", t):
        w = w.strip("'-")
        if not w or w in STOP:
            continue
        w = SYNONYMS.get(w, SYNONYMS.get(stem(w), stem(w)))
        out.extend(x for x in w.split() if x and x not in STOP)
    return out


def label_set(text):
    t = re.sub(r"\([^)]*\)", " ", str(text))
    t = re.sub(r"\b(?:net sales|net revenues?)\b", " sales ", t, flags=re.I)
    return frozenset(norm_words(t))


def mask(text):
    """Blank out period labels, dates, document references and footnote marks, keeping positions."""
    for rx in MASK_RE:
        text = rx.sub(lambda m: " " * len(m.group(0)), text)
    return text


def categories(text, extra_re):
    cats = [k for k in CATEGORY_ORDER if DRIVER_RE[k].search(text)]
    if extra_re is not None and extra_re.search(text) and "S" not in cats:
        cats.append("S")
    return cats


def is_num_cell(cell):
    c = cell.strip()
    return bool(TABLE_NUM_CELL.match(c)) and c not in ("—", "–", "-") and not YEAR_RE.match(c.strip("()*"))


def unit_class(m):
    u = (m.group("unit") or "").lower()
    if u == "%" or u.startswith("percent"):
        return "pp" if "point" in u else "pct"
    if u in ("pp", "ppt", "ppts", "bp", "bps") or u.startswith("basis"):
        return "pp"
    if u in ("x", "times"):
        return "x"
    if m.group("cur") or u in ("million", "billion", "thousand", "trillion", "bn", "mn", "mm", "m", "k"):
        return "amt"
    return "n"


def meaningful(m, cats):
    num = m.group("num").replace(",", "")
    if YEAR_RE.match(num) and not m.group("unit") and not m.group("cur"):
        return False
    if m.group("unit") or m.group("cur") or "," in m.group("num") or "." in num:
        return True
    try:
        value = float(num)
    except ValueError:
        return False
    return value >= 10 or "V" in cats  # small bare integers only as counts ("7 systems")


def phrase_for(masked, start, end, extra_re):
    """Content words that name the quantity at masked[start:end], from before it or else after it."""
    before = SENTENCE_BREAK.split(masked[max(0, start - 90):start])[-1]
    after = re.split(r"\d|[;:•.,(]", masked[end:end + 90])[0]
    for side, raw in (("before", before), ("after", after)):
        cats = categories(raw, extra_re)
        if not cats:
            continue
        words = norm_words(raw)
        words = words[-4:] if side == "before" else words[:4]
        if words:
            return words, cats
    return None, []


def split_cells(line):
    if "\t" in line:
        cells = line.split("\t")
    elif line.count("|") >= 2:
        cells = line.strip().strip("|").split("|")
    else:
        cells = re.split(r"\s{2,}", line.strip())
    return [c.strip() for c in cells if c.strip()]


def units_of(text):
    """Yield (line_no, kind, payload): table rows as cell lists, prose as paragraphs."""
    para, start = [], None
    for i, line in enumerate(text.splitlines() + [""], 1):
        cells = split_cells(line) if line.strip() else []
        nums = [c for c in cells if is_num_cell(c)]
        labels = [c for c in cells if re.search(r"[A-Za-z]{2,}", c) and not TABLE_NUM_CELL.match(c)]
        if len(cells) >= 2 and nums and labels and len(labels) <= 2:
            if para:
                yield start, "prose", " ".join(para)
                para, start = [], None
            yield i, "table_row", cells
            continue
        if not line.strip() or re.match(r"^\s*(?:[•◦▪●■□➢\-–]|\(?[a-z0-9]\)|\d+\.)\s+", line):
            if para:
                yield start, "prose", " ".join(para)
                para, start = [], None
            if line.strip():
                para, start = [line.strip()], i
            continue
        if not para:
            start = i
        para.append(line.strip())


def html_to_text(raw):
    raw = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", " ", raw)
    raw = re.sub(r"\s+", " ", raw)                 # line breaks in the source mean nothing in HTML
    # a <p> or <div> INSIDE a table cell is not a new line: one table row stays one line
    raw = re.sub(r"(?i)(<t[dh]\b[^>]*>)(.*?)(?=</t[dh]\s*>)",
                 lambda m: m.group(1) + re.sub(r"(?i)</?(?:p|div|br|li|h[1-6])\b[^>]*>", " ", m.group(2)), raw)
    raw = re.sub(r"(?i)(</t[dh]\s*>)\s+(?=<t[dh]\b)", r"\1", raw)
    raw = re.sub(r"(?i)</t[dh]\s*>", "\t", raw)
    raw = re.sub(r"(?i)<br\s*/?>|</(?:p|div|tr|li|h[1-6]|table)\s*>", "\n", raw)
    raw = re.sub(r"<[^>]+>", " ", raw)
    raw = html.unescape(raw).replace("\xa0", " ")
    return "\n".join(re.sub(r"[ \f\r\v]+", " ", line).strip(" ") for line in raw.split("\n"))


def json_to_text(obj, out):
    if isinstance(obj, dict):
        for k, v in obj.items():
            if isinstance(v, (str, int, float)) and not isinstance(v, bool):
                out.append(f"{k}\t{v}")
            else:
                json_to_text(v, out)
    elif isinstance(obj, list):
        if obj and all(not isinstance(x, (dict, list)) for x in obj):
            out.append("\t".join(str(x) for x in obj))
        else:
            for x in obj:
                json_to_text(x, out)
    elif isinstance(obj, str):
        out.append(obj)


def doc_text(root, doc):
    for field in ("parsed_path", "cached_path"):
        p = doc.get(field)
        if not p:
            continue
        path = root / p
        suffix = path.suffix.lower()
        if not path.is_file() or suffix not in TEXT_SUFFIXES:
            continue
        raw = path.read_text(encoding="utf-8", errors="ignore")
        if suffix in (".htm", ".html", ".xml"):
            return html_to_text(raw)
        if suffix == ".json":
            try:
                out = []
                json_to_text(json.loads(raw), out)
                return "\n".join(out)
            except ValueError:
                return raw
        if suffix == ".csv":
            return "\n".join("\t".join(r) for r in csv.reader(io.StringIO(raw)))
        return raw
    return None


def period_end(label):
    s = str(label).strip().upper()

    def year(t):
        return int(t) + (2000 if len(t) == 2 else 0)
    for pattern, size in ((r"FY(\d{2}|\d{4})", None), (r"([1-4])Q(\d{2}|\d{4})", 4), (r"Q([1-4])[ -]?(\d{2}|\d{4})", 4),
                          (r"([12])H(\d{2}|\d{4})", 2), (r"H([12])[ -]?(\d{2}|\d{4})", 2),
                          (r"(\d{1,2})M(\d{2}|\d{4})", 12)):
        m = re.fullmatch(pattern, s)
        if m:
            return year(m.group(1)) + 1.0 if size is None else year(m.group(2)) + int(m.group(1)) / size
    m = re.fullmatch(r"(\d{4})-(\d{2})M", s)
    if m:
        return int(m.group(1)) + int(m.group(2)) / 12
    return None


def primary_period(doc):
    """The latest period a document covers; a release, its 10-Q and its call share one primary period."""
    periods = doc.get("periods") or []
    periods = [periods] if isinstance(periods, str) else [p for p in periods if isinstance(p, str)]
    ends = [(period_end(p), p) for p in periods]
    ends = [e for e in ends if e[0] is not None]
    if ends:
        end = max(e[0] for e in ends)
        return end, sorted(p for e, p in ends if e == end)[0]
    return None, f"doc:{doc.get('id')}"


def sentence_of(text, start, end):
    """The sentence holding text[start:end] (bounded by '. ', '; ', or a line break)."""
    lo = max(text.rfind(". ", 0, start), text.rfind("; ", 0, start), text.rfind("\n", 0, start))
    his = [i for i in (text.find(". ", end), text.find("; ", end), text.find("\n", end)) if i != -1]
    return text[lo + 1 if lo != -1 else 0: min(his) if his else len(text)]


def candidates_from_doc(doc, text, extra_re, dropped=None, skip_rows=False):
    # the category decides when it is recorded; the id is a fallback only
    tag = str(doc.get("category") or doc.get("id", ""))
    is_filing = bool(FILING_RE.search(tag))
    if TRANSCRIPT_RE.search(tag) and not is_filing:
        m = QA_RE.search(text)
        if m and m.start() > 500:
            text = text[:m.start()]  # prepared remarks only (cut where questions start)
    for line_no, kind, payload in units_of(text):
        if kind == "table_row":
            if skip_rows:                          # the table store already holds this document's rows
                continue
            label = next((c for c in payload if re.search(r"[A-Za-z]{2,}", c) and not TABLE_NUM_CELL.match(c)), "")
            words = label_set(label)
            nums = [c for c in payload if is_num_cell(c)]
            if not words or not nums or len(label) > 140:
                continue
            cats = categories(label, extra_re)
            if is_filing and not cats and dropped is not None:
                dropped[0] += 1                    # counted and reported: before a workbook exists these
                continue                           # rows would flood the list; the value check lists them all
            yield {"kind": "table_row", "words": sorted(words), "phrase": label, "unit": "",
                   "values": nums[:8], "line": line_no, "snippet": " | ".join(payload)[:240],
                   "categories": cats, "comparative": len(nums) >= 2, "forward": False,
                   "ytd": bool(YTD_RE.search(label))}
            continue
        if BOILER_RE.search(payload):
            continue
        masked = mask(payload)
        for m in QUANTITY_RE.finditer(masked):
            words, cats = phrase_for(masked, m.start(), m.end(), extra_re)
            if not words or not meaningful(m, cats):
                continue
            lo, hi = max(0, m.start() - 140), min(len(payload), m.end() + 100)
            yield {"kind": "quantity", "words": words, "phrase": " ".join(words), "unit": unit_class(m),
                   "values": [m.group(0).strip()], "line": line_no, "snippet": payload[lo:hi].strip()[:260],
                   "categories": cats, "comparative": False,
                   "forward": bool(FORWARD_RE.search(sentence_of(payload, m.start(), m.end()))),
                   "num": (float(m.group("num").replace(",", "")), len(m.group("num").partition(".")[2]),
                           {"pct": "pct", "pp": "pp"}.get(unit_class(m)) or (m.group("unit") or "").lower().strip(), m.group("num")),
                   "ytd": bool(YTD_RE.search(payload[max(0, m.start() - 120):m.end() + 40]))}


def model_labels(workbook, register):
    """{reference: frozenset(words)} for every mapped workbook row and every register name/alias."""
    labels, workbook_sha = {}, None
    if workbook:
        import openpyxl
        workbook = Path(workbook)
        workbook_sha = hashlib.sha256(workbook.read_bytes()).hexdigest()
        wb = openpyxl.load_workbook(workbook, read_only=True, data_only=False)
        rowmap = collections.defaultdict(dict)
        if ROW_MAP_SHEET in wb.sheetnames:
            for rec in list(wb[ROW_MAP_SHEET].iter_rows(values_only=True))[1:]:
                if rec and len(rec) >= 3 and rec[0] is not None and rec[2] is not None:
                    rowmap[rec[0]][int(rec[2])] = rec[1]
        from grid_audit import full_labels
        full = full_labels(wb)                     # the label as the model holds it, not the shortened one on the sheet
        for ws in wb.worksheets:
            if ws.title.startswith("_"):
                continue
            mapped = rowmap.get(ws.title)
            if rowmap and not mapped and ws.title not in NOT_GRID:
                # a table sheet with its own columns (purchase price allocations, note terms): a decision may name a row
                # of it that holds a figure; the rows never match by name (the word set below cannot occur in a document)
                for row in ws.iter_rows(values_only=True):
                    if not any(isinstance(v, (int, float)) and not isinstance(v, bool) or isinstance(v, str) and v.startswith("=") for v in row):
                        continue                   # a title, a heading or a sentence is no home for a figure
                    for v in row[:2]:
                        if isinstance(v, str) and v.strip() and not v.startswith("="):
                            labels[f"{ws.title}:{v.strip()}"] = frozenset({"\0table sheet row"})
                continue
            for i, row in enumerate(ws.iter_rows(min_col=1, max_col=1, values_only=True), 1):
                if rowmap and not (mapped and i in mapped):
                    continue
                v = full.get((ws.title, i)) or (row[0] if row else None)
                if not isinstance(v, str) or not v.strip() or v.startswith("="):
                    continue
                words = label_set(v)
                if not words:
                    continue
                labels[f"{ws.title}:{v.strip()}"] = words
                if mapped and i in mapped:
                    labels[f"{ws.title}:{mapped[i]}"] = words
        wb.close()
    for m in (register or {}).get("metrics", []):
        for name in [m.get("name")] + list(m.get("aliases") or []):
            if name and label_set(name):
                labels[f"register:{m.get('metric_id')}:{name}"] = label_set(name)
    return labels, workbook_sha


def match(words, unit, index):
    s = frozenset(words)
    if not s:
        return None
    options = [s] + ([s | extra for extra in PCT_NEUTRAL] if unit in ("pct", "pp") else [])
    for opt in options:
        if opt in index:
            return index[opt][0]
    return None


def suggest(words, labels, limit=3):
    s = set(words)
    scored = []
    for ref, ls in labels.items():
        if ref.startswith("register:") or not (s & ls):
            continue
        j = len(s & ls) / len(s | ls)
        if j >= 0.34:
            scored.append((-j, ref))
    return [ref for _, ref in sorted(scored)[:limit]]


def load_keywords(root, cli, register):
    kws = [k.strip() for k in (cli or "").split(",") if k.strip()]
    path = root / "raw" / "inventory_keywords.json"
    if path.is_file():
        kws += [str(k).strip() for k in json.loads(path.read_text(encoding="utf-8")).get("keywords", [])
                if str(k).strip()]
    for m in (register or {}).get("metrics", []):
        seg = m.get("segment")
        if isinstance(seg, str) and seg.strip() and seg.strip().lower() not in ("company-level", "company", "total"):
            kws.append(seg.strip())
    kws = sorted({k for k in kws if len(k) >= 2}, key=len, reverse=True)
    return kws, (re.compile(r"\b(?:" + "|".join(re.escape(k) for k in kws) + r")\b", re.I) if kws else None)


def home_rows(d, labels):
    """(rows named, rows that do not exist) for an exclusion that says the item is held elsewhere."""
    named = d.get("home") or d.get("row") or []
    named = [named] if isinstance(named, str) else [x for x in named if isinstance(x, str)]
    return named, [x for x in named if x not in labels]


def by_analyst(d, root):
    """True when the analyst made this decision and his words stand in raw/decisions.md."""
    from schedules import analyst_said
    return str(d.get("by", "")).strip().lower().startswith(("analyst", "chenyu", "user")) and analyst_said(root, d.get("answer"))


def is_series(values):
    """New numbers in three or more periods: a series, not one event. values: [(period, number, ...)]."""
    seen = {(v[0], round(abs(v[1]), 6)) for v in values if v[1]}
    return len({p for p, _ in seen}) >= 3 and len({x for _, x in seen}) >= 3


def read_decisions(path, groups, labels, register, root=None):
    """({key: decision}, invalid, stale, homeless). Homeless: a decision that does not count, with the reason
    (held elsewhere without a row; not core without the analyst's answer); the item stays unresolved."""
    decisions, invalid, stale, homeless = {}, [], [], {}
    if not path.exists():
        return decisions, invalid, stale, homeless
    ids = {m.get("metric_id") for m in (register or {}).get("metrics", [])}
    for i, d in enumerate(json.loads(path.read_text(encoding="utf-8")).get("decisions", [])):
        where = f"decision {i}"
        keys = d.get("keys") or ([d["key"]] if d.get("key") else [])
        kind = d.get("decision")
        if not keys or not isinstance(keys, list):
            invalid.append(f"{where}: needs 'keys'")
            continue
        if not str(d.get("by", "")).strip():
            invalid.append(f"{where}: needs 'by' (the reviewer)")
            continue
        if kind == "in_model":
            row = str(d.get("row", ""))
            if not row or (labels and row not in labels):
                invalid.append(f"{where}: row {row!r} is not a model row (use '<Sheet>:<row label>' or "
                               "'<Sheet>:<row_id>' as listed in the workbook)")
                continue
        elif kind == "admitted":
            if d.get("metric_id") not in ids:
                invalid.append(f"{where}: metric_id {d.get('metric_id')!r} is not in raw/metric_register.json")
                continue
        elif kind == "excluded":
            if d.get("reason_code") not in REASON_CODES or len(str(d.get("note", "")).strip()) < 15:
                invalid.append(f"{where}: 'excluded' needs reason_code in {sorted(REASON_CODES)} and a note "
                               "of at least 15 characters giving the evidence")
                continue
            if d["reason_code"] in ANALYST_CODES and not by_analyst(d, root or Path(path).resolve().parents[1]):
                for k in keys:
                    homeless[k] = "'%s' is the analyst's decision, and his answer is not in raw/decisions.md" % d["reason_code"]
                continue
            if labels and d["reason_code"] in HOME_CODES:
                named, missing = home_rows(d, labels)
                if not named or missing:
                    for k in keys:
                        homeless[k] = ("no home row named" if not named else "home row not in the workbook: " + ", ".join(missing))
                    continue
        else:
            invalid.append(f"{where}: decision must be in_model, admitted or excluded")
            continue
        for k in keys:
            if str(k).startswith("REQ:"):          # an item of required_items.py, checked there
                continue
            if k not in groups:
                stale.append(f"{where}: key {k} is no longer found in the documents")
                continue
            if k in decisions and decisions[k] is not d:
                invalid.append(f"{where}: key {k} already has a decision")
            decisions[k] = d
    return decisions, invalid, stale, homeless


def check_admission(root, labels, register):
    """Entries of raw/kpi_admission.json excluded because another schedule holds them, with no such row."""
    path = root / "raw" / "kpi_admission.json"
    if not path.is_file() or not labels:
        return []
    ids = {m.get("metric_id") for m in (register or {}).get("metrics", [])}
    out = []
    for e in json.loads(path.read_text(encoding="utf-8")).get("excluded", []):
        code, _, target = str(e.get("reason_code", "")).partition(":")
        if code not in ADMISSION_HOME or (code == "duplicate_of" and target in ids):
            continue
        homes = e.get("homes") if isinstance(e.get("homes"), dict) else {}
        keys = e.get("source_keys") or [e.get("caption", "")]
        lost = [k for k in keys if homes.get(k) not in labels]
        if lost:
            out.append({"key": "A" + hashlib.sha1("|".join(sorted(map(str, keys))).encode()).hexdigest()[:11],
                        "caption": e.get("caption", ""), "reason_code": code, "without_home": lost})
    return out


def model_values(args):
    """Evaluated values of every model row: from model_values.json, or computed from model.json."""
    if args.values and Path(args.values).is_file():
        return json.loads(Path(args.values).read_text(encoding="utf-8"))
    if args.model and Path(args.model).is_file():
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        from model_values import export
        return export(args.model)
    return None


UNIT_SCALE = {"million": 1.0, "mm": 1.0, "mn": 1.0, "m": 1.0, "billion": 1e3, "bn": 1e3, "thousand": 1e-3, "k": 1e-3,
              "trillion": 1e6}


def sentence_cover(vals, index, words=()):
    """The model row that holds the numbers a sentence repeats: two periods in one row, or one number
    with five digits. A row that shares no word with the sentence needs more digits. vals: [(period, value, decimals, unit, text)]."""
    import table_check
    found, strong = collections.Counter(), collections.Counter()
    on = {}
    for p, v, d, unit, text in vals:
        if v and index.on_grid(p):
            on.setdefault((p, text), (v, d, unit))
    seen = collections.defaultdict(set)
    for (p, text), (v, d, unit) in on.items():
        pct = unit in ("pct", "pp")
        scaled = v * UNIT_SCALE.get(unit, 1.0)
        dec = max(d - (3 if unit in ("billion", "bn", "trillion") else 0), -3) if unit in UNIT_SCALE else d
        for i in table_check.exact_rows(index, scaled, dec, p, pct):
            seen[i].add(p)
            strong[i] += min(table_check.digits(text), 5)
    words, periods = set(words), {p for p, _ in on}
    for i, ps in seen.items():
        related, n = bool(words & index.rows[i]["words"]), len(ps)
        if (n >= 2 and n * 2 >= len(periods) and (related or strong[i] >= 9)) or (related and strong[i] >= 5):
            found[i] = n
    return max(found, key=lambda i: (found[i], strong[i])) if found else None


def run(args):
    root = Path(args.workspace)
    plan = json.loads((root / "raw" / "document_plan.json").read_text(encoding="utf-8"))
    reg_path = root / "raw" / "metric_register.json"
    register = json.loads(reg_path.read_text(encoding="utf-8")) if reg_path.exists() else None
    keywords, extra_re = load_keywords(root, args.keywords, register)
    values = model_values(args)
    compared, store = None, {}
    if values:
        import table_check
        import table_store
        table_store.build(root)
        store = json.loads((root / "raw" / "tables" / "index.json").read_text(encoding="utf-8"))["documents"]
        compared = table_check.compare(root, values, label_set, norm_words)
    groups, docs_read, without_text, exempt, latest, dropped = {}, 0, [], [], None, [0]
    prose = []
    for doc in plan.get("documents", []):
        if doc.get("status") != "reviewed":
            continue
        text = doc_text(root, doc)
        rows_known = bool((store.get(doc.get("id")) or {}).get("rows"))
        if text is None and not rows_known:
            # a document without text is exempt only with a recorded reason;
            # data workbooks (XLSX, IR data files) are converted to text first
            if len(str(doc.get("no_text_reason", "")).strip()) >= 15:
                exempt.append(doc.get("id"))
            else:
                without_text.append(doc.get("id"))
            continue
        docs_read += 1
        end, period = primary_period(doc)
        if end is not None and (latest is None or end > latest[0]):
            latest = (end, period)
        tag = str(doc.get("category") or doc.get("id", ""))
        if compared and text and (FILING_RE.search(tag) or not TRANSCRIPT_RE.search(tag)):
            prose.append((doc, period, text))
        for c in candidates_from_doc(doc, text or "", extra_re, dropped, skip_rows=rows_known):
            ident = ("row:" if c["kind"] == "table_row" else "q:") + " ".join(sorted(c["words"])) + \
                ("" if c["kind"] == "table_row" else "|" + c["unit"])
            key = hashlib.sha1(ident.encode()).hexdigest()[:12]
            g = groups.setdefault(key, {"key": key, "kind": c["kind"], "words": c["words"], "unit": c["unit"],
                                        "phrase": c["phrase"], "categories": set(), "periods": {},
                                        "docs": set(), "comparative": False, "forward": 0, "count": 0,
                                        "ytd": False, "occurrences": [], "vals": [], "refs": set()})
            g["categories"].update(c["categories"])
            g["periods"][period] = end
            g["docs"].add(doc.get("id"))
            g["comparative"] |= c["comparative"]
            g["ytd"] |= c["ytd"]
            g["forward"] += 1 if c["forward"] else 0
            g["count"] += 1
            if c.get("num") is not None:
                g["vals"].append((period, *c["num"]))
                g["refs"].add((doc.get("id"), c["num"][3]))
            if len(g["occurrences"]) < 6 and not any(o["doc_id"] == doc.get("id") for o in g["occurrences"]):
                g["occurrences"].append({"doc_id": doc.get("id"), "period": period, "line": c["line"],
                                         "values": c["values"], "text": c["snippet"]})
    labels, workbook_sha = model_labels(args.workbook, register)
    index = collections.defaultdict(list)
    for ref, words in labels.items():
        index[words].append(ref)
    dec_path = Path(args.decisions) if args.decisions else root / "raw" / "candidate_decisions.json"
    tables = compared["groups"] if compared else {}
    legacy = {}                                    # decisions made on a row name before the value check existed
    for g in tables.values():
        legacy.setdefault(hashlib.sha1(("row:" + " ".join(sorted(g["words"]))).encode()).hexdigest()[:12], []).append(g["key"])
    sentences = {g["key"]: g for g in repeated_sentences(prose)} if compared else {}
    known = set(groups) | set(tables) | set(sentences) | {g["family"] for g in tables.values()} | set(legacy)
    decisions, invalid, stale, homeless = read_decisions(dec_path, known, labels, register, root)
    import schedules
    by_schedule = schedules.decision_of_tables(root)
    if compared:   # a row the model now holds needs no decision any more: not an error, not stale
        stale = [x for x in stale if not re.search(r"key (?:[RTSP][0-9a-f]{11}|[0-9a-f]{12}) ", x)]
    rows, counts, unconfirmed = [], collections.Counter(), []
    model_index = compared["index"] if compared else None
    in_sentence = set()
    for g in sentences.values():
        gaps, held = sentence_gaps(g, model_index)
        ordered = sorted(g["periods"], key=lambda p: (period_end(p) is None, period_end(p) or 0))
        d = decisions.get(g["key"])
        if d and d.get("reason_code") == "one_off" and not by_analyst(d, root) and is_series(
                [(p, n[0]) for p in ordered for n in g["periods"][p][2]]):
            homeless[g["key"]], d = SERIES, None
        last = g["periods"][ordered[-1]]
        guidance = sum(bool(FORWARD_RE.search(v[1])) for v in g["periods"].values()) * 2 > len(ordered)
        status = d["decision"] if d else "guidance" if guidance else "matched" if not gaps else "unresolved"
        if status in ("unresolved", "excluded", "in_model", "admitted"):
            in_sentence.update((v[0], n[3]) for v in g["periods"].values() for n in v[2])
        counts[status] += 1
        rows.append({"key": g["key"], "kind": "sentence", "status": status, "phrase": last[1][:300], "unit": "",
                     "categories": categories(last[1], extra_re), "periods": ordered, "documents": sorted(g["docs"]),
                     "ytd": False, "matched_row": model_index.rows[held]["token"] if held is not None else None,
                     "name_only": None, "homeless": homeless.get(g["key"]), "suggested_rows": [], "decision": d,
                     "open_numbers": gaps,
                     "_vals": [(p, n[0], n[1], "pct" if n[2] == "pct" else "", n[3], None) for p in ordered
                               for j, n in enumerate(g["periods"][p][2]) if j in gaps or not gaps],
                     "occurrences": [{"doc_id": g["periods"][p][0], "period": p, "line": "", "text": "",
                                      "values": [n[3] for n in g["periods"][p][2]]} for p in ordered]})
    for g in groups.values():
        recurring = len(g["periods"]) >= args.min_periods or (g["kind"] == "table_row" and g["comparative"])
        guidance = g["kind"] == "quantity" and g["forward"] * 2 > g["count"]
        matched = match(g["words"], g["unit"], index)
        name_only = None
        if model_index is not None and g["kind"] == "quantity":
            held = sentence_cover(g["vals"], model_index, g["words"])
            if held is not None:
                matched = model_index.rows[held]["sheet"] + ":" + model_index.rows[held]["token"].split(":", 1)[1]
            elif matched:                          # the name fits, the value does not
                name_only, matched = matched, None
        d = decisions.get(g["key"])
        if d and d["decision"] == "in_model" and d.get("row") and model_index is not None and recurring \
                and not row_holds(d["row"], g["vals"], model_index):
            unconfirmed.append({"key": g["key"], "row": d["row"], "label": g["phrase"][:80], "table": "sentence"})
        if d:
            status = d["decision"]
        elif not recurring:
            status = "single_period"
        elif guidance:
            status = "guidance"
        elif matched:
            status = "matched"
        elif g["kind"] == "quantity" and g["refs"] and len(g["refs"] & in_sentence) >= 0.6 * len(g["refs"]):
            status = "in_sentence"                 # the repeated sentence that holds it is listed instead
        else:
            status = "unresolved"
        counts[status] += 1
        ordered = sorted(g["periods"].items(), key=lambda kv: (kv[1] is None, kv[1] or 0))
        rows.append({"key": g["key"], "kind": g["kind"], "status": status, "phrase": g["phrase"],
                     "unit": g["unit"], "categories": [c for c in CATEGORY_ORDER if c in g["categories"]],
                     "periods": [p for p, _ in ordered], "documents": sorted(g["docs"]), "ytd": g["ytd"],
                     "matched_row": matched, "name_only": name_only, "homeless": homeless.get(g["key"]),
                     "suggested_rows": [] if matched else suggest(g["words"], labels),
                     "decision": d, "occurrences": g["occurrences"], "_vals": g["vals"]})
    for g in tables.values():
        import table_check
        old = hashlib.sha1(("row:" + " ".join(sorted(g["words"]))).encode()).hexdigest()[:12]
        d = decisions.get(g["key"]) or decisions.get(g["family"])
        if d is None and decisions.get(old) and decisions[old]["decision"] != "in_model":
            d = decisions[old]                     # "in_model" on a bare name does not cover another table
        if d and d.get("reason_code") == "one_off" and not by_analyst(d, root) and is_series(g["all"]):
            homeless[g["key"]], d = SERIES, None
        if d is None and g["key"] not in homeless:
            whole = [by_schedule.get(t) for t in g["tables"]]
            if whole and all(x and x[1] and x[1]["decision"] == "out" for x in whole):
                key, s = whole[0]
                d = {"decision": "excluded", "reason_code": s["reason_code"], "note": s.get("note") or s.get("answer") or "",
                     "by": s["by"], "schedule": key}
        if d:
            status = d["decision"]
            if status == "in_model":
                unconfirmed.append({"key": g["key"], "row": d.get("row"), "label": g["label"], "table": g["title"][:80]})
        elif g["auto"]:
            status = "auto_excluded"
        elif not table_check.recurring(g, args.min_periods):
            status = "single_period"
        else:
            status = "unresolved"
        counts[status] += 1
        ends = sorted(g["periods"], key=lambda p: (period_end(p[3:] if p.startswith("TTM") else p) or 0))
        rows.append({"key": g["key"], "kind": "table_row", "status": status, "phrase": g["label"], "unit": "",
                     "categories": categories(g["label"] + " " + g["ctx"], extra_re), "periods": ends,
                     "documents": sorted(g["docs"]), "ytd": g["kinds"] == {"ytd"}, "trailing": "ttm" in g["kinds"],
                     "matched_row": None, "name_only": None,
                     "homeless": homeless.get(g["key"]) or homeless.get(g["family"]) or homeless.get(old),
                     "suggested_rows": suggest(g["words"], labels), "decision": d, "auto": g["auto"],
                     "table_key": g["family"], "partly": g.get("row") and f"{g['row']} holds the row; {g['kind']} not held", "_vals": g["all"], "table": g["title"], "sub_heading": g["ctx"],
                     "occurrences": [{"doc_id": e["doc_id"], "period": e["period"], "line": f"t{e['table']} r{e['row']}",
                                      "values": e["values"], "text": g["label"][:80] + " | " + " | ".join(e["values"])}
                                     for e in g["examples"]]})
    admission = [a for a in check_admission(root, labels, register) if a["key"] not in decisions]
    unresolved = counts["unresolved"] + len(admission)
    unreadable = sorted(i for i, e in store.items() if e.get("readability") == "unreadable") if compared else []
    if invalid:
        status, code = "fail", 1
    elif docs_read == 0 or without_text or unresolved or unreadable:
        status, code = "blocked", 3
    else:
        status, code = "pass", 0
    notes = []
    if docs_read == 0:
        notes.append("no reviewed document has readable text: cache each document with --parsed <text file>"
                     if not exempt else "every reviewed document is exempt from text scanning; nothing was scanned")
    if without_text:
        notes.append("reviewed documents without readable text: cache a parsed text file, or give the plan "
                     "document a no_text_reason (for example a scanned image with no text layer)")
    if unreadable:
        notes.append("documents in which no table row was found: give the plan document `image_pages` (an agent then "
                     "reads those pages) or a `no_table_reason`: " + ", ".join(unreadable[:12]))
    if not compared:
        notes.append(f"values not compared (no --model or --values); {dropped[0]} filing table rows without a driver "
                     "word were not listed: run again with the workbook's model.json")
    dec_sha = hashlib.sha256(dec_path.read_bytes()).hexdigest() if dec_path.exists() else None
    fam = {r["table_key"] for r in rows if r.get("table_key") and r["status"] == "unresolved"}
    result = {"status": status, "workbook_sha256": workbook_sha, "decisions_sha256": dec_sha,
              "documents_read": docs_read, "documents_without_text": without_text,
              "documents_exempt_no_text": exempt, "documents_unreadable": unreadable, "keywords": keywords,
              "values_compared": bool(compared), "table_rows": compared["stats"] if compared else None,
              "filing_rows_not_listed": dropped[0],
              "candidate_groups": len(rows), "by_status": dict(sorted(counts.items())), "unresolved": unresolved,
              "unresolved_tables": len(fam), "exclusions_without_home": len(homeless) + len(admission),
              "admission_without_home": admission,
              "fillable_blanks": compared["fillable"] if compared else [],
              "value_differs": compared["differs"] if compared else [], "in_model_unconfirmed": unconfirmed,
              "invalid_decisions": invalid, "stale_decisions": stale, "notes": notes}
    rows.sort(key=lambda r: (r["status"] != "unresolved", r["categories"][:1], r["phrase"]))
    out = Path(args.out) if args.out else root / "raw" / "disclosure_inventory.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    listed = [{k: v for k, v in r.items() if k != "_vals"} for r in rows]
    out.write_text(json.dumps({**result, "candidates": listed}, indent=1, ensure_ascii=False), encoding="utf-8")
    write_worklist(Path(args.worklist) if args.worklist else root / "raw" / "candidate_worklist.md",
                   result, rows, latest)
    write_exclusions(root / "raw" / "exclusions_for_analyst.md", rows)
    return result, code


SERIES = "said to be one event, but the company prints new numbers for it in three or more periods"
REPEAT_SPLIT = re.compile(r"(?<=[a-z0-9%)”\"][.;])\s+(?=[A-Z(“\"])")
REPEAT_SKIP = re.compile(r"\b(?:asu|asc|sfas|no\.|section|act of|commission file|telephone|zip code|incorporated (?:herein )?by reference|"
                         r"eastern time|conference id|phoning|dial(?:ing)?|toll[- ]free|hypothetical|months ended [^.]{0,60}\b(?:in millions|months ended)|"
                         r"excluded elements|syndication agents?|house bill|exhibit|indenture|dated as of|par value|useful lives|vest(?:s|ed|ing)?|aggregate market value|check mark)\b", re.I)


def repeated_sentences(docs):
    """Sentences a company prints again and again with new numbers, whatever they are about ("at year-end the
    Company had 361 employees represented by unions"). docs: [(doc, period, text)]. A sentence counts when three
    periods print it and its numbers move. This finds disclosures that no word list foresees."""
    groups, by_edge = {}, {}
    for doc, period, text in docs:
        for _, kind, payload in units_of(text):
            if kind == "table_row" or not re.search(r"\d", payload):
                continue
            for sent in REPEAT_SPLIT.split(re.sub(r"\s+", " ", payload)):
                if not 40 <= len(sent) <= 700 or BOILER_RE.search(sent) or REPEAT_SKIP.search(sent):
                    continue
                masked = mask(sent)
                nums = [m for m in QUANTITY_RE.finditer(masked) if not (YEAR_RE.match(m.group("num")) and not m.group("unit"))]
                words = [w for w in re.findall(r"[a-z][a-z&'-]+", masked.lower()) if w not in STOP]
                if not nums or len(nums) > 12 or len(words) < 4:
                    continue
                edges = [("a",) + tuple(words[:3]), ("z",) + tuple(words[-3:])]
                have, key = set(words), None
                for e in edges:
                    for k in by_edge.get(e, ()):
                        w = groups[k]["words"]
                        if len(w & have) >= 0.7 * len(w | have) and period not in groups[k]["periods"]:
                            key = k
                            break
                        if len(w & have) >= 0.9 * len(w | have):
                            key = k
                            break
                    if key:
                        break
                if key is None:
                    key = "S" + hashlib.sha1(" ".join(words).encode()).hexdigest()[:11]
                    groups.setdefault(key, {"key": key, "words": have, "periods": {}, "docs": set()})
                for e in edges:
                    by_edge.setdefault(e, [])
                    if key not in by_edge[e]:
                        by_edge[e].append(key)
                g = groups[key]
                g["docs"].add(doc.get("id"))
                g["periods"].setdefault(period, (doc.get("id"), sent, [
                    (float(m.group("num").replace(",", "")), len(m.group("num").partition(".")[2]),
                     {"pct": "pct", "pp": "pp"}.get(unit_class(m)) or (m.group("unit") or "").lower().strip(), m.group("num"))
                    for m in nums]))
    out = []
    for g in groups.values():
        if len(g["periods"]) < 3 or len({tuple(n[3] for n in v[2]) for v in g["periods"].values()}) < 2:
            continue
        out.append(g)
    return out


def _shifted(period, years):
    m = re.match(r"^(FY)((?:19|20)\d\d)$", period) or re.match(r"^([1-4]Q|[69]M|TTM[1-4]Q)(\d\d)$", period)
    if not m:
        return []
    if m.group(1) == "FY":
        return ["FY%d" % (int(m.group(2)) - years)]
    yy = "%02d" % ((int(m.group(2)) - years) % 100)
    out, q = [m.group(1) + yy], re.match(r"^([23])Q$", m.group(1))
    if q:
        out.append({"2": "6M", "3": "9M"}[q.group(1)] + yy)
    return out


def sentence_gaps(g, index):
    """For each number position of a repeated sentence: is it held by one model row through time?
    Returns (positions no row holds, row of the first held position). The number may be the
    period's own or a comparative of one or two years earlier."""
    import table_check
    size = collections.Counter(len(v[2]) for v in g["periods"].values()).most_common(1)[0][0]
    open_, home = [], None
    words = set(norm_words(" ".join(sorted(g["words"]))))
    for j in range(size):
        seen, strong, tried = collections.defaultdict(set), collections.Counter(), 0
        for p, (_, _, nums) in g["periods"].items():
            if len(nums) <= j or not (index.on_grid(p) or index.on_grid((_shifted(p, 1) or [None])[0])):
                continue
            tried += 1
            v, d, unit, text = nums[j]
            pct = unit in ("pct", "pp")
            value = v * UNIT_SCALE.get(unit, 1.0)
            dec = d - (3 if unit in ("billion", "bn", "trillion") else 0) if unit in UNIT_SCALE else d
            for years in (0, 1, 2):
                for q in _shifted(p, years):
                    for i in table_check.exact_rows(index, value, dec, q, pct) if value else ():
                        seen[(i, years)].add(p)
                        strong[(i, years)] += min(table_check.digits(text), 5)
        if not tried:
            continue
        good = [k for k, ps in seen.items()
                if len(ps) >= max(1 if strong[k] >= 5 else 2, tried / 2.0)
                and (words & index.rows[k[0]]["words"] or strong[k] >= 9)]
        if good:
            home = max(good, key=lambda k: strong[k])[0] if home is None else home
        else:
            open_.append(j)
    return open_, home


def row_holds(token, vals, index):
    """Does the row a decision names hold any number of the sentence, in its period?"""
    import table_check
    key = str(token).split(":", 1)[-1]
    rows = {i for i, r in enumerate(index.rows) if r["token"].split(":", 1)[-1] == key}
    tried = False
    for p, v, d, unit, _ in vals:
        if v and index.on_grid(p):
            tried = True
            value = v * UNIT_SCALE.get(unit, 1.0)
            dec = d - (3 if unit in ("billion", "bn", "trillion") else 0) if unit in UNIT_SCALE else d
            if any(rows & table_check.exact_rows(index, value, dec, q, unit in ("pct", "pp"))
                   for years in (0, 1) for q in _shifted(p, years)):
                return True
    return not tried or not rows


def write_exclusions(path, rows):
    """What was left out although it recurs, and the close calls that are in: one list for the analyst."""
    import schedules
    out = [r for r in rows if r["status"] == "excluded" and not r["decision"].get("schedule") and len(r["periods"]) >= 3
           and r["decision"].get("reason_code") not in HOME_CODES]
    lines = ["# For the analyst: what is not in the model, and the close calls that are", "",
             "The company prints each of these in two or more periods. Tell Claude what to add and what to remove. "
             "Nothing here blocks the build.", ""] + schedules.analyst_lines(Path(path).resolve().parents[1])
    lines += ["## Single items left out (printed in three or more periods)", "",
              "| Item | Table | Periods | Why it was left out | Decided by |", "|---|---|---|---|---|"]
    for r in sorted(out, key=lambda r: (-len(r["periods"]), r["phrase"])):
        lines.append("| %s | %s | %s–%s (%d) | %s: %s | %s |" % (
            r["phrase"][:70].replace("|", "/"), str(r.get("table") or "sentence")[:60].replace("|", "/"), r["periods"][0],
            r["periods"][-1], len(r["periods"]), r["decision"].get("reason_code"),
            str(r["decision"].get("note", ""))[:140].replace("|", "/").replace("\n", " "), r["decision"].get("by", "")))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _span(periods):
    return f"{periods[0]}–{periods[-1]} ({len(periods)})" if len(periods) > 1 else (periods[0] if periods else "")


def _item_line(r):
    """One quantity quoted in sentences: key, words, span, the latest place that prints it."""
    o = r["occurrences"][0] if r["occurrences"] else {"doc_id": "", "line": "", "text": ""}
    unit = f" [{r['unit']}]" if r["unit"] else ""
    return (f"- `{r['key']}`{unit}{' ytd' if r['ytd'] else ''} **{r['phrase'][:80]}** {_span(r['periods'])}"
            + (f"; near {r['suggested_rows'][0]}" if r["suggested_rows"] else "")
            + (f"; same name as {r['name_only']} but not its value" if r.get("name_only") else "")
            + (f"; DECISION NOT ACCEPTED ({r['homeless']})" if r.get("homeless") else "")
            + f" — {o['doc_id']}: {o['text'][:130]}")


def _sentence_lines(rows):
    out = []
    for r in sorted(rows, key=lambda r: (-len(r["periods"]), r["phrase"])):
        trail = "; ".join(f"{o['period']}: {', '.join(o['values'][:4])}" for o in r["occurrences"][-3:])
        out.append(f"- `{r['key']}` {_span(r['periods'])} {r['phrase'][:170]} [{trail}]"
                   + (f" DECISION NOT ACCEPTED ({r['homeless']})" if r.get("homeless") else ""))
    return out


def _table_lines(rows):
    """Unresolved table rows by table: one heading per table, the rows run on behind it."""
    fam = collections.defaultdict(list)
    for r in rows:
        fam[r["table_key"]].append(r)
    lines = []
    for key, rs in sorted(fam.items(), key=lambda kv: (-max(len(r["documents"]) for r in kv[1]), kv[0])):
        docs = sorted({d for r in rs for d in r["documents"]})
        o = rs[0]["occurrences"][0] if rs[0]["occurrences"] else {"doc_id": "", "line": ""}
        lines.append(f"### `{key}` {rs[0]['table'][:120] or '(no title)'} — {len(rs)} rows, {len(docs)} documents, "
                     f"for example {o['doc_id']} {o['line'].split(' ')[0]}")
        sub = None
        for r in sorted(rs, key=lambda r: (r["sub_heading"][:40], -len(r["documents"]), r["phrase"])):
            if r["sub_heading"][:40] != sub:
                sub = r["sub_heading"][:40]
                if sub:
                    lines.append(f"  _{sub}_")
            lines.append(f"- `{r['key']}` {r['phrase'][:70]} {_span(r['periods'])}"
                         + (f"; {r['partly']}" if r.get("partly") else "; trailing twelve months" if r.get("trailing") else "")
                         + (f"; DECISION NOT ACCEPTED ({r['homeless']})" if r.get("homeless") else ""))
        lines.append("")
    return lines


def write_worklist(path, result, rows, latest):
    """The open items only. Everything else (matched, excluded, single period) is in the JSON."""
    lines = ["# Disclosure inventory worklist", "",
             f"Status {result['status']}. Documents read {result['documents_read']}. "
             f"Open items {result['unresolved']}. Counts by status: {result['by_status']}.", ""]
    if result["documents_exempt_no_text"]:
        lines += ["Not scanned (no text, with a recorded reason or a data category): "
                  + ", ".join(map(str, result["documents_exempt_no_text"])), ""]
    if result["documents_without_text"]:
        lines += ["Reviewed documents without readable text (cache --parsed text, or record no_text_reason): "
                  + ", ".join(map(str, result["documents_without_text"])), ""]
    if result["documents_unreadable"]:
        lines += ["## Documents in which no table was found (pictures, or lost tables)", "",
                  ", ".join(result["documents_unreadable"]), ""]
    if result["invalid_decisions"]:
        lines += ["## Invalid decisions", ""] + [f"- {x}" for x in result["invalid_decisions"]] + [""]
    lines += ["Decide each key in raw/candidate_decisions.json: add the metric (register entry, observations, layout row, "
              "'admitted'); name the row that already holds it ('in_model'); or exclude it with a reason_code and a note. "
              "Reason codes duplicate, statement_line and other_schedule need `home`, the row that holds it. A T key "
              "decides a whole table, an R key one row. Read the numbers with `table_store.py show`; do not open the "
              "document. `ytd` means year-to-date figures: keep a YTD-as-filed row and derive the quarters.", ""]
    unresolved = [r for r in rows if r["status"] == "unresolved"]
    if result["fillable_blanks"]:
        lines += [f"## Blank model cells for which a document prints a number ({len(result['fillable_blanks'])})", ""]
        lines += [f"- {x['row']} {x['label'][:60]} {x['period']}: " + "; ".join(f"{v['value']} ({v['doc_id']})" for v in x["printed"][:2])
                  for x in result["fillable_blanks"]] + [""]
    if result["value_differs"]:
        lines += [f"## Model values no document prints for that row name and period ({len(result['value_differs'])}): check each once", ""]
        lines += [f"- {x['row']} {x['label'][:60]} {x['period']}: model {x['model']:.6g}; printed "
                  + "; ".join(f"{v['value']} ({v['doc_id']})" for v in x["printed"][:2]) for x in result["value_differs"]] + [""]
    if result["admission_without_home"]:
        lines += [f"## Excluded at admission as held by another schedule, but no row holds them ({len(result['admission_without_home'])})", ""]
        lines += [f"- `{a['key']}` {a['caption'][:90]} ({a['reason_code']}): " + ", ".join(map(str, a["without_home"][:14]))
                  for a in result["admission_without_home"]] + [""]
    if result["in_model_unconfirmed"]:
        lines += [f"## Decisions that name a row which does not hold the printed number ({len(result['in_model_unconfirmed'])}): correct the decision or add the row", ""]
        lines += [f"- `{u['key']}` {u['label']} -> {u['row']}" for u in result["in_model_unconfirmed"]] + [""]
    tabled = [r for r in unresolved if r.get("table_key")]
    if tabled:
        lines += [f"## Printed table rows that no model row holds ({len(tabled)} rows, {result['unresolved_tables']} tables)", ""] \
            + _table_lines(tabled)
    prose = [r for r in unresolved if r["kind"] == "sentence"]
    if prose:
        lines += [f"## Sentences printed in three or more periods with new numbers ({len(prose)})", "",
                  "The bracket shows the numbers of the last three periods.", ""] + _sentence_lines(prose) + [""]
    rest = [r for r in unresolved if not r.get("table_key") and r["kind"] != "sentence"]
    for cat in CATEGORY_ORDER:
        items = [r for r in rest if r["categories"][:1] == [cat]]
        if items:
            lines += [f"## {CATEGORY_NAMES[cat]} ({len(items)})", ""] + [_item_line(r) for r in items] + [""]
    other = [r for r in rest if not r["categories"]]
    if other:
        lines += [f"## Other rows with comparatives ({len(other)})", ""] + [_item_line(r) for r in other] + [""]
    if latest:
        new = [r for r in rows if r["status"] == "single_period" and r["periods"] == [latest[1]]
               and r["kind"] == "quantity" and r["categories"]]
        if new:
            lines += [f"## First seen in the latest period {latest[1]} (not blocking: check for a new series)", ""]
            lines += [f"- `{r['key']}` [{r['unit']}]: {r['phrase'][:80]}: {r['occurrences'][0]['text'][:130]}" for r in new[:40]]
            lines.append("")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines), encoding="utf-8")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("workspace", type=Path)
    ap.add_argument("--workbook", type=Path)
    ap.add_argument("--model", type=Path, help="the run's model.json: its values are computed and compared")
    ap.add_argument("--values", type=Path, help="the run's model_values.json")
    ap.add_argument("--keywords", default="")
    ap.add_argument("--decisions", type=Path)
    ap.add_argument("--out", type=Path)
    ap.add_argument("--worklist", type=Path)
    ap.add_argument("--min-periods", type=int, default=2)
    args = ap.parse_args(argv)
    try:
        result, code = run(args)
    except Exception as exc:  # unreadable input is never a pass
        print(json.dumps({"status": "error", "error": f"{type(exc).__name__}: {exc}"}))
        return 2
    summary = {k: result[k] for k in ("status", "documents_read", "values_compared", "candidate_groups", "by_status",
                                       "unresolved", "unresolved_tables", "exclusions_without_home")}
    summary["fillable_blanks"], summary["value_differs"] = len(result["fillable_blanks"]), len(result["value_differs"])
    summary["documents_unreadable"] = result["documents_unreadable"][:20]
    summary["documents_without_text"] = result["documents_without_text"][:20]
    summary["invalid_decisions"] = result["invalid_decisions"][:10]
    print(json.dumps(summary, ensure_ascii=False))
    return code


if __name__ == "__main__":
    sys.exit(main())
