#!/usr/bin/env python3
"""
fetch_free.py - free data pulls for environments whose shell can reach the internet
(for example Codex or a terminal on the analyst's own computer). In a sandbox whose shell is
blocked, use the browser route in references/data-routes.md instead (run `check` first to know which).

SEC asks for a User-Agent with a contact. The default is the analyst's SEC contact (Chenyu Zou
zouchenyu11bot@gmail.com, given on 26 Oct 2026); set SEC_UA="Name e-mail" only to send another.

  python3 fetch_free.py prices  GE --start 2016-01-01 --out data/prices_GE.csv   [--interval 1d|1wk]
  python3 fetch_free.py filings 0000040545 --since 2021-01-01 --out data/filings.json
  python3 fetch_free.py facts   0000040545 --tags Revenues,OperatingIncomeLoss --out data/facts.json
  python3 fetch_free.py doc     <full sec.gov Archives URL> --out data/raw/10-K_2025.htm
  python3 fetch_free.py text    data/raw/10-K_2025.htm --out docs/10k_2025.txt   (HTML or PDF -> plain text)
  python3 fetch_free.py tables  data/raw/10-K_2025.htm --kw "Segment" --out data/tables_segment.tsv
  python3 fetch_free.py form4   0000040545 --since 2025-10-08 --out data/form4_rows.json
  python3 fetch_free.py page    <any https URL> --out raw/page.html            (the script's own name as User-Agent; IR pages, StockAnalysis, articles)
  python3 fetch_free.py yahoo   GE --out raw/yahoo_analysis.json  (the analysis-page tables, same JSON as browser snippet 6a;
                                                                   then: fiscal_data.py yahoo raw/yahoo_analysis.json data/consensus_yahoo.json)
  python3 fetch_free.py rates   2026 --date 2026-10-19 --out data/treasury_2026.csv   (US Treasury daily par yields; prints the 10-year)

build-company-model copy: `filings` also reads SEC's older submissions pages, so an 11-year
window is complete; `facts` needs --tags; this skill reads the whole SEC file with `feeds.py sec`. Added in v3.3 (Codex): page, yahoo, rates. Network calls could not be tested from the build sandbox (no internet);
the parsers were tested on saved pages. If a site changes its layout, read the saved HTML with `text` and take the
numbers by hand into the notes with the source.

  python3 fetch_free.py check   [--urls https://investor.example.com/] [--out raw/network_check.json]
        (run once at set-up: can this shell reach SEC, Yahoo, the Treasury and the IR site? Exit 0 yes,
         3 no. Any command exits 4 at once with "NETWORK BLOCKED" when a host is blocked, and 5 with
         "SITE REFUSED" when a site answers 401/403/429/451: never retry and never change headers)
"""
import argparse
import datetime as dt
import html
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from html.parser import HTMLParser

UA = os.environ.get("SEC_UA", "Chenyu Zou zouchenyu11bot@gmail.com")
# Every other site gets the script's own name, never a browser's: the script does not pretend to be a person
# at a browser. A site that refuses it answers SITE REFUSED, and the skill then uses another route.
TOOL_UA = "build-company-model/1.7.1 (fetch_free.py; Python urllib)"


class NetworkBlocked(RuntimeError):
    """The shell cannot reach the host: a proxy policy denial, no DNS, or no route. Retrying does not help."""


BLOCK_MARKERS = ("tunnel connection failed", "403 forbidden", "407 proxy", "name or service not known",
                 "nodename nor servname", "temporary failure in name resolution", "network is unreachable",
                 "no route to host", "operation not permitted", "connection refused")
BLOCK_ADVICE = (
    "This shell cannot reach the sites the skill needs. Do not retry, and do not try curl, wget or another "
    "library: they use the same network. Use the next route in the skill's route order (browser, connector, "
    "or files the analyst attaches) and tell the analyst once. In Claude, the setting is 'Allow network "
    "egress' (Settings > Capabilities; on Team and Enterprise plans an organization owner sets it under "
    "Organization settings > Capabilities): add the domains listed by `fetch_free.py check`, or allow all "
    "domains. In Codex, the default sandbox has no network: set [sandbox_workspace_write] "
    "network_access = true in ~/.codex/config.toml.")


class SiteRefused(RuntimeError):
    """The network works, but the site answered 401, 403, 429 or 451: it refuses this request."""

    def __init__(self, message, code):
        super().__init__(message)
        self.code = code


REFUSE_ADVICE = (
    "The site refuses automated requests. Do not change the User-Agent or other headers, do not retry, and "
    "do not try curl or another client to get past it. Use the SEC copy (releases are exhibit 99.1 to the "
    "8-K; many decks are filed too), the browser on the analyst's computer, FocusAlpha, "
    "FocusAlpha as a backup, or ask the analyst to attach the file.")
SEC_REFUSE_ADVICE = ("SEC refused the request: check that SEC_UA gives a name and an e-mail, and keep below 10 "
                     "requests a second. Do not change other headers.")


def _refused(url, code):
    host = urllib.parse.urlsplit(url).hostname or ""
    advice = SEC_REFUSE_ADVICE if host.endswith("sec.gov") else REFUSE_ADVICE
    return SiteRefused(f"SITE REFUSED: {host} answered HTTP {code} to the script. {advice}", code)


def _blocked(exc):
    if isinstance(exc, urllib.error.HTTPError):
        return False  # the site itself answered
    text = f"{type(exc).__name__}: {exc} {getattr(exc, 'reason', '')}".lower()
    return isinstance(exc, OSError) and any(m in text for m in BLOCK_MARKERS)


def get(url, ua=None, tries=3, timeout=60):
    for k in range(tries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": ua or UA, "Accept-Encoding": "identity"})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read()
        except Exception as e:  # noqa: BLE001
            if _blocked(e):
                host = urllib.parse.urlsplit(url).hostname
                raise NetworkBlocked(f"NETWORK BLOCKED: {host} ({e}). {BLOCK_ADVICE}") from e
            if isinstance(e, urllib.error.HTTPError) and e.code in (401, 403, 451):
                raise _refused(url, e.code) from e  # the site refuses; retrying or other headers is not allowed
            if isinstance(e, urllib.error.HTTPError) and e.code in (404, 410):
                raise  # a definite answer from the site; retrying changes nothing
            if k == tries - 1:
                if isinstance(e, urllib.error.HTTPError) and e.code == 429:
                    raise _refused(url, 429) from e
                raise
            time.sleep(1.5 * (k + 1))


CHECK_URLS = (
    ("SEC EDGAR (filings, Forms 4)", "https://www.sec.gov/robots.txt", None),
    ("SEC data API (filing list, XBRL facts)", "https://data.sec.gov/submissions/CIK0000320193.json", None),
    ("SEC full-text search", "https://efts.sec.gov/LATEST/search-index?q=%22revenue%22&forms=10-K", None),
    ("Yahoo Finance (prices, consensus)", "https://query1.finance.yahoo.com/v8/finance/chart/SPY?range=5d&interval=1d",
     TOOL_UA),
    ("US Treasury (risk-free rate)", "https://home.treasury.gov/", TOOL_UA),
)


def check(urls, out):
    """Probe each host once (no retries) and report whether this shell can use the internet routes."""
    items = list(CHECK_URLS) + [(u, u, TOOL_UA) for u in (urls or "").split(",") if u.strip()]
    rows = []
    for name, url, ua in items:
        host = urllib.parse.urlsplit(url).hostname
        t0 = time.time()
        try:
            get(url, ua=ua, tries=1, timeout=12)
            status, detail = "ok", ""
        except NetworkBlocked as e:
            status, detail = "blocked", str(e).split(". ")[0]
        except SiteRefused as e:
            status = "refused"
            detail = (f"HTTP {e.code}: SEC refused; check SEC_UA" if host.endswith("sec.gov") else
                      f"HTTP {e.code}: the site refuses scripts; use the SEC copy, the browser or an attached "
                      "file, and never change headers to get past it")
        except urllib.error.HTTPError as e:
            status, detail = "reachable", f"the site answered HTTP {e.code}"
        except Exception as e:  # noqa: BLE001
            status, detail = "error", f"{type(e).__name__}: {e}"
        rows.append({"route": name, "host": host, "status": status, "detail": detail,
                     "seconds": round(time.time() - t0, 1)})
    sec_ok = all(r["status"] in ("ok", "reachable") for r in rows if r["host"].endswith("sec.gov"))
    blocked = [r["host"] for r in rows if r["status"] in ("blocked", "error")]
    refused = [r["host"] for r in rows if r["status"] == "refused"]
    result = {"checked_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
              "shell_internet": not blocked, "sec_reachable": sec_ok, "blocked_hosts": blocked,
              "refused_hosts": refused, "hosts": rows,
              "advice": " ".join(a for a in (BLOCK_ADVICE if blocked else "", REFUSE_ADVICE if refused else "") if a)}
    for r in rows:
        print(f"{r['status']:<9} {r['host']:<32} {r['route']}  {r['detail']}")
    print("shell internet: " + ("yes" if not blocked else "NO for " + ", ".join(blocked)))
    if blocked:
        print(BLOCK_ADVICE)
    if refused:
        print("refused by the site (not a network problem): " + ", ".join(refused) + ". " + REFUSE_ADVICE)
    if out:
        with open(out, "w") as f:
            json.dump(result, f, indent=1)
    return 0 if not blocked and sec_ok else 3

def prices(ticker, start, out, interval="1d"):
    p1 = int(dt.datetime.fromisoformat(start).timestamp())
    p2 = int(time.time())
    url = (f"https://query1.finance.yahoo.com/v8/finance/chart/{ticker}?period1={p1}&period2={p2}"
           f"&interval={interval}&events=split")
    j = json.loads(get(url, ua=TOOL_UA))
    r = j["chart"]["result"][0]
    ts, cl = r["timestamp"], r["indicators"]["quote"][0]["close"]
    with open(out, "w") as f:
        f.write("date,close\n")
        for t, c in zip(ts, cl):
            if c is not None:
                f.write(f"{dt.datetime.utcfromtimestamp(t).date()},{c:.4f}\n")
    print(f"{len(ts)} rows -> {out}; currency {r['meta'].get('currency')}; splits: {list((r.get('events') or {}).get('splits', {}).values())}")


def filings(cik, since, out):
    """All filings since `since`: the 'recent' block plus SEC's older submissions pages, which a long
    model window needs (for a frequent filer 'recent' can stop a few years back)."""
    cik = str(cik).zfill(10)
    j = json.loads(get(f"https://data.sec.gov/submissions/CIK{cik}.json"))
    blocks = [j["filings"]["recent"]]
    for f in j["filings"].get("files", []):
        if (f.get("filingTo") or "9999-12-31") >= since:
            time.sleep(0.2)  # SEC fair access: well under 10 requests a second
            blocks.append(json.loads(get(f"https://data.sec.gov/submissions/{f['name']}")))
    rows, seen = [], set()
    for r in blocks:
        items = r.get("items") or []
        for i in range(len(r["form"])):
            if r["filingDate"][i] < since or r["accessionNumber"][i] in seen:
                continue
            seen.add(r["accessionNumber"][i])
            rows.append(dict(form=r["form"][i], filed=r["filingDate"][i], report=r["reportDate"][i],
                             acc=r["accessionNumber"][i], doc=r["primaryDocument"][i],
                             items=items[i] if i < len(items) else "",
                             url=f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/{r['accessionNumber'][i].replace('-', '')}/{r['primaryDocument'][i]}"))
    rows.sort(key=lambda x: x["filed"], reverse=True)
    json.dump(dict(name=j["name"], cik=cik, fye=j.get("fiscalYearEnd"), filings=rows), open(out, "w"), indent=1)
    print(f"{len(rows)} filings since {since} -> {out}")


def facts(cik, tags, out):
    """SEC XBRL company facts of the named tags (one value per SEC frame)."""
    cik = str(cik).zfill(10)
    j = json.loads(get(f"https://data.sec.gov/api/xbrl/companyfacts/CIK{cik}.json"))
    if not tags:
        raise SystemExit("facts needs --tags; to check a model's numbers use feeds.py sec, which reads every tag")
    res = {}
    for ns in j["facts"]:
        for tag, body in j["facts"][ns].items():
            if tag not in tags:
                continue
            for unit, arr in body["units"].items():
                rows = [[x.get("start"), x["end"], x["val"], x.get("form"), x.get("filed"), x["frame"]]
                        for x in arr if x.get("frame")]
                if rows:
                    res.setdefault(tag, {})[unit] = rows
    os.makedirs(os.path.dirname(out) or ".", exist_ok=True)
    json.dump(dict(kind="xbrl_facts", cik=cik, entity=j.get("entityName"), basis="frames",
                   url=f"https://data.sec.gov/api/xbrl/companyfacts/CIK{cik}.json",
                   tags_missing=sorted(t for t in tags if t not in res), facts=res), open(out, "w"))
    print(f"{len(res)} tags -> {out}; for the model's number check use feeds.py sec, which reads the whole file")


def doc(url, out):
    os.makedirs(os.path.dirname(out) or ".", exist_ok=True)
    open(out, "wb").write(get(url))
    print(f"saved {url} -> {out}")


class _Text(HTMLParser):
    """HTML -> plain text in the same layout as the browser snippets: table cells tab-separated, blocks on
    new lines, hidden inline-XBRL header dropped. One table row stays on ONE line: filings wrap the text of
    a cell in <div> or <p> and put line breaks between cells, and a row broken into one number per line is
    invisible to every later check."""
    BLOCK = {"p", "div", "tr", "li", "br", "h1", "h2", "h3", "h4", "h5", "h6", "table"}

    VOID = {"br", "img", "hr", "meta", "link", "input", "col", "wbr"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.out, self.skip, self.stack = [], 0, []
        self.cell = self.row = 0                   # open td/th and tr

    def handle_starttag(self, tag, attrs):
        if tag in self.VOID:
            if tag == "br" and not self.skip:
                self.out.append(" " if self.cell else "\n")
            return
        self.cell += tag in ("td", "th")
        self.row += tag == "tr"
        st = (dict(attrs).get("style") or "").replace(" ", "").lower()
        hide = tag in ("script", "style", "ix:header", "head") or "display:none" in st
        self.stack.append((tag, hide))
        if hide:
            self.skip += 1

    def handle_endtag(self, tag):
        if tag in self.VOID:
            return
        # pop to the MATCHING start tag: an unclosed tag inside a hidden
        # block (<div hidden><p>x</div>) must not leave the block open and
        # swallow the rest of the document
        if not any(t == tag for t, _ in self.stack):
            return  # stray end tag: ignore
        hidden_closed = False
        while self.stack:
            t, hide = self.stack.pop()
            self.cell -= t in ("td", "th")
            self.row -= t == "tr"
            if hide:
                self.skip -= 1
                hidden_closed = True
            if t == tag:
                break
        if hidden_closed or self.skip:
            return
        if tag in ("td", "th"):
            self.out.append("\t")
        elif tag in self.BLOCK:
            self.out.append(" " if self.cell and tag not in ("tr", "table") else "\n")

    def handle_data(self, d):
        if self.skip or (self.row and not self.cell and d.isspace()):
            return
        wrapped = "\n" in d and self.stack and not d.isspace() and not any(t == "pre" for t, _ in self.stack)
        self.out.append(re.sub(r"\s+", " ", d) if self.cell or wrapped else d)


def text(path, out):
    with open(path, "rb") as f:
        raw = f.read()
    if raw[:5] == b"%PDF-":
        import shutil
        import subprocess
        if not shutil.which("pdftotext"):
            sys.exit("pdftotext (poppler) is not installed: install it, or read the PDF in a browser (data-access.md 2c)")
        subprocess.run(["pdftotext", "-layout", path, out], check=True)
        s = open(out, encoding="utf-8", errors="replace").read().replace("\f", "\n#PAGE BREAK\n")
    else:
        tp = _Text()
        tp.feed(raw.decode("utf-8", errors="replace"))
        s = "".join(tp.out)
    s = s.replace("\u00a0", " ").replace("\u2009", " ").replace("\u202f", " ")
    s = re.sub(r"[ \t]+\n", "\n", s)
    s = re.sub(r"\n{3,}", "\n\n", s)
    os.makedirs(os.path.dirname(out) or ".", exist_ok=True)
    with open(out, "w", encoding="utf-8") as f:
        f.write(s)
    print(f"{len(s):,} characters -> {out}")


class _TP(HTMLParser):
    def __init__(self):
        super().__init__()
        self.tables, self.cur, self.row, self.cell, self.depth, self.text = [], None, None, None, 0, []

    def handle_starttag(self, tag, attrs):
        if tag == "table":
            self.depth += 1
            if self.depth == 1:
                self.cur = {"rows": [], "before": " ".join(self.text[-40:])}
        elif tag == "tr" and self.cur is not None:
            self.row = []
        elif tag in ("td", "th") and self.row is not None:
            self.cell = []

    def handle_endtag(self, tag):
        if tag in ("td", "th") and self.cell is not None and self.row is not None:
            t = re.sub(r"\s+", " ", "".join(self.cell).replace("\xa0", " ")).strip()
            if t not in ("", "$", ")", "%"):
                self.row.append(t)
            self.cell = None
        elif tag == "tr" and self.row is not None and self.cur is not None:
            if self.row:
                self.cur["rows"].append(self.row)
            self.row = None
        elif tag == "table":
            self.depth -= 1
            if self.depth == 0 and self.cur is not None:
                self.tables.append(self.cur)
                self.cur = None

    def handle_data(self, data):
        if self.cell is not None:
            self.cell.append(data)
        elif self.cur is None:
            t = data.strip()
            if t:
                self.text.append(t)


def tables(path, kw, out, maxn=6):
    p = _TP()
    p.feed(open(path, encoding="utf-8", errors="ignore").read())
    rx = re.compile(kw, re.I)
    hits = [t for t in p.tables if any(rx.search(" ".join(r)) for r in t["rows"])]
    with open(out, "w") as f:
        for k, t in enumerate(hits[:maxn]):
            f.write(f"#T{k} context: {html.unescape(t['before'][-200:])}\n")
            for r in t["rows"]:
                f.write("\t".join(html.unescape(x) for x in r) + "\n")
            f.write("\n")
    print(f"{len(hits)} tables match '{kw}' -> {out} (first {maxn})")


def page(url, out):
    """Any page, with the script's own name as User-Agent (IR sites, StockAnalysis, transcripts). SEC URLs use doc."""
    os.makedirs(os.path.dirname(out) or ".", exist_ok=True)
    open(out, "wb").write(get(url, ua=TOOL_UA))
    print(f"saved {url} -> {out}")


class _TPT(_TP):
    """_TP plus the nearest text before each table (its heading), kept separately."""

    def handle_starttag(self, tag, attrs):
        super().handle_starttag(tag, attrs)
        if tag == "table" and self.depth == 1 and self.cur is not None:
            self.cur["title"] = html.unescape(self.text[-1]) if self.text else ""


def html_tables_with_titles(raw_html):
    """Every table on a page with the nearest text before it (its heading), as [{title, rows}]
    (the browser snippet 6a format)."""
    p = _TPT()
    p.feed(raw_html)
    return [{"title": t.get("title", "")[:80], "rows": [[html.unescape(x) for x in r] for r in t["rows"]]} for t in p.tables]


YAHOO_TITLES = ["Earnings Estimate", "Revenue Estimate", "Earnings History", "EPS Trend", "EPS Revisions", "Growth Estimates"]


def yahoo(ticker, out):
    """Yahoo Finance analysis page -> {kind: yahoo_analysis, url, fetched, tables: [{title, rows}]}, the file
    fiscal_data.py yahoo reads. The page is server-rendered: the six tables are in the HTML."""
    url = f"https://finance.yahoo.com/quote/{ticker}/analysis/"
    raw = get(url, ua=TOOL_UA)
    tabs = html_tables_with_titles(raw.decode("utf-8", errors="replace"))
    # name the tables by their first header cell when the heading text is not usable
    for t in tabs:
        first = t["rows"][0][0] if t["rows"] and t["rows"][0] else ""
        hit = [n for n in YAHOO_TITLES if n.lower() in (t["title"] or "").lower()] or \
              [n for n in YAHOO_TITLES if n.lower() in first.lower()]
        t["title"] = hit[0] if hit else t["title"]
    tabs = [t for t in tabs if t["title"] in YAHOO_TITLES]
    d = {"kind": "yahoo_analysis", "url": url, "fetched": dt.datetime.now(dt.timezone.utc).isoformat(), "tables": tabs}
    os.makedirs(os.path.dirname(out) or ".", exist_ok=True)
    json.dump(d, open(out, "w"), indent=1)
    if not tabs:
        print(f"no analysis tables found on {url}: Yahoo may have changed the page or shown a consent page; "
              f"save the HTML with `page` and read it with `text`, or use StockAnalysis / Nasdaq (data-access.md 6)")
    print(f"{len(tabs)} tables ({', '.join(t['title'] for t in tabs)}) -> {out}")


def rates(year, date, out):
    """US Treasury daily par yield curve for a year as CSV; prints the 10-year yield on `date` (or the last business
    day before it)."""
    url = (f"https://home.treasury.gov/resource-center/data-chart-center/interest-rates/daily-treasury-rates.csv/"
           f"{year}/all?type=daily_treasury_yield_curve&field_tdr_date_value={year}&page&_format=csv")
    raw = get(url, ua=TOOL_UA).decode("utf-8", errors="replace")
    os.makedirs(os.path.dirname(out) or ".", exist_ok=True)
    open(out, "w").write(raw)
    import csv
    import io
    rows = list(csv.DictReader(io.StringIO(raw)))
    if not rows:
        sys.exit("no rows: the Treasury CSV URL may have changed; read the TextView page (data-access.md 5) instead")
    col10 = next((c for c in rows[0] if c.strip().lower() in ("10 yr", "10 yr ")), None)
    best = None
    for r in rows:
        try:
            d_ = dt.datetime.strptime(r["Date"].strip(), "%m/%d/%Y").date()
        except (ValueError, KeyError):
            continue
        if date is None or d_ <= dt.date.fromisoformat(date):
            if best is None or d_ > best[0]:
                best = (d_, r.get(col10) if col10 else None)
    print(f"{len(rows)} days -> {out}; 10-year on {best[0] if best else 'n.a.'}: {best[1] if best else 'n.a.'}%")


def form4(cik, since, out):
    import xml.etree.ElementTree as ET
    cik10 = str(cik).zfill(10)
    j = json.loads(get(f"https://data.sec.gov/submissions/CIK{cik10}.json"))
    r = j["filings"]["recent"]
    rows = []
    for i in range(len(r["form"])):
        if r["form"][i] not in ("4", "4/A") or r["filingDate"][i] < since:
            continue
        acc, docn = r["accessionNumber"][i], re.sub(r"^xslF345X\d+/", "", r["primaryDocument"][i])
        url = f"https://www.sec.gov/Archives/edgar/data/{int(cik10)}/{acc.replace('-', '')}/{docn}"
        try:
            x = ET.fromstring(get(url))
        except Exception as e:  # noqa: BLE001
            rows.append(dict(acc=acc, err=str(e)))
            continue

        def g(node, path):
            n = node.find(path)
            return n.text.strip() if n is not None and n.text else ""
        owner = g(x, "reportingOwner/reportingOwnerId/rptOwnerName")
        rel = "; ".join(v for v in ["Director" if g(x, "reportingOwner/reportingOwnerRelationship/isDirector") in ("1", "true") else "",
                                    g(x, "reportingOwner/reportingOwnerRelationship/officerTitle")] if v)
        plan = g(x, "aff10b5One")
        for t in x.findall("nonDerivativeTable/nonDerivativeTransaction"):
            rows.append(dict(acc=acc, filed=r["filingDate"][i], owner=owner, rel=rel, plan=plan,
                             date=g(t, "transactionDate/value"), code=g(t, "transactionCoding/transactionCode"),
                             shares=g(t, "transactionAmounts/transactionShares/value"),
                             price=g(t, "transactionAmounts/transactionPricePerShare/value"),
                             ad=g(t, "transactionAmounts/transactionAcquiredDisposedCode/value"),
                             after=g(t, "postTransactionAmounts/sharesOwnedFollowingTransaction/value")))
        time.sleep(0.15)
    json.dump(rows, open(out, "w"), indent=1)
    print(f"{len(rows)} transaction rows -> {out}")


def _main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", choices=["check", "prices", "filings", "facts", "doc", "text", "tables", "form4", "page", "yahoo", "rates"])
    ap.add_argument("arg", nargs="?")
    ap.add_argument("--date", default=None, help="rates: the valuation date (ISO); the 10-year on or before it is printed")
    ap.add_argument("--start", default="2016-01-01")
    ap.add_argument("--interval", default="1d")
    ap.add_argument("--since", default="2016-01-01")
    ap.add_argument("--tags", default="")
    ap.add_argument("--kw", default=".")
    ap.add_argument("--out")
    ap.add_argument("--urls", default="", help="check: extra URLs to test, comma-separated (the company's IR site)")
    a = ap.parse_args()
    if a.cmd == "check":
        sys.exit(check(a.urls, a.out))
    if a.arg is None or a.out is None:
        ap.error(f"{a.cmd} needs its argument and --out")
    if a.cmd == "prices":
        prices(a.arg, a.start, a.out, a.interval)
    elif a.cmd == "filings":
        filings(a.arg, a.since, a.out)
    elif a.cmd == "facts":
        facts(a.arg, set(t for t in a.tags.split(",") if t), a.out)
    elif a.cmd == "doc":
        doc(a.arg, a.out)
    elif a.cmd == "text":
        text(a.arg, a.out)
    elif a.cmd == "tables":
        tables(a.arg, a.kw, a.out)
    elif a.cmd == "form4":
        form4(a.arg, a.since, a.out)
    elif a.cmd == "page":
        page(a.arg, a.out)
    elif a.cmd == "yahoo":
        yahoo(a.arg, a.out)
    elif a.cmd == "rates":
        rates(a.arg, a.date, a.out)


def main():
    try:
        _main()
    except NetworkBlocked as e:
        print(str(e), file=sys.stderr)
        sys.exit(4)
    except SiteRefused as e:
        print(str(e), file=sys.stderr)
        sys.exit(5)


if __name__ == "__main__":
    main()
