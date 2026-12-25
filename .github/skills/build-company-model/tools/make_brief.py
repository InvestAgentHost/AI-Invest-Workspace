#!/usr/bin/env python3
"""Write an agent's brief from the skill's own text, so the main session does not read or retype
the long templates (references/coordinator.md, "Briefs").

  python3 tools/make_brief.py write WORKSPACE --id ID --template 1A --slice FILE
        [--reference research-and-verify.md] [--outputs raw/ID.md,raw/observations/ID.jsonl]
        [--periods "FY2015-FY2025, 1Q24-3Q26"] [--note TEXT] [--job mechanical|checked|judgement] [--model main|sonnet|haiku]
  python3 tools/make_brief.py check WORKSPACE --id ID
  python3 tools/make_brief.py list [--reference research-and-verify.md]

write  Builds WORKSPACE/raw/briefs/ID.md from, in order: the constraints block of shared-rules.md
       section 2 (verbatim), the ONE template section named by --template (verbatim, found by its
       heading number or words in the given reference), the agent's slice (the file, verbatim), the
       period window, the files to write, and the one-line receipt format. Records the hashes of
       the reference text in raw/briefs/ID.json. Prints one line. Codex workers read the same file.
       Prints the model for the job (JOBS and MODEL below; coordinator.md, "Which model does which
       job") and records it: start the agent with that model. The template decides; --job or
       --model overrides. A slice that lists more than six documents and names no
       table or section is a WARN: the agent would read whole documents.
check  When a cheaper model's output is a PROBLEM twice, write the brief again with --model main.
       After the agent ends, by file type: a .md research note must have data rows (scripts/
       count_check.py); a note that lists failed documents is a WARN to act on (retry the
       document or mark it inaccessible), not a failure. A .json output must parse and hold
       something (layout parts, reason files and registers are objects, not record lists); a
       .jsonl output must have at least one record and no unparseable line. Prints one line;
       exit 1 only when an output is missing, empty, unparseable or a note has no data rows.
list   Prints the template headings that --template accepts.
"""
import argparse
import hashlib
import json
import re
import sys
from pathlib import Path

SKILL = Path(__file__).resolve().parents[1]
REFS = SKILL / "references"
RECEIPT = ("Your final message is ONE line and nothing else:\n"
           "`file: <path> | items: <n> | docs opened: <n> | docs failed: <list or none> | caveats: <one line>`\n"
           "Never put tables or values in the final message; they belong in your output files.")


def sha(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def constraints_block():
    lines = (REFS / "shared-rules.md").read_text(encoding="utf-8").splitlines()
    start = next(i for i, ln in enumerate(lines) if ln.startswith("**Constraints block"))
    block, seen = [], False
    for ln in lines[start + 1:]:
        if ln.startswith(">"):
            block.append(ln)
            seen = True
        elif seen and ln.strip() == "":
            break
        elif seen:
            break
    if not block:
        raise SystemExit("constraints block not found in shared-rules.md section 2")
    return "\n".join(block)


def headings(text):
    return [(i, len(m.group(1)), m.group(2).strip())
            for i, ln in enumerate(text.splitlines())
            for m in [re.match(r"^(#{2,4})\s+(.*)$", ln)] if m]


def find_section(text, name):
    """The section whose heading starts with NAME as a number ("1A", "5A", "Step A2") or, failing
    that, contains NAME as words. Exactly one heading must match."""
    hs = headings(text)
    key = name.strip().rstrip(".").lower()
    exact = [h for h in hs if re.match(r"^%s[.:)\s]" % re.escape(key), h[2].lower() + " ")]
    cand = exact or [h for h in hs if key in h[2].lower()]
    if len(cand) != 1:
        raise SystemExit("template %r matches %d headings: %s" % (name, len(cand), [h[2][:50] for h in cand][:6]))
    i, level, title = cand[0]
    lines = text.splitlines()
    end = len(lines)
    for j, lv, _ in hs:
        if j > i and lv <= level:
            end = j
            break
    return title, "\n".join(lines[i:end]).rstrip() + "\n"


# Which model does which job. The question is: if the agent is wrong, does something catch the error?
MODEL = {"mechanical": "haiku",      # a script or a written list checks the whole result
         "checked": "sonnet",        # a feed, a tie-out, a second reader or a sample checks the numbers
         "judgement": "main"}        # a wrong answer passes every script; "main" = the session's own model, name none
JOBS = {"0A": "judgement",           # one wrong row is wrong in every period
        "0P": "judgement", "0S": "judgement",   # charts: two readers check each other, but no cheaper model was tested on them
        "0B": "checked", "1A": "checked", "1B": "checked", "2": "checked", "3": "checked", "5A": "checked", "6": "checked",
        "1C": "judgement", "1D": "judgement", "1E": "judgement", "4": "judgement", "5": "judgement",
        "5R": "judgement"}                    # "not this row's number" passes every script


def job_of(a, title):
    """The kind of job of a template. Templates not named here are judgement."""
    if a.job:
        return a.job
    if "data-routes" in a.reference:                 # finding documents: the disclosure and census checks see a gap
        return "checked"
    if "data-schema" in a.reference and title.startswith("L3"):     # layout and visual check against a written list
        return "mechanical"
    m = re.match(r"^(\d[A-Z]?)[.:)\s]", title)
    return JOBS.get(m.group(1), "judgement") if m and "research-and-verify" in a.reference else "judgement"


def slice_warning(text):
    """Too many documents without a table, section or search named: the brief asks for whole-document reading."""
    docs = set(re.findall(r"\b(?:10-?[kq]|20-?f|rel|deck|call|ar|q[1-4]|invday|supp)[-_][\w.-]*\d[\w-]*", text, re.I))
    named = re.search(r"\bt\d+\b|--table|--grep|\bsections?\b|\bitem \d|\bnote \d|\bpages?\b|\bslides?\b", text, re.I)
    return "WARN: the slice names %d documents and no table, section or search" % len(docs) if len(docs) > 6 and not named else ""


def cmd_write(a):
    ws = Path(a.workspace)
    ref = REFS / a.reference
    text = ref.read_text(encoding="utf-8")
    title, section = find_section(text, a.template)
    cons = constraints_block()
    slice_text = Path(a.slice).read_text(encoding="utf-8")
    outputs = [o.strip() for o in (a.outputs or "raw/%s.md" % a.id).split(",") if o.strip()]
    parts = ["# Brief %s" % a.id, "",
             "## Constraints (shared-rules.md section 2, verbatim)", "", cons, "",
             "## Template: %s (%s, verbatim)" % (title, a.reference), "", section,
             "## Your assignment (verbatim)", "", slice_text.rstrip(), ""]
    if a.periods:
        parts += ["## Period window", "", a.periods, ""]
    if a.note:
        parts += ["## Note from the coordinator", "", a.note, ""]
    parts += ["## Files you must write (relative to the workspace)", ""] + ["- `%s`" % o for o in outputs] + \
             ["", "## Receipt", "", RECEIPT, ""]
    brief = "\n".join(parts)
    d = ws / "raw" / "briefs"
    d.mkdir(parents=True, exist_ok=True)
    (d / ("%s.md" % a.id)).write_text(brief, encoding="utf-8")
    job = job_of(a, title)
    model = a.model or MODEL[job]
    meta = {"id": a.id, "reference": a.reference, "template": title, "template_sha256": sha(section),
            "constraints_sha256": sha(cons), "slice": str(a.slice), "slice_sha256": sha(slice_text),
            "outputs": outputs, "brief_sha256": sha(brief), "job": job, "model": model}
    (d / ("%s.json" % a.id)).write_text(json.dumps(meta, indent=2, ensure_ascii=False), encoding="utf-8")
    print("brief raw/briefs/%s.md | template %s (%d lines) | outputs: %s | job: %s | model: %s" % (
        a.id, title[:50], section.count("\n"), ", ".join(outputs), job, "main (name no model)" if model == "main" else model))
    warn = slice_warning(slice_text)
    if warn:
        print(warn)
    return 0


def _check_json(p):
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except (ValueError, UnicodeDecodeError) as exc:
        return "PROBLEM", "unparseable JSON (%s)" % str(exc)[:60]
    if data in ({}, [], None, ""):
        return "PROBLEM", "empty JSON"
    if isinstance(data, dict) and str(data.get("status", "")).lower() in ("error", "failed", "fail", "timeout"):
        return "PROBLEM", "status %r reported in the JSON" % data.get("status")
    if isinstance(data, dict) and not any(v not in ({}, [], None, "") for v in data.values()):
        return "PROBLEM", "JSON object with only empty values"
    return "OK", ""


def _check_jsonl(p):
    n = 0
    for i, ln in enumerate(p.read_text(encoding="utf-8").splitlines(), 1):
        if not ln.strip():
            continue
        try:
            json.loads(ln)
        except ValueError:
            return "PROBLEM", "line %d does not parse" % i
        n += 1
    return ("OK", "") if n else ("PROBLEM", "no records")


def _check_md(p):
    sys.path.insert(0, str(SKILL / "scripts"))
    import count_check
    ok, desc = count_check.check_file(Path(p))
    if ok:
        return "OK", ""
    m = re.search(r"table_rows: (\d+) \| list_items: (\d+)", desc)
    rows = int(m.group(1)) + int(m.group(2)) if m else 0
    if "FAILED DOCUMENTS:" in desc and rows > 0:
        listed = desc.split("FAILED DOCUMENTS:", 1)[1].strip()
        if re.match(r"(?i)^\W*none\b", listed):   # "failed documents: none. Note for the host ..."
            return "OK", ""
        return "WARN", "failed documents listed: " + listed[:120]
    return "PROBLEM", desc.split(" | ")[-1][:120]


def cmd_check(a):
    ws = Path(a.workspace)
    meta = json.loads((ws / "raw" / "briefs" / ("%s.json" % a.id)).read_text(encoding="utf-8"))
    problems, warns = [], []
    for o in meta["outputs"]:
        p = ws / o
        if not p.is_file() or p.stat().st_size == 0:
            problems.append("%s missing or empty" % o)
            continue
        suffix = p.suffix.lower()
        kind, msg = (_check_json(p) if suffix == ".json" else _check_jsonl(p) if suffix == ".jsonl"
                     else _check_md(p) if suffix in (".md", ".txt") else ("OK", ""))
        if kind == "PROBLEM":
            problems.append("%s: %s" % (o, msg))
        elif kind == "WARN":
            warns.append("%s: %s" % (o, msg))
    if problems:
        print("%s: PROBLEM — %s%s" % (a.id, "; ".join(problems),
                                      " | a second failure: write the brief again with --model main" if meta.get("model", "main") != "main" else ""))
        return 1
    print("%s: OK — %d output file(s)%s" % (a.id, len(meta["outputs"]),
                                          (" | WARN " + "; ".join(warns)) if warns else ""))
    return 0


def cmd_list(a):
    text = (REFS / a.reference).read_text(encoding="utf-8")
    for _, level, title in headings(text):
        print("  " * (level - 2) + title[:90])
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    w = sub.add_parser("write")
    w.add_argument("workspace"); w.add_argument("--id", required=True); w.add_argument("--template", required=True)
    w.add_argument("--slice", required=True); w.add_argument("--reference", default="research-and-verify.md")
    w.add_argument("--outputs"); w.add_argument("--periods"); w.add_argument("--note")
    w.add_argument("--job", choices=tuple(MODEL))
    w.add_argument("--model", choices=("main", "sonnet", "haiku"))
    c = sub.add_parser("check")
    c.add_argument("workspace"); c.add_argument("--id", required=True)
    li = sub.add_parser("list")
    li.add_argument("--reference", default="research-and-verify.md")
    a = ap.parse_args(argv)
    if a.cmd == "write" and not re.match(r"^[A-Za-z0-9_.-]+$", a.id):
        ap.error("--id may hold letters, digits, '.', '_' and '-' only")
    return {"write": cmd_write, "check": cmd_check, "list": cmd_list}[a.cmd](a)


if __name__ == "__main__":
    sys.exit(main())
