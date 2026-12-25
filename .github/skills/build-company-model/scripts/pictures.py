#!/usr/bin/env python3
"""Every chart picture in the company's documents is looked at. A script cannot read a picture, so this one
lists them, fetches them, hands them to readers and refuses to call the job done while one is unread.

Companies print whole schedules only inside pictures (cost by component, revenue by state, plant counts).
(Martin Marietta: 132 of the 857 rows its first model missed stood only in pictures of 10-Ks the build HAD read.)

  pictures.py list WORKSPACE        Pictures of every cached HTML document, and picture pages of every PDF ->
                                    raw/pictures.json. Logos, icons and small images are marked decoration.
  pictures.py fetch WORKSPACE       Downloads the open ones next to their document's address (SEC pages allow it).
                                    A site that refuses is recorded, never worked around.
  pictures.py sheets WORKSPACE      Contact sheets of 12 small copies: one agent sorts photos from charts cheaply.
                                    It writes raw/pictures/read/S-<sheet>.jsonl, one line per picture:
                                      {"picture": "<id>", "result": "look" | "no_numbers"}
                                    A chart, map, table or diagram, or any digit, is "look". In doubt: "look".
  pictures.py packets WORKSPACE [--reader A|B|C] [--size 20]
                                    raw/pictures/packet-<reader>-<NN>.md for one agent each. A: every picture to look at.
                                    B, a second agent who never sees A's file: those where A found numbers and every
                                    fifth where A found none. C: those where A and B differ, with both readings.
                                    Readers write raw/pictures/read/<reader>-<NN>.jsonl, one line per picture:
      {"picture": "<id>", "result": "numbers", "title": "2025 cost of revenues by component, aggregates",
       "scale": "", "rows": [{"section": "", "label": "Labor", "cells": [{"period": "FY2025", "text": "26%"}]}]}
      {"picture": "<id>", "result": "no_numbers", "shows": "photo of a quarry"}
      {"picture": "<id>", "result": "unreadable", "shows": "map, digits too small"}
                                    text = exactly as printed ("26%", "<1%", "$1,205"); scale = million, thousand or "";
                                    never a value estimated from the height of a bar.
  pictures.py merge WORKSPACE       Compares A and B number by number and stores what both read (or C decided) as table
                                    rows of the document (raw/tables/pictures/). From then on a picture is a table:
                                    schedules.py lists it, row_fill.py follows it, disclosure_inventory.py demands it.
  pictures.py check WORKSPACE [--out FILE]   Exit 0 when every picture is settled, 3 while one is open.
"""
import argparse
import collections
import hashlib
import json
import re
import shutil
import struct
import subprocess
import sys
import time
import urllib.parse
from html.parser import HTMLParser
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import table_store  # noqa: E402

MIN_W, MIN_H = 150, 100          # smaller than this is an icon or a bullet
SCALES = {"": None, "thousand": 1e3, "thousands": 1e3, "million": 1e6, "millions": 1e6, "billion": 1e9, "billions": 1e9}
PERIOD = re.compile(r"^(?:FY20\d\d|[1-4]Q\d\d|[69]M\d\d|[12]H\d\d|TTM[1-4]Q\d\d)$")
RESULTS = ("numbers", "no_numbers", "unreadable")
DECK = re.compile(r"\bdecks?\b|slides?|presentation|supplemental information|investor day|capital markets day|analyst day", re.I)
FIRST_T = 90000                  # table numbers of pictures, far above those of printed tables


# ---------------------------------------------------------------- finding them
class Images(HTMLParser):
    """Every <img> with its size, its alt text and the words printed just before it."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.found, self.text, self.skip = [], collections.deque(maxlen=40), 0

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag in ("script", "style", "head"):
            self.skip += 1
        if tag == "img" and a.get("src"):
            style = a.get("style") or ""
            size = [px(a.get(k)) or px((re.search(r"(?<![-\w])%s\s*:\s*([\d.]+\s*\w*)" % k, style) or [None, None])[1]) for k in ("width", "height")]
            self.found.append({"src": a["src"], "alt": (a.get("alt") or "")[:200], "size": size,
                               "before": re.sub(r"\s+", " ", " ".join(self.text)).strip()[-240:]})

    def handle_endtag(self, tag):
        if tag in ("script", "style", "head") and self.skip:
            self.skip -= 1

    def handle_data(self, d):
        if not self.skip and d.strip():
            self.text.append(d.strip())


def px(v):
    m = re.match(r"^\s*([\d.]+)\s*(px|pt|in|%)?", str(v or ""))
    if not m or m.group(2) == "%":
        return None
    return float(m.group(1)) * {"pt": 1.33, "in": 96}.get(m.group(2), 1)


def small(size):
    w, h = (size or [None, None])[:2]
    return bool((w and w < MIN_W) or (h and h < MIN_H))


def pdf_pages(path):
    """Pages of a PDF that are pictures: [(page, why)]; None when no tool can look inside."""
    try:
        import fitz
    except ImportError:
        fitz = None
    if fitz:
        pages, often = [], collections.Counter()
        with fitz.open(path) as pdf:
            info = [(p.get_text() or "", p.get_image_info(xrefs=True), abs(p.rect.width * p.rect.height) or 1) for p in pdf]
        for _, images, _ in info:
            often.update({i.get("xref") for i in images})
        for n, (text, images, area) in enumerate(info, 1):
            big = [i for i in images if often[i.get("xref")] < 4 or len(info) < 4]
            share = max((abs((i["bbox"][2] - i["bbox"][0]) * (i["bbox"][3] - i["bbox"][1])) / area for i in big), default=0)
            if share >= 0.15 or len(text.strip()) < 60:
                pages.append((n, "picture on the page" if share >= 0.15 else "no text on the page"))
        return pages
    if shutil.which("pdftotext"):
        text = subprocess.run(["pdftotext", "-layout", str(path), "-"], capture_output=True, text=True, errors="replace").stdout.split("\f")
        return [(n, "no text on the page") for n, t in enumerate(text[:-1] or text, 1) if len(t.strip()) < 60]
    return None


def cached(root, d, suffixes):
    p = d.get("cached_path")
    return root / p if p and (root / p).is_file() and (root / p).suffix.lower() in suffixes else None


def read_list(root):
    p = Path(root) / "raw" / "pictures.json"
    return json.loads(p.read_text(encoding="utf-8")) if p.is_file() else {"pictures": [], "blind": []}


def write_list(root, data):
    (Path(root) / "raw" / "pictures.json").write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")


def find(root):
    """The list, keeping what earlier runs settled. blind: documents whose pictures nobody can see."""
    root = Path(root)
    _, docs = table_store.plan_docs(root)
    old = {p["id"]: p for p in read_list(root)["pictures"]}
    out, blind, seen_source = [], [], {}
    for d in docs:
        if d.get("status") == "inaccessible":
            continue
        html_path, pdf_path = cached(root, d, (".htm", ".html")), cached(root, d, (".pdf",))
        source = html_path or pdf_path
        if source is None:
            if DECK.search(str(d.get("category") or d["id"])) and not table_store.TRANSCRIPT_RE.search(str(d.get("category") or d["id"])) \
                    and d.get("status") == "reviewed" and len(str(d.get("no_picture_reason") or "").strip()) < 15:
                blind.append(d["id"])              # slides kept as text only: nobody can see their charts
            continue
        twin = seen_source.setdefault(str(source), d["id"])
        if twin != d["id"]:                        # the same file under another id (statements, notes): look once
            continue
        rows = []
        if html_path:
            p = Images()
            p.feed(html_path.read_text(encoding="utf-8", errors="replace"))
            often = collections.Counter(i["src"] for i in p.found)
            done = set()
            for i in p.found:
                if i["src"] in done or i["src"].startswith("data:"):
                    continue
                done.add(i["src"])
                name = urllib.parse.unquote(i["src"].split("/")[-1].split("?")[0])
                why = "printed %d times in the document" % often[i["src"]] if often[i["src"]] >= 3 else "small" if small(i["size"]) else ""
                rows.append({"name": name, "url": urllib.parse.urljoin(d.get("url") or "", i["src"]), "alt": i["alt"], "before": i["before"],
                             "size": i["size"], "why": why})
        else:
            pages = pdf_pages(pdf_path)
            declared = [int(n) for n in d.get("image_pages") or [] if str(n).isdigit()]
            if pages is None and not declared:
                blind.append(d["id"])
            for n, why in sorted({**{k: "named in the plan" for k in declared}, **dict(pages or [])}.items()):
                rows.append({"name": "page %d" % n, "page": n, "url": d.get("url"), "alt": "", "before": why, "size": None, "why": ""})
        for r in rows:
            pid = "%s#%s" % (d["id"], r["name"].replace(" ", ""))
            was = old.get(pid, {})
            why = r.pop("why")
            out.append({"id": pid, "doc": d["id"], "periods": table_store.doc_periods(d), **r,
                        "state": was.get("state") if was.get("state") in ("unreachable",) or was.get("path") else "decoration" if why else "open",
                        "why": was.get("why") or why, **{k: was[k] for k in ("path", "sha", "pixels", "same_as") if k in was}})
    return {"pictures": out, "blind": blind}


def pixels(b):
    """(width, height) from the first bytes of a PNG, GIF or JPEG."""
    if b[:8] == b"\x89PNG\r\n\x1a\n":
        return struct.unpack(">II", b[16:24])
    if b[:4] == b"GIF8":
        return struct.unpack("<HH", b[6:10])
    if b[:2] == b"\xff\xd8":
        i = 2
        while i + 9 < len(b):
            if b[i] != 0xFF:
                i += 1
                continue
            m = b[i + 1]
            if m in range(0xC0, 0xD0) and m not in (0xC4, 0xC8, 0xCC):
                h, w = struct.unpack(">HH", b[i + 5:i + 9])
                return w, h
            i += 2 if m == 0xFF or 0xD0 <= m <= 0xD9 or m == 1 else 2 + struct.unpack(">H", b[i + 2:i + 4])[0]
    return None


def fetch(root, get=None, pause=0.15):
    root = Path(root)
    import fetch_free
    get = get or fetch_free.get
    data = read_list(root)
    refused, no_network, by_sha, n = {}, set(), {}, 0
    for p in data["pictures"]:
        if p.get("sha"):
            by_sha.setdefault(p["sha"], p["id"])
    _, docs = table_store.plan_docs(root)
    meta = {d["id"]: d for d in docs}
    for p in data["pictures"]:
        if p["state"] != "open" or (p.get("path") and (root / p["path"]).is_file()):
            continue
        folder = root / "raw" / "cache" / "pictures" / table_store.safe(p["doc"])   # like documents: not in every checkpoint
        folder.mkdir(parents=True, exist_ok=True)
        if p.get("page"):
            dest = folder / ("p%03d.png" % p["page"])
            if not render(root / meta[p["doc"]]["cached_path"], p["page"], dest):
                continue                           # the reader opens the page of the PDF itself
            b = dest.read_bytes()
        else:
            host = urllib.parse.urlsplit(p["url"]).netloc
            if host in no_network:
                continue                           # this shell has no route: still open, fetch it another way
            if host in refused or not host:
                p.update(state="unreachable", why=refused.get(host, "no address"))
                continue
            try:
                b = get(p["url"], None if host.endswith("sec.gov") else fetch_free.TOOL_UA)
                b = b if isinstance(b, bytes) else str(b).encode("latin-1", "replace")
            except Exception as exc:  # a refusal closes the site for this run; other errors only this picture
                if "NETWORK BLOCKED" in str(exc):
                    no_network.add(host)
                    continue
                if "SITE REFUSED" in str(exc):
                    refused[host] = "the site refuses scripts: use another copy of the document (SEC, FocusAlpha) or ask"
                p.update(state="unreachable", why=refused.get(host) or str(exc)[:160])
                continue
            time.sleep(pause)
            dest = folder / re.sub(r"[^A-Za-z0-9_.-]+", "_", p["name"])
            dest.write_bytes(b)
        n += 1
        size, sha = pixels(b), hashlib.sha256(b).hexdigest()
        p.update(path=str(dest.relative_to(root)), sha=sha, pixels=size)
        if size and small(size):
            p.update(state="decoration", why="small")
        elif by_sha.setdefault(sha, p["id"]) != p["id"]:
            p.update(state="same", same_as=by_sha[sha], why="the same picture as " + by_sha[sha])
    write_list(root, data)
    return n, {**refused, **{h: "no network route from this shell: use the browser route (data-routes.md) and save the files under raw/cache/pictures/, "
                                "or read the pictures in the browser" for h in no_network}}


def render(pdf, page, dest):
    try:
        import fitz
        with fitz.open(pdf) as f:
            f[page - 1].get_pixmap(dpi=130).save(dest)
        return True
    except ImportError:
        pass
    if shutil.which("pdftoppm"):
        r = subprocess.run(["pdftoppm", "-r", "130", "-png", "-f", str(page), "-l", str(page), "-singlefile", str(pdf), str(dest.with_suffix(""))])
        return r.returncode == 0 and dest.is_file()
    return False


# ---------------------------------------------------------------- handing them out
def readings(root, reader):
    """{picture: line} of one reader (S, A, B or C). A broken line is an error, not a skip."""
    out = {}
    for f in sorted((Path(root) / "raw" / "pictures" / "read").glob(reader + "-*.jsonl")):
        for n, ln in enumerate(f.read_text(encoding="utf-8").splitlines(), 1):
            if ln.strip():
                try:
                    x = json.loads(ln)
                    out[x["picture"]] = {**x, "file": f.name}
                except (ValueError, KeyError, TypeError) as exc:
                    raise ValueError("%s line %d: %s" % (f.name, n, exc))
    return out


def topic(p):
    """Pictures of one kind go to one reader: the words before them, without years."""
    from disclosure_inventory import norm_words
    return " ".join(norm_words(re.sub(r"\d", " ", (p["alt"] or "") + " " + p["before"]))[-8:]), p["doc"], p["name"]


def to_look(root, data=None):
    sorted_out = {k for k, x in readings(root, "S").items() if x.get("result") == "no_numbers"}
    return [p for p in (data or read_list(root))["pictures"] if p["state"] == "open" and p["id"] not in sorted_out], sorted_out


def sheets(root, per=12):
    """Contact sheets; returns their number, or None without the imaging library."""
    try:
        from PIL import Image, ImageDraw
    except ImportError:
        return None
    root = Path(root)
    have = [p for p in read_list(root)["pictures"] if p["state"] == "open" and p.get("path") and p["id"] not in readings(root, "S")]
    folder = root / "raw" / "pictures" / "sheets"
    folder.mkdir(parents=True, exist_ok=True)
    start, count, lines = len(list(folder.glob("sheet-*.png"))), 0, []
    for i in range(0, len(have), per):
        page = Image.new("RGB", (4 * 380, 3 * 300), "white")
        draw = ImageDraw.Draw(page)
        count += 1
        name = "sheet-%02d" % (start + count)
        lines.append("## %s.png -> raw/pictures/read/S-%02d.jsonl" % (name, start + count))
        for k, p in enumerate(have[i:i + per]):
            x, y = (k % 4) * 380, (k // 4) * 300
            draw.text((x + 6, y + 4), str(k + 1), fill="black")
            lines.append("%d. `%s`" % (k + 1, p["id"]))
            try:
                with Image.open(root / p["path"]) as im:
                    im = im.convert("RGB")
                    im.thumbnail((364, 274))
                    page.paste(im, (x + 8, y + 20))
            except OSError:
                draw.text((x + 40, y + 120), "cannot open: mark it look", fill="red")
        page.save(folder / (name + ".png"))
    if lines:
        new = not (folder / "sheets.md").exists()
        with open(folder / "sheets.md", "a", encoding="utf-8") as f:
            if new:
                f.write("""# Sort the pictures

Open each sheet-NN.png in this folder. For every number on it write one line to the file named beside the sheet:
{"picture": "<id>", "result": "look"} for a chart, map, table, diagram or anything with a digit;
{"picture": "<id>", "result": "no_numbers"} for a photo, logo, signature or drawing without digits. In doubt: "look".

""")
            f.write("\n".join(lines) + "\n")
    return count


def packets(root, reader="A", size=20):
    root = Path(root)
    look, sorted_out = to_look(root)
    a, b, c = (readings(root, x) for x in "ABC")
    by = {p["id"]: p for p in read_list(root)["pictures"]}
    if reader == "A":
        todo = [p for p in look if p["id"] not in a]
    elif reader == "B":
        none = sorted([k for k, x in a.items() if x.get("result") == "no_numbers"]) + sorted(sorted_out)
        want = {k for k, x in a.items() if x.get("result") != "no_numbers"} | set(none[::5])
        todo = [by[k] for k in sorted(want) if k in by and k not in b]
    else:
        todo = [by[k] for k in sorted(differing(root)) if k in by and k not in c]
    todo.sort(key=topic)
    folder = root / "raw" / "pictures"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "read").mkdir(exist_ok=True)
    start = len(list(folder.glob("packet-%s-*.md" % reader)))
    names = []
    for i in range(0, len(todo), size):
        n = start + i // size + 1
        lines = ["# Pictures for reader %s, packet %02d" % (reader, n), "",
                 "Write raw/pictures/read/%s-%02d.jsonl: one line for EVERY picture below (format: scripts/pictures.py, top of the file)." % (reader, n)]
        lines += ["Do not open anything in raw/pictures/read/." if reader != "C" else "Look at the picture and decide; your line is final.", ""]
        for p in todo[i:i + size]:
            where = p.get("path") or "page %s of %s" % (p.get("page"), p["url"])
            lines.append("- `%s` | file: %s | document periods: %s | printed before it: %s%s" % (
                p["id"], where, ", ".join(p["periods"][:3]), p["before"][-160:], " | alt: " + p["alt"][:80] if p["alt"] else ""))
            if reader == "C":
                lines += ["  - A: " + json.dumps(a.get(p["id"], {}).get("rows") or a.get(p["id"], {}).get("result"), ensure_ascii=False)[:1500],
                          "  - B: " + json.dumps(b.get(p["id"], {}).get("rows") or b.get(p["id"], {}).get("result"), ensure_ascii=False)[:1500]]
        name = "packet-%s-%02d.md" % (reader, n)
        (folder / name).write_text("\n".join(lines) + "\n", encoding="utf-8")
        names.append(name)
    return names, len(todo)


# ---------------------------------------------------------------- comparing and storing
def number(text):
    """(value, decimals, is percent) of a number as printed in a chart; "<1%" and "~400" keep their number."""
    t = re.sub(r"^[\s<>~≈]+|\s*\+$", "", str(text)).strip()
    t = re.sub(r"(?i)\s*(?:million|billion|thousand|tons?|mm|bn|[mbk])\.?$", "", t)
    got = table_store.to_value(t)
    return got if got else None


def cells_of(x):
    """[(period, value, label words, cell, row)] of one reading."""
    from disclosure_inventory import label_set
    out = []
    for r in x.get("rows") or []:
        for c in r.get("cells") or []:
            n = number(c.get("text"))
            if n is None:
                raise ValueError("%s: %r is not a printed number" % (x["picture"], c.get("text")))
            if c.get("period") and not PERIOD.match(str(c["period"])):
                raise ValueError("%s: period %r is not one of FY2025, 3Q26, 6M26, 9M26" % (x["picture"], c["period"]))
            out.append((str(c.get("period") or ""), n[0], label_set(str(r.get("section") or "") + " " + str(r.get("label") or "")), c, r))
    return out


def agree(a, b):
    """True when both readers saw the same numbers for the same periods and names."""
    if a.get("result") != b.get("result"):
        return False
    if a.get("result") != "numbers":
        return True
    left, right = cells_of(a), cells_of(b)
    if len(left) != len(right):
        return False
    for p, v, words, _, _ in left:
        hit = next((i for i, (q, w, other, _, _) in enumerate(right) if p == q and abs(v - w) < 1e-9
                    and (not words or not other or len(words & other) * 2 >= min(len(words), len(other)))), None)
        if hit is None:
            return False
        right.pop(hit)
    return True


def differing(root):
    a, b = readings(root, "A"), readings(root, "B")
    s = {k: {"picture": k, "result": "no_numbers"} for k, x in readings(root, "S").items() if x.get("result") == "no_numbers"}
    return {k for k in b if not agree(a.get(k) or s.get(k) or {"result": None}, b[k])}


def settled(root):
    """({picture: final line}, {picture: what is missing}) for every open picture."""
    root = Path(root)
    data = read_list(root)
    a, b, c = (readings(root, x) for x in "ABC")
    look, sorted_out = to_look(root, data)
    done, todo, differ = {}, {}, differing(root)
    for p in data["pictures"]:
        k = p["id"]
        if p["state"] != "open":
            continue
        if k in c:
            done[k] = c[k]
        elif k in differ:
            todo[k] = "A and B differ: reader C"
        elif k in sorted_out and k not in a:
            done[k] = {"picture": k, "result": "no_numbers", "shows": "sorted out on the contact sheet"}
        elif k not in a:
            todo[k] = "not read"
        elif a[k].get("result") not in RESULTS:
            todo[k] = "result must be numbers, no_numbers or unreadable"
        elif a[k]["result"] != "no_numbers" and k not in b:
            todo[k] = "needs the second reader"
        else:
            done[k] = a[k]
    return done, todo


def merge(root):
    """Store the settled numbers as table rows of their document."""
    root = Path(root)
    done, todo = settled(root)
    data = read_list(root)
    by, at = collections.defaultdict(list), collections.Counter()
    for p in data["pictures"]:
        at[p["doc"]] += 1
        x = done.get(p["id"])
        if not x or x.get("result") != "numbers":
            continue
        scale = SCALES.get(str(x.get("scale") or "").lower().strip())
        title = re.sub(r"\s+", " ", str(x.get("title") or "")).strip() or p["before"][-100:]
        for n, r in enumerate(x["rows"], 1):
            cells = []
            for c in r.get("cells") or []:
                v, d, pct = number(c["text"])
                cells.append({"v": v, "s": str(c["text"]), "d": d, "p": c.get("period") or None, **({"pct": 1} if pct else {}),
                              **({"approx": 1} if re.match(r"\s*[<>~≈]", str(c["text"])) else {})})
            if cells and r.get("label"):
                by[p["doc"]].append({"doc": p["doc"], "t": FIRST_T + at[p["doc"]], "r": n, "label": str(r["label"])[:200], "ctx": str(r.get("section") or "")[:120],
                                     "title": title[:170], "scale": scale, "cells": cells, "picture": p["id"], "readers": 2})
    folder = root / "raw" / "tables" / "pictures"
    folder.mkdir(parents=True, exist_ok=True)
    for f in folder.glob("*.jsonl"):
        if f.stem not in {table_store.safe(d) for d in by}:
            f.write_text("", encoding="utf-8")
    for doc, rows in by.items():
        (folder / (table_store.safe(doc) + ".jsonl")).write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
    data["settled"] = len(done)
    data["numbers_from"] = sum(x.get("result") == "numbers" for x in done.values())
    data["readings_sha256"] = readings_sha(root)
    write_list(root, data)
    return sum(len(r["cells"]) for rows in by.values() for r in rows), len(by), todo


def readings_sha(root):
    h = hashlib.sha256()
    for f in sorted((Path(root) / "raw" / "pictures" / "read").glob("*.jsonl")):
        h.update(f.name.encode() + f.read_bytes())
    return h.hexdigest()


def check(root):
    root = Path(root)
    fresh = find(root)                             # a document cached later brings new pictures
    write_list(root, {**read_list(root), **fresh})
    data = read_list(root)
    done, todo = settled(root)
    states = collections.Counter(p["state"] for p in data["pictures"])
    unreadable = sorted(k for k, x in done.items() if x.get("result") == "unreadable")
    unreachable = sorted(p["id"] for p in data["pictures"] if p["state"] == "unreachable")
    stale = bool(done) and any(x.get("result") == "numbers" for x in done.values()) and data.get("readings_sha256") != readings_sha(root)
    status = "blocked" if todo or data["blind"] or stale else "limited" if unreachable else "pass"
    return {"status": status, "pictures": len(data["pictures"]), "decoration": states["decoration"], "same_picture": states["same"],
            "settled": len(done), "with_numbers": sum(x.get("result") == "numbers" for x in done.values()), "open": len(todo),
            "unreachable": len(unreachable), "unreadable": len(unreadable), "documents_not_seen": data["blind"], "merge_again": stale,
            "open_first": ["%s: %s" % x for x in list(todo.items())[:12]], "unreachable_first": unreachable[:12], "unreadable_first": unreadable[:12]}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("list", "fetch", "sheets", "merge", "check"):
        s = sub.add_parser(name); s.add_argument("workspace")
        if name == "check":
            s.add_argument("--out")
    p = sub.add_parser("packets"); p.add_argument("workspace"); p.add_argument("--reader", choices=tuple("ABC"), default="A")
    p.add_argument("--size", type=int, default=20)
    a = ap.parse_args(argv)
    try:
        if a.cmd == "list":
            data = {**read_list(a.workspace), **find(a.workspace)}
            write_list(a.workspace, data)
            n = collections.Counter(p["state"] for p in data["pictures"])
            print("%d pictures: %d to fetch or read, %d decoration, %d unreachable%s" % (len(data["pictures"]), n["open"], n["decoration"], n["unreachable"],
                  "; documents whose pictures nobody can see: " + ", ".join(data["blind"]) + ". A PDF: pip install pymupdf, or name its image_pages in the plan. "
                  "Slides kept as text: cache the original file, or give the plan document a no_picture_reason" if data["blind"] else ""))
            return 0
        if a.cmd == "fetch":
            n, refused = fetch(a.workspace)
            left = collections.Counter(p["state"] for p in read_list(a.workspace)["pictures"])
            print("%d fetched; %d to read, %d decoration, %d the same picture again, %d unreachable" % (
                n, left["open"], left["decoration"], left["same"], left["unreachable"]))
            for host, why in refused.items():
                print("%s: %s" % (host, why))
            return 0
        if a.cmd == "sheets":
            n = sheets(a.workspace)
            print("no imaging library (pip install pillow): go straight to packets" if n is None else "%d contact sheets -> raw/pictures/sheets/sheets.md" % n)
            return 0
        if a.cmd == "packets":
            names, n = packets(a.workspace, a.reader, a.size)
            print("%d pictures in %d packets for reader %s: %s" % (n, len(names), a.reader, ", ".join(names) or "nothing to do"))
            return 0
        if a.cmd == "merge":
            cells, docs, todo = merge(a.workspace)
            print("%d numbers from pictures of %d documents stored as table rows; %d pictures still open" % (cells, docs, len(todo)))
            return 0 if not todo else 3
        result = check(a.workspace)
    except (OSError, ValueError, KeyError) as exc:
        print(json.dumps({"status": "error", "error": "%s: %s" % (type(exc).__name__, exc)}))
        return 2
    if a.out:
        Path(a.out).write_text(json.dumps(result, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False))
    return 0 if result["status"] == "pass" else 3


if __name__ == "__main__":
    sys.exit(main())
