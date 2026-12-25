#!/usr/bin/env python3
"""mcp_file.py - check a data-service result that Codex wrote to a file, then give it its final name.

Codex runs FocusAlpha data tools from a small JavaScript program. The program in
references/codex-save.md writes the result to a ".part" file in pieces, so no number passes through the
conversation, and calls this script at the end:

  python3 -I mcp_file.py finish PART DEST --chars N --hash H [--tool T] [--args JSON]
      N and H are the length and the hash of the text the program received. When the file has the same length
      and hash, PART becomes DEST and DEST.ok.json records the check. Otherwise nothing gets the final name
      (exit 2: make the call again; never repair the file).
  python3 -I mcp_file.py check DEST
      Exit 0 when DEST still is the file that passed the check.
  python3 -I mcp_file.py text SAVED OUT
      For a small FocusAlpha result that came back as text (codex-save.md section 4): takes the payload between the
      markers, checks its "_h" hash, and writes it to OUT. One changed character is refused (exit 2).

The hash is 32-bit FNV-1a over UTF-16 code units, so JavaScript and Python give the same value. It finds a
damaged or cut file. It does not say whether the data service's numbers are right.
This file is the same in build-company-model, company-market-data and audit-company-model (Codex versions).
"""
import argparse
import datetime as dt
import hashlib
import json
import re
import sys
from pathlib import Path


def text_hash(s):
    h = 0x811C9DC5
    b = s.encode("utf-16-le", "surrogatepass")
    for i in range(0, len(b), 2):
        h = ((h ^ (b[i] | b[i + 1] << 8)) * 0x01000193) & 0xFFFFFFFF
    return "%08x" % h


def receipt_path(dest):
    return Path(str(dest) + ".ok.json")


def finish(part, dest, chars, want, tool=None, args=None):
    """None when the file is good, else the reason it was refused."""
    part, dest = Path(part), Path(dest)
    if not part.is_file():
        return "%s does not exist" % part
    raw = part.read_bytes()
    try:
        s = raw.decode("utf-8")
    except UnicodeDecodeError as e:
        return "the file is not valid UTF-8 (%s)" % e
    n = len(s.encode("utf-16-le", "surrogatepass")) // 2
    if n != chars:
        return "the file holds %d characters, Codex received %d" % (n, chars)
    if text_hash(s) != want:
        return "the hash of the file is %s, Codex received %s" % (text_hash(s), want)
    if dest.exists():
        return "%s exists already; a saved result is never replaced (use another name)" % dest
    rec = {"file": dest.name, "chars": n, "hash": want, "sha256": hashlib.sha256(raw).hexdigest(), "tool": tool, "args": args,
           "saved_at": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}
    receipt_path(dest).write_text(json.dumps(rec, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    part.replace(dest)
    return None


def check(dest):
    """(receipt, None) when DEST is the file that passed `finish`, else (None, reason)."""
    dest, r = Path(dest), receipt_path(dest)
    if not dest.is_file():
        return None, "%s does not exist" % dest
    if not r.is_file():
        return None, "%s has no receipt (%s): it was not saved with references/codex-save.md" % (dest.name, r.name)
    rec = json.loads(r.read_text(encoding="utf-8"))
    if hashlib.sha256(dest.read_bytes()).hexdigest() != rec.get("sha256"):
        return None, "%s changed after it was saved. Make the call again; never edit a saved result" % dest.name
    return rec, None


def from_text(saved, out):
    """None when the payload in SAVED has the hash its recipe printed and was written to OUT, else the reason."""
    s = Path(saved).read_text(encoding="utf-8")
    i, j = s.find("@@JSON_BEGIN@@"), s.find("@@JSON_END@@")
    if i < 0 or j < i:
        return "the markers are missing or the result was cut: ask for less in one call"
    body = s[i + len("@@JSON_BEGIN@@"):j].strip()
    m = re.search(r',"_h":"([0-9a-f]{8})"\}$', body)
    if not m:
        return "the payload has no _h: end the recipe with the lines of references/codex-save.md section 4"
    if text_hash(body[:m.start()] + "}") != m.group(1):
        return "checksum FAILED: the text differs from what the service printed. Pull it again; never fix it by hand"
    json.loads(body)
    Path(out).write_text(body + "\n", encoding="utf-8")
    return None


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    f = sub.add_parser("finish")
    f.add_argument("part"); f.add_argument("dest")
    f.add_argument("--chars", type=int, required=True); f.add_argument("--hash", required=True)
    f.add_argument("--tool"); f.add_argument("--args")
    c = sub.add_parser("check"); c.add_argument("dest")
    t = sub.add_parser("text"); t.add_argument("saved"); t.add_argument("out")
    a = ap.parse_args(argv)
    if a.cmd == "finish":
        why = finish(a.part, a.dest, a.chars, a.hash, a.tool, a.args)
        print("NOT SAVED: %s" % why if why else "saved %s (%d characters, hash %s)" % (a.dest, a.chars, a.hash))
        return 2 if why else 0
    if a.cmd == "text":
        why = from_text(a.saved, a.out)
        print("REFUSED: %s" % why if why else "ok %s (hash checked)" % a.out)
        return 2 if why else 0
    rec, why = check(a.dest)
    print("NOT OK: %s" % why if why else "ok %s (%d characters)" % (a.dest, rec["chars"]))
    return 2 if why else 0


if __name__ == "__main__":
    sys.exit(main())
