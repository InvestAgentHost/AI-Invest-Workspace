#!/usr/bin/env python3
"""browser_payload.py - turn a saved browser or connector tool result into a file in the workspace.

The browser snippets in references/data-routes.md print one payload between @@TEXT_BEGIN@@ ... @@TEXT_END@@
(or @@JSON_BEGIN@@ ... @@JSON_END@@) and pad it past the tool's size limit, so the harness saves the result
to a file and returns its path. This script takes the payload out of that file, so no number is ever copied
by hand from a tool result. Same code as `fiscal_data.py extract` in the company-deep-dive skill.

  python3 -I browser_payload.py <saved tool-result file> <out file>            first slice of a document
  python3 -I browser_payload.py <saved tool-result file> <out file> --append   next slices (#CHUNK k/n)
  python3 -I browser_payload.py <saved tool-result file> <out dir> --split     several '#DOC <name>' documents

Then cache the text with `model_pipeline.py cache WORKSPACE --doc-id <id> --file <out> --parsed <out>`.
"""
import argparse
import json
import os
import re
import sys

MARKS = (("@@JSON_BEGIN@@", "@@JSON_END@@"), ("@@TEXT_BEGIN@@", "@@TEXT_END@@"))


def _unwrap(raw):
    """Return the text content of a saved tool result (plain text, or a JSON array of {type,text})."""
    s = raw
    t = s.lstrip()
    if t.startswith("["):
        try:
            arr = json.loads(t)
            s = "".join(x.get("text", "") for x in arr if isinstance(x, dict))
        except json.JSONDecodeError:
            pass
    # a javascript_tool result is a JSON-encoded string: decode it once
    t = s.strip()
    if t.startswith('"'):
        try:
            s, _end = json.JSONDecoder().raw_decode(t)   # the bridge appends tab context after the string
        except json.JSONDecodeError:
            pass
    return s


def _clean(text):
    """Normalise non-breaking and other odd spaces so regex searches and number parsing work."""
    return (text.replace("\u00a0", " ").replace("\u2009", " ").replace("\u202f", " ")
            .replace("\u200b", ""))


def extract(path, out, append=False, split=False):
    raw = open(path, encoding="utf-8").read()
    s = _unwrap(raw)
    for b, e in MARKS:
        i, j = s.find(b), s.find(e)
        if i >= 0 and j < 0:
            sys.exit("the payload has a begin marker but no end marker: the tool truncated it. Pull smaller "
                     "slices (browser: at most 200,000 characters per call)")
        if i >= 0 and j > i:
            payload = s[i + len(b): j]
            if b.startswith("@@TEXT"):
                payload = _clean(payload)
            if split:
                return _split_docs(payload, out, append)
            chunk = None
            if payload.startswith("#CHUNK "):
                nl = payload.find("\n")
                chunk, payload = payload[:nl], payload[nl + 1:]
            mode = "a" if append else "w"
            if b.startswith("@@JSON"):
                _check_sum(payload)
            with open(out, mode, encoding="utf-8") as f:
                f.write(payload)
            print(json.dumps({"out": out, "chars": len(payload), "kind": "json" if b.startswith("@@JSON") else "text",
                              "appended": append, "chunk": chunk}))
            return payload
    sys.exit(f"no @@..._BEGIN@@ marker found in {path}: was the payload printed with the recipe's markers?")


def _numsum(o):
    if isinstance(o, bool):
        return 0.0
    if isinstance(o, (int, float)):
        return float(o)
    if isinstance(o, dict):
        return sum(_numsum(v) for k, v in o.items() if k not in ("_sum", "_n"))
    if isinstance(o, list):
        return sum(_numsum(v) for v in o)
    return 0.0


def _check_sum(payload):
    """If the payload carries "_sum" (the sum of every number in it, added by the recipe), recompute it.
    This catches a payload that was copied by hand from a tool result (Codex) and changed on the way."""
    try:
        d = json.loads(payload)
    except json.JSONDecodeError as e:
        sys.exit(f"the JSON payload does not parse ({e}): was it cut off or copied wrongly?")
    if isinstance(d, dict) and "_sum" in d:
        got = _numsum(d)
        if abs(got - d["_sum"]) > 1e-6 * max(1.0, abs(d["_sum"])):
            sys.exit(f"checksum FAILED: numbers sum to {got!r}, recipe said {d['_sum']!r}. The payload was changed "
                     f"between the tool and the file. Pull it again; do not use this file.")
        print(json.dumps({"checksum": "ok", "sum": got}))


def _split_docs(payload, outdir, append):
    """--split: the payload holds several documents, each starting with a line '#DOC <file name>'
    (optionally followed by '#CHUNK k/n ...'). Write each one to <outdir>/<file name>."""
    os.makedirs(outdir, exist_ok=True)
    parts = re.split(r"(?m)^#DOC (\S+)[^\n]*\n", payload)
    if len(parts) < 3:
        sys.exit("--split: no '#DOC <name>' lines found in the payload")
    made = []
    for name, body in zip(parts[1::2], parts[2::2]):
        name = os.path.basename(name)
        chunk = None
        if body.startswith("#CHUNK "):
            nl = body.find("\n")
            chunk, body = body[:nl], body[nl + 1:]
        with open(os.path.join(outdir, name), "a" if append else "w", encoding="utf-8") as f:
            f.write(body)
        made.append({"file": name, "chars": len(body), "chunk": chunk,
                     "more_chunks": bool(chunk and re.search(r"#CHUNK (\d+)/(\d+)", chunk) and
                                       re.search(r"#CHUNK (\d+)/(\d+)", chunk).group(1) !=
                                       re.search(r"#CHUNK (\d+)/(\d+)", chunk).group(2))})
    print(json.dumps({"outdir": outdir, "docs": made}, indent=1))
    return payload


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("saved")
    ap.add_argument("out")
    ap.add_argument("--append", action="store_true")
    ap.add_argument("--split", action="store_true")
    a = ap.parse_args()
    extract(a.saved, a.out, append=a.append, split=a.split)


if __name__ == "__main__":
    main()
