#!/usr/bin/env python3
"""look.py - the one place that holds the workbook's look (v1.8): colours, fonts, text widths and title rules.

build_workbook.py, guide_history.py and grid_audit.py use it; company-market-data holds an identical copy, so
its sheets match the model. Keep both copies byte-identical.

Colour code (the Cover shows it with samples):
  blue   figure typed in from a company document      green  link to another sheet
  black  formula                                      grey   growth, margin or other memo line
  dark red  growth below zero                         light blue fill  key total
  pale blue column  latest year and latest quarter    sand fill  period on an earlier definition
"""
import re

from openpyxl.styles import Alignment, Border, PatternFill, Side
from openpyxl.styles import Font as _Font

# ------------------------------------------------------------------ colours --
INK = "16324F"          # title and section bands, captions, rules of key totals
TEXT = "1F2933"         # formulas and labels
BLUE = "1D4ED8"         # typed-in figures
GREEN = "15703A"        # links to another sheet
MEMO = "55606F"         # growth, margins, notes
DOWN = "B42318"         # growth below zero
FAINT = "6B7686"        # words that stand where a figure could be ("open")
PALE = "B9CADC"         # small text on a dark band
KEY = "E4ECF6"          # key total
LATE = "F4F7FB"         # latest year and latest quarter
KEY_LATE = "D3E0F0"     # key total in the latest period
OLD_BASIS = "F8F1E1"    # period on an earlier definition
FLAG = OLD_BASIS        # a company word that does not match the numbers
PROBLEM = "FBE4DF"      # two figures that differ, or another basis
ABOVE, WITHIN, BELOW = "CFE0F5", "E9EDF2", "FBE0C3"     # result against guidance
MUTED_BAR = "A9BDD4"    # chart bars of earlier years
HAIR = "CBD5E1"
GRID = "E2E8F0"
OK, WARN = "166534", "B45309"
TABS = {"overview": INK, "statements": "3B6EA5", "segments": "2F8F6B", "analysis": "B7791F", "records": "8A94A3",
        "market": "6D5BA6"}

FONT = "Arial"
SIZE, SMALL, TINY, TITLE_SIZE = 10, 9, 8, 15
LABEL_WIDTH = 55        # column A of a sheet with period columns
NUMBER_WIDTH = 9.2      # narrowest period column
SCRATCH_WIDTH = 6.5
ZOOM = 85


def font(size=SIZE, color=TEXT, **k):
    """One typeface for the whole workbook: a style without a name falls back to another font in some programs."""
    return _Font(**{"name": FONT, "size": size, "color": color, **k})


def mark(color, bold=None):
    """Font of a conditional format: colour and weight only (Excel takes neither name nor size there)."""
    return _Font(color=color, b=bold)


def fill(color):
    return PatternFill("solid", fgColor=color)


def mark_fill(color):
    """Fill of a conditional format: Excel takes the background colour there, other programs the foreground."""
    return PatternFill("solid", fgColor=color, bgColor=color)


def side(color=HAIR, style="thin"):
    return Side(style=style, color=color)


THIN_TOP = Border(top=side())
KEY_RULE = Border(top=side(INK))
TOTAL_RULE = Border(top=side(INK), bottom=side(INK, "double"))
HEAD_RULE = Border(bottom=side(INK, "medium"))


def title_band(ws, title, last_col, right=""):
    """Row 1 of every sheet: its name on a dark band, the company and the model date at the right end."""
    for c in range(1, last_col + 1):
        ws.cell(row=1, column=c).fill = fill(INK)
    a = ws.cell(row=1, column=1, value=title)
    a.font, a.alignment = font(TITLE_SIZE, "FFFFFF", bold=True), Alignment(vertical="center")
    if right and last_col > 1:
        z = ws.cell(row=1, column=last_col, value=right)
        z.font, z.alignment = font(SMALL, PALE), Alignment(horizontal="right", vertical="center")
    ws.row_dimensions[1].height = 26


def default_font(wb):
    """Empty cells too: what the analyst types into a scratch column looks like the rest."""
    wb._named_styles["Normal"].font = _Font(name=FONT, size=SIZE)
    wb._fonts[0] = _Font(name=FONT, size=SIZE, family=2)


# -------------------------------------------------------------- text widths --
_CHARS = [chr(c) for c in range(32, 127)] + list("–—−×÷≤≥·’…€£¥°±")
_REGULAR = (278, 278, 355, 556, 556, 889, 667, 191, 333, 333, 389, 584, 278, 333, 278, 278, 556, 556, 556, 556, 556, 556, 556, 556,
            556, 556, 278, 278, 584, 584, 584, 556, 1015, 667, 667, 722, 722, 667, 611, 778, 722, 278, 500, 667, 556, 833, 722, 778,
            667, 778, 722, 667, 611, 722, 667, 944, 667, 667, 611, 278, 278, 278, 469, 556, 333, 556, 556, 500, 556, 556, 278, 556,
            556, 222, 222, 500, 222, 833, 556, 556, 556, 556, 333, 500, 278, 556, 500, 722, 500, 500, 500, 334, 260, 334, 584, 556,
            1000, 584, 584, 549, 549, 549, 333, 222, 1000, 556, 556, 556, 400, 549)
_BOLD = (278, 333, 474, 556, 556, 889, 722, 238, 333, 333, 389, 584, 278, 333, 278, 278, 556, 556, 556, 556, 556, 556, 556, 556,
         556, 556, 333, 333, 584, 584, 584, 611, 975, 722, 722, 722, 722, 667, 611, 778, 722, 278, 556, 722, 611, 833, 722, 778,
         667, 778, 722, 667, 611, 722, 667, 944, 667, 667, 611, 333, 278, 333, 584, 556, 333, 556, 611, 556, 611, 556, 333, 611,
         611, 278, 278, 556, 278, 889, 611, 611, 611, 611, 389, 556, 333, 611, 556, 778, 556, 556, 500, 389, 280, 389, 584, 556,
         1000, 584, 584, 549, 549, 549, 333, 278, 1000, 556, 556, 556, 400, 549)
_W = {False: dict(zip(_CHARS, _REGULAR)), True: dict(zip(_CHARS, _BOLD))}


def px(text, size=SIZE, bold=False):
    """Width of a text in Arial, in screen pixels. An unknown character counts as a digit; a CJK character as a full square."""
    w = _W[bool(bold)]
    return sum(w.get(ch, 1000 if ord(ch) > 0x2E7F else 556) for ch in str(text)) / 1000 * size * 96 / 72


def room(width):
    """Pixels a column of this width offers to its text."""
    return width * 7


def lines_needed(text, width, size=SIZE, bold=False):
    """Lines a wrapped text takes in a column of this width (whole words)."""
    n = 0
    for part in str(text or "").split("\n"):
        used, n = 0.0, n + 1
        for word in part.split(" "):
            w = px(word + " ", size, bold)
            if used and used + w > room(width) - 4:
                used, n = 0.0, n + 1
            used += w
    return max(1, n)


# ------------------------------------------------------------ section titles --
_FIXED = {w.lower(): w for w in
          "EBITDA EBIT EBITDAR EPS GAAP IFRS KPI KPIs SEC ROIC ROIIC ROE FCF CFO TTM LTM NTM YTD OCI AOCI NCI PP&E D&A DD&A DDA&A "
          "R&D SG&A SAG MD&A LIFO FIFO ASC ASU RSU RSUs ROU PSU PSUs MSHA OSHA VPP US U.S. UK EU USD EUR GBP JPY CNY HKD KRW TWD "
          "CHF INR SOFR LIBOR 10-K 10-Q 8-K 20-F 6-K 40-F ESG CEO CFO WACC NOPAT NWC ARR NRR ARPU GMV RPO TCV ACV".split()}
_FIXED.update({"non-gaap": "non-GAAP", "non-ifrs": "non-IFRS", "note": "Note", "item": "Item", "us$": "US$", "q/q": "q/q", "y/y": "y/y",
               **{m.lower(): m for m in ("January", "February", "March", "April", "June", "July", "August", "September", "October",
                                         "November", "December")}})
_WORD = re.compile(r"[A-Za-z0-9$][A-Za-z0-9&$./'’-]*[A-Za-z0-9$]|[A-Za-z0-9]")
_GENERIC = re.compile(r"(?i)^(as (reported|filed|printed)|consolidated|statements? of)")
TITLE_MAX = 52


# words that are no names: they lose their capitals in a title even when the model writes them nowhere else
_PLAIN = set("""
a about above accounts accretion accrued accumulated acquired acquisition acquisitions activities added additional adjusted
adjustment adjustments after all allowance also amount amounts amortization an analysis and annual appendix approximate area
areas arising as asset assets at attributable audit available average backlog balance balances base based basic basis before
beginning below benefit benefits between bookings both bridge build business businesses but buyback buybacks by calculated
calendar capacity capital capitalized carrying cash category cell center centers certificates change changes charges charts
check claims class classes commercial commitments common company comparable components composition comprehensive compensation
concentration consolidated consideration construction contract contracts contribution conversion core corporate cost costs
count counts country coverage credit credits cubic currency current customer customers daily data day days debt deck decks
deferred defined definition deliveries demand depletion depreciation derivative derived detail development diluted direct
disaggregation disclosed discontinued distribution dividend dividends domestic due during each earlier early earnings eight
eleven elimination eliminations employee employees end ending energy entity equipment equity equivalents era excluding exit
expected expenditure expenditures expense expenses external face facilities facility fair fees field filed final finance
financial financing first fiscal five fixed fleet flow flows for foreign form former four free freight from full fund funds
gain gains general geographic geography goodwill gross group growth guarantees guide half has headcount hedge hedges held high
highlights history home hours how human impact impairment in included includes including income incremental index individual
industry information instrument instruments intangible intangibles intercompany interest interim international intersegment
into inventories inventory invested investing investment investments investor is issued issues item items its jurisdiction key
kind labor land largest last later latest lease leases less level leverage liabilities liability light like line lines
liquidity loans long loss losses low lower main maintenance management margin margins market markets materials maturities
maturity may measures memo method metric metrics mile miles million millions minimum mix model month monthly months more
mortgage net new nine no non noncontrolling noncurrent none not note notes number obligations of off office on one only open
operating operations or order orders original other others our out outstanding over overview own paid paper parent part
partial parts payable payables payment payments pension per percent performance period periods plan plans plant plants plus
point positions pre preferred prepaid presentation price prices pricing principal printed prior product production products
profit profitability programs projects property proved provision purchase purchased purchases quality quarter quarterly
quarters rate rates ratio ratios real receivable receivables reclassified recognized reconciled reconciliation reconciliations
recurring reduction region regional regions related release releases remaining rent rental repairs report reportable reported
repurchase repurchases research reserves residential restated restricted restructuring results retained retirement return
returns revenue revenues right risk rollforward room rooms royalties royalty safety sale sales same schedule schedules second
securities segment segments selected selling separate service services seven share shared shares sheet shipments short since
site six size small software sold source sources space spend split square standard state statement statements states
statistics statutory stock store stores strategic structure subscribers sum summary supplemental supplementary supporting
table tax taxes ten term text than that the their these they third this three through to ton tons top total tonnes trade
trailing transaction transition treasury trust turnover twelve two type types under unaudited unallocated unbilled unit units
unrecognized up use used useful value values variable various vendor versus vested volume volumes wages warranty was weighted
were where which wholesale with within without work working year years yet zero""".split())


def shouts(text):
    """A text typed in capitals."""
    letters = [c for c in str(text or "") if c.isalpha()]
    return len(letters) > 5 and sum(c.isupper() for c in letters) / len(letters) > .6


def own_words(texts):
    """{lower case: spelling} of every word of the model's own mixed-case texts: "EUV" and "Texas" keep their capitals in a
    title, "inventories" gets none."""
    seen = {}
    for t in texts:
        t = str(t or "")
        if shouts(t):
            continue
        for i, m in enumerate(_WORD.finditer(t)):
            w = m[0]
            count = seen.setdefault(w.lower(), {})
            starts = i == 0 or not re.search(r"[\w,&]\s*$", t[:m.start()])        # any word has a capital at the start of a sentence
            count[w] = count.get(w, 0) + (0 if starts and sum(c.isupper() for c in w) < 2 else 1)
    out = {}
    for low, count in seen.items():
        best = max(count, key=count.get)
        out[low] = best if count[best] and not count.get(low) and low not in _PLAIN else low
    return out


def _word(w, own, short):
    low = w.lower()
    if low in _FIXED:
        return _FIXED[low]
    if re.fullmatch(r"(fy\d{2,4}|[1-4]q\d{0,2}|[12]h\d{0,2}|\d+[mfk])", low):
        return low.upper()
    if own and low in own:
        return own[low]
    for joint in "/-":
        if joint in w:
            return joint.join(_word(p, own, short) for p in w.split(joint))
    if own and low not in _PLAIN and low.isalpha():      # a word the model writes nowhere else: more likely a name than not
        return w if len(w) <= 4 or not re.search("[aeiouy]", low) else w.capitalize()
    return w if short and len(w) <= 3 else low


def sentence(text, own=None, capital=True):
    """A title typed in capitals in normal case; every other text unchanged but for its first letter."""
    text = str(text or "").strip()
    letters = [c for c in text if c.isalpha()]
    if letters and sum(c.isupper() for c in letters) / len(letters) > .6:
        text = _WORD.sub(lambda m: _word(m[0], own, len(letters) <= 5), text)
    return text[:1].upper() + text[1:] if capital else text


def split_title(title, sheet="", own=None):
    """(short title, unit or source) of a section title. New models give both ("title", "basis"); titles of
    older models hold the source in brackets or behind a dash: "SEGMENT SUMMARY — REVENUES (NOTE 15)"."""
    t = re.sub(r"^\d+\.\s*", "", str(title or "")).strip()
    basis = []
    m = re.match(r"^(.*?\S)\s*\(([^()]*(?:\([^()]*\)[^()]*)*)\)$", t)
    if m:
        t, basis = m[1], [m[2]]
    parts = [p.strip() for p in t.split(" — ")]
    first = re.sub(r"[^a-z]", "", str(sheet).lower())[:6]
    if len(parts) > 1 and first and re.sub(r"[^a-z]", "", parts[0].lower()).startswith(first) and not _GENERIC.match(parts[1]):
        parts = parts[1:]                       # the sheet's name repeated in the title
    if len(parts) > 1 and parts[0].lower() in ("supporting", "analysis", "memo", "schedule"):
        parts = parts[1:]                       # a word that names no schedule
    t, basis = parts[0], parts[1:] + basis
    if len(t) > TITLE_MAX and ": " in t:
        t, rest = t.split(": ", 1)
        basis = [rest] + basis
    said = "; ".join(sentence(b, own, capital=i == 0) for i, b in enumerate(basis))
    return sentence(t, own), said


def section_titles(sheet, own=None):
    """[(short title, basis)] for every block of a statement sheet. Two blocks that would share one title keep the
    words that tell them apart ("Other assets, current" and "Other assets, non-current")."""
    out = []
    for b in sheet.get("blocks") or []:
        if "basis" in b:
            out.append((re.sub(r"^\d+\.\s*", "", str(b.get("title") or "")).strip(), str(b.get("basis") or "").strip()))
        else:
            out.append(split_title(b.get("title"), sheet.get("name", ""), own))
    titles = [t for t, _ in out]
    for i, (t, basis) in enumerate(out):
        if titles.count(t) > 1 and basis:
            first, _, rest = basis.partition("; ")
            out[i] = (f"{t}, {first[:1].lower() + first[1:]}", rest[:1].upper() + rest[1:])
    return out


def model_words(model):
    """own_words() of a whole model (labels, notes, captions, tables), needed only for titles typed in capitals."""
    blocks = [b for s in model.get("sheets", []) for b in s.get("blocks") or []]
    if not any("basis" not in b and shouts(b.get("title")) for b in blocks):
        return {}
    texts = ["the " + str((model.get("company") or {}).get("name", ""))]
    for b in blocks:
        texts.append(b.get("title") if not shouts(b.get("title")) else "")
        for r in b.get("rows", []):
            texts += [r.get("label"), r.get("note")] + [x for ch in r.get("definition_changes") or [] for x in ch.values() if isinstance(x, str)]
    for s in model.get("sheets", []):
        texts += [c.get("text") if isinstance(c, dict) else c for r in s.get("table") or [] for c in r if isinstance(c, (dict, str))]
    return own_words(texts)


# ------------------------------------------------------------- chart details --
def fix_charts(data):
    """openpyxl leaves out the attribute that makes a chart label use its own number format, and writes an empty piece of
    text into every font setting."""
    data = re.sub(rb"<a:r><a:t\s*/></a:r>|<a:r><a:t>(None)?</a:t></a:r>", b"", data)
    return re.sub(rb'(<(?:c:)?numFmt formatCode="[^"]*")\s*/>', rb'\1 sourceLinked="0"/>', data)


def fix_part(name, data):
    """The two things openpyxl writes differently from Excel in a saved workbook: chart labels, and repeated title
    columns and rows, which Excel lists columns first."""
    if name.startswith("xl/charts/chart"):
        return fix_charts(data)
    if name == "xl/workbook.xml":
        return re.sub(rb"(<definedName name=\"_xlnm\.Print_Titles\"[^>]*>)([^<,]*!\$\d+:\$\d+),([^<,]*!\$[A-Z]+:\$[A-Z]+)(</definedName>)",
                      rb"\1\3,\2\4", data)
    return data


def nice_step(top, lines=3):
    """A round distance between the horizontal lines of a small chart."""
    if not top or top <= 0:
        return None
    raw, p = top / lines, 1.0
    while p * 10 <= raw:
        p *= 10
    while p > raw:
        p /= 10
    return next(p * k for k in (1, 2, 2.5, 5, 10) if p * k >= raw * .999)
