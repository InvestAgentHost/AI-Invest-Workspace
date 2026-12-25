#!/usr/bin/env python3
"""Count check for research-agent output files (shared-rules §3).

Usage:
    python3 scripts/count_check.py raw/
    python3 scripts/count_check.py raw/kpi-filings.md raw/values_a1.jsonl

Restores the installed helper's semantics (finding F6) and keeps the
directory/CSV support:
  * .md   — data rows = markdown-table data rows (header/separator
            excluded) + list items (`-`, `*`, `1.` lines). A file with
            headings but ZERO data rows FAILS. A failed-documents
            marker with real entries ("failed: <docs>" other than
            "none", or a "Failed documents" section with entries)
            FAILS and is reported, so a partial agent run cannot pass
            the count check silently.
  * .json — parsed: a top-level array counts its records; an object
            counts the list under its first of records/cells/metrics/
            documents/rows. Zero records FAILS ([] fails). Unparseable
            JSON FAILS.
  * .jsonl— one JSON record per line; blank lines ignored; any
            unparseable line FAILS; zero records FAILS.
  * .csv  — data rows = nonempty lines minus one header; zero FAILS.
  * empty or missing files FAIL.

Exit code: 0 = every file has data rows and no failed documents;
1 = any failure. Compare printed counts to each agent's receipt
("rows: <n>"): a count far below the receipt means the output did not
land — re-run that ONE agent.
"""
import json
import re
import sys
from pathlib import Path

SEP_CHARS = set("|-: \t")
LIST_RE = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+\S")
FAIL_INLINE_RE = re.compile(r"(?im)^.*\bfailed(?:\s+documents)?\s*:\s*(.+)$")
FAIL_HEAD_RE = re.compile(r"(?im)^#{0,6}\s*failed\s+documents\b.*$")
JSON_LIST_KEYS = ("records", "cells", "metrics", "documents", "rows")


def md_counts(lines):
    tables = table_rows = list_items = 0
    in_table = False
    row_index = 0
    for line in lines:
        s = line.strip()
        is_pipe = s.startswith("|")
        if is_pipe and s:
            if not in_table:
                in_table, tables, row_index = True, tables + 1, 0
            row_index += 1
            if row_index == 1 or set(s) <= SEP_CHARS:
                continue
            table_rows += 1
        else:
            in_table = False
            if LIST_RE.match(line) and not re.match(r"^\s*(?:[-*+]|\d+[.)])\s+failed(?:\s+documents)?\s*:", line, re.I):
                list_items += 1
    return tables, table_rows, list_items


def failed_docs(text):
    """Return the list of reported failed documents (empty if none)."""
    found = []
    for m in FAIL_INLINE_RE.finditer(text):
        payload = m.group(1).strip().rstrip(".")
        payload = re.split(r"\s*\|\s*", payload)[0].strip()
        if payload and payload.lower() not in ("none", "none.", "-", "n/a", "0", "[]", "no", "nil"):
            found.append(payload)
    for m in FAIL_HEAD_RE.finditer(text):
        tail = text[m.end():].splitlines()[1:]
        seen_content = False
        for line in tail[:20]:
            if not line.strip():
                if seen_content:
                    break          # blank AFTER entries ends the section
                continue           # skip leading blank lines
            if line.lstrip().startswith("#"):
                break              # next heading ends the section
            entry = line.strip().lstrip("-*+ ").strip()
            if entry and entry.lower() not in ("none", "none."):
                found.append(entry)
                seen_content = True
            elif entry:
                seen_content = True
    return found


def check_file(path):
    """Return (ok, description)."""
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError as e:
        return False, f"unreadable ({e})"
    lines = text.splitlines()
    nonempty = sum(1 for l in lines if l.strip())
    suffix = path.suffix.lower()

    if suffix == ".json":
        try:
            data = json.loads(text) if text.strip() else None
        except json.JSONDecodeError as e:
            return False, f"invalid JSON ({e})"
        if isinstance(data, list):
            n = len(data)
        elif isinstance(data, dict):
            n = None
            for k in JSON_LIST_KEYS:
                if isinstance(data.get(k), list):
                    n = len(data[k])
                    break
            if n is None:
                # an object with no record list (e.g. {"status": "error"})
                # is not a result set: zero records, never one
                n = 0
            if str(data.get("status", "")).lower() in ("error", "failed", "fail", "timeout"):
                return False, f"status {data.get('status')!r} reported in the JSON output"
        else:
            n = 0
        ok = n > 0
        return ok, f"rows: {n} (json records)"

    if suffix == ".jsonl":
        n = 0
        for i, line in enumerate(lines, 1):
            if not line.strip():
                continue
            try:
                json.loads(line)
                n += 1
            except json.JSONDecodeError:
                return False, f"invalid JSONL at line {i}"
        return n > 0, f"rows: {n} (jsonl records)"

    if suffix == ".csv":
        n = max(nonempty - 1, 0)
        return n > 0, f"rows: {n} (csv data rows)"

    # markdown / text
    tables, table_rows, list_items = md_counts(lines)
    data_rows = table_rows + list_items
    fdocs = failed_docs(text)
    desc = (f"tables: {tables} | table_rows: {table_rows} | "
            f"list_items: {list_items} | nonempty_lines: {nonempty}")
    if fdocs:
        return False, desc + " | FAILED DOCUMENTS: " + "; ".join(fdocs[:6])
    if nonempty == 0:
        return False, desc + " | empty file"
    # A supported no-disclosure CONCLUSION is a valid, completed research
    # result — not an empty task to re-run. The marker alone is NOT
    # enough: the file must carry a "reviewed:" line and a "Conclusion:"
    # line, each with its content after the colon ON THE SAME LINE.
    # Line-bounded on purpose: [ \t] (never \s) between the field name
    # and its content, so an empty field can never consume the newline
    # and swallow the NEXT line (e.g. the Conclusion line) as its own
    # content. No fallback to lists or tables elsewhere in the file —
    # this script only checks that both fields are present and
    # nonempty; whether the sources genuinely support the conclusion
    # is the research agent's responsibility.
    if re.search(r"(?im)^[ \t]*(?:#+[ \t]*)?"
                 r"completed[_ \t-]no[_ \t-]disclosure\b", text):
        reviewed = re.search(
            r"(?im)^[ \t]*(?:[-*+][ \t]+)?reviewed[ \t]*:[ \t]*(\S.*)$",
            text)
        conclusion = re.search(
            r"(?im)^[ \t]*(?:[-*+][ \t]+)?conclusion[ \t]*:[ \t]*(\S.*)$",
            text)
        if reviewed and conclusion:
            return True, desc + " | completed_no_disclosure (supported: " \
                "reviewed sources + conclusion recorded)"
        missing_bits = []
        if not reviewed:
            missing_bits.append("no source content on the 'reviewed:' "
                                "line itself")
        if not conclusion:
            missing_bits.append("no content on the 'Conclusion:' line "
                                "itself")
        return False, desc + " | completed_no_disclosure REJECTED: " \
            + " and ".join(missing_bits)
    if data_rows == 0:
        return False, desc + " | zero data rows (heading-only output)"
    return True, desc


def main(argv):
    if len(argv) < 2:
        print(__doc__)
        return 2
    targets, missing = [], []
    for arg in argv[1:]:
        p = Path(arg)
        if p.is_dir():
            targets.extend(sorted(
                f for f in p.rglob("*")
                if f.is_file()
                and f.suffix.lower() in (".md", ".csv", ".json", ".jsonl")))
        elif p.is_file():
            targets.append(p)
        else:
            missing.append(arg)
    ok_all = True
    for path in targets:
        ok, desc = check_file(path)
        print(f"{'OK  ' if ok else 'FAIL'} {path} | {desc}")
        ok_all &= ok
    for arg in missing:
        print(f"FAIL {arg} | MISSING")
        ok_all = False
    print(f"checked: {len(targets)} file(s), missing: {len(missing)}")
    return 0 if ok_all else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
