#!/usr/bin/env python3
"""Independent audit helpers (references/independent-audit.md). Each command prints one or a few
lines; details go to files.

  delivered WORKSPACE WORKBOOK
      Was WORKBOOK edited after the build? Compares its SHA-256 with the hash the workspace recorded
      at its last finalize (delivery.json) or build (build_manifest.json).
      Exit 0 = same file; 1 = EDITED (stop before filling and ask the analyst); 2 = no record.

  freeze AUDIT_DIR STEP AGENT FILE [FILE ...]
      Copy an agent's input files to AUDIT_DIR/STEP/input_AGENT/ and record their hashes in
      AUDIT_DIR/frozen_inputs.json. The agent reads only the copies.
  verify-frozen AUDIT_DIR [AGENT]
      Re-hash the frozen copies; exit 1 if any copy changed after the agent was dispatched.

  census AUDIT_DIR PLAN.json CENSUS.jsonl [CENSUS.jsonl ...]
      Which census documents are missing from the build's document plan. Documents are compared
      by document type and period (and date), not by URL: one document often has several URLs.
      Writes AUDIT_DIR/missing_docs.md and missing_docs.jsonl.

  double-entry AUDIT_DIR NAME FIRST.jsonl SECOND.jsonl
      Compare two independent captures of the same figures (step A5). Records pair by
      (sheet, row, period) when both carry them, else by (doc_id, locator, caption, period).
      Writes AUDIT_DIR/double_entry_NAME.jsonl with agree / disagree / only_first / only_second.
      Exit 1 when anything disagrees or is captured only once.
"""
import datetime as dt
import hashlib
import json
import os
import re
import shutil
import sys
from pathlib import Path


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _read(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _jsonl(path):
    out = []
    for ln in Path(path).read_text(encoding="utf-8").splitlines():
        ln = ln.strip()
        if ln:
            try:
                out.append(json.loads(ln))
            except json.JSONDecodeError:
                pass
    return out


# ---------------------------------------------------------------- delivered
def recorded_hash(workspace):
    ws = Path(workspace)
    st = ws / "raw" / "pipeline_state.json"
    if not st.exists():
        return None, "no raw/pipeline_state.json (the workspace was never built)"
    run = Path(_read(st)["run"])
    run = run if run.is_absolute() else ws / run
    for name in ("delivery.json", "build_manifest.json"):
        p = run / name
        if p.exists():
            h = _read(p).get("workbook_sha256")
            if h:
                return h, "%s/%s" % (run.name, name)
    return None, "no workbook hash in %s" % run


def cmd_delivered(workspace, workbook):
    rec, where = recorded_hash(workspace)
    actual = sha256(workbook)
    if rec is None:
        print("NO RECORD: %s. Treat the workbook as edited: ask the analyst before filling." % where)
        return 2
    if rec == actual:
        print("SAME FILE: the workbook is the one the workspace built (%s). Fill through the pipeline." % where)
        return 0
    print("EDITED: workbook %s… differs from the build's %s… (%s). Stop before the fill step and ask the analyst: "
          "(a) move the hand edits into the workspace and rebuild, or (b) fill a copy of this workbook with a "
          "change log. Record the choice in STATE.md." % (actual[:12], rec[:12], where))
    return 1


# ---------------------------------------------------------------- freeze
def cmd_freeze(aud, step, agent, files):
    aud = Path(aud)
    dest = aud / step / ("input_%s" % agent)
    dest.mkdir(parents=True, exist_ok=True)
    reg_path = aud / "frozen_inputs.json"
    reg = _read(reg_path) if reg_path.exists() else {"agents": {}}
    entries = []
    for f in files:
        src = Path(f)
        if not src.is_file():
            print("MISSING input: %s" % f)
            return 2
        target = dest / src.name
        if target.exists() and sha256(target) != sha256(src):
            print("REFUSED: %s already frozen with different content; use a new agent name" % target)
            return 1
        shutil.copy2(src, target)
        entries.append({"source": str(src), "copy": str(target.relative_to(aud)), "sha256": sha256(target)})
    reg["agents"][agent] = {"step": step, "frozen_at": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                            "files": entries}
    reg_path.write_text(json.dumps(reg, indent=2, ensure_ascii=False), encoding="utf-8")
    print("FROZEN %d file(s) for %s in %s" % (len(entries), agent, dest.relative_to(aud)))
    return 0


def cmd_verify_frozen(aud, agent=None):
    aud = Path(aud)
    reg = _read(aud / "frozen_inputs.json")
    bad = []
    for name, a in reg["agents"].items():
        if agent and name != agent:
            continue
        for e in a["files"]:
            p = aud / e["copy"]
            if not p.is_file() or sha256(p) != e["sha256"]:
                bad.append("%s: %s" % (name, e["copy"]))
    if bad:
        print("CHANGED after dispatch (results of these agents are not reliable): " + "; ".join(bad))
        return 1
    print("frozen inputs unchanged")
    return 0


# ---------------------------------------------------------------- census
TYPE_RULES = [
    ("transcript", r"transcript|conference call|earnings call"),
    ("investor_day", r"investor day|capital markets day|analyst day|investor conference"),
    ("release", r"release|results announcement"),
    ("nongaap_reconciliation", r"non-?gaap|reconciliation"),
    ("deck", r"deck|slides|presentation|supplemental information"),
    ("supplement", r"supplement|data workbook|fact ?book|fact sheet|financial tables"),
    ("exhibit", r"\bexhibit\b|\bex-\d"),
    ("annual_report", r"10-k|annual report|20-f|universal registration document"),
    ("interim_report", r"10-q|quarterly report|interim report|half-year report|6-k"),
    ("current_report", r"8-k"),
    ("registration", r"form 10\b|s-1|s-4|f-1|prospectus"),
    ("letter", r"letter"),
    ("monthly_release", r"monthly|traffic"),
]
PERIOD = re.compile(r"^(FY\d{4}|[1-4]Q\d{2})$")


GIVEN = {"annual report": "annual_report", "interim report": "interim_report", "release": "release", "deck": "deck", "supplement": "supplement",
         "transcript": "transcript", "investor day": "investor_day"}      # the types a census brief asks for


def doc_type(*texts):
    if str(texts[0] or "").strip().lower() in GIVEN:              # "Supplemental slides 4Q22 earnings call" is a supplement when the reader says so
        return GIVEN[str(texts[0]).strip().lower()]
    t = " ".join(str(x or "") for x in texts).lower()
    if re.search(r"99\.1", t) and re.search(r"earnings|results|quarter", t):
        return "release"
    if re.search(r"exhibit 13\b", t):
        return "annual_report"
    for name, pat in TYPE_RULES:
        if re.search(pat, t):
            return name
    return "other"


def _periods(xs):
    return {str(x).strip().upper() for x in (xs or []) if PERIOD.match(str(x).strip().upper())}


def _date(s):
    try:
        return dt.date.fromisoformat(str(s)[:10])
    except ValueError:
        return None


def cmd_census(aud, plan_path, census_paths):
    plan = _read(plan_path).get("documents", [])
    pl = [{"id": d.get("id"), "type": doc_type(d.get("category"), d.get("title")),
           "periods": _periods(d.get("periods")), "date": _date(d.get("filed") or d.get("date") or ""),
           "url": (d.get("url") or "").rstrip("/")} for d in plan]
    rows, missing = [], []
    for cp in census_paths:
        for c in _jsonl(cp):
            ct = doc_type(c.get("type"), c.get("title"))
            cper = _periods(c.get("periods_covered") or c.get("periods"))
            cdate = _date(c.get("date") or "")
            curl = (c.get("url") or "").rstrip("/")
            hit = None
            for p in pl:
                if curl.lower().startswith("http") and curl == p["url"]:      # "TBD" is not an address
                    hit = p; break
                if p["type"] != ct:
                    continue
                close = cdate is None or p["date"] is None or abs((cdate - p["date"]).days) <= 45
                if cper and p["periods"] and (cper & p["periods"]) and close:
                    hit = p; break
                if (not cper or not p["periods"]) and cdate and p["date"] and abs((cdate - p["date"]).days) <= 7:
                    hit = p; break
            row = {"doc_id": c.get("doc_id"), "type": ct, "census_type": c.get("type"), "date": c.get("date"),
                   "periods": sorted(cper), "title": c.get("title"), "url": c.get("url"),
                   "in_plan": bool(hit), "plan_id": hit["id"] if hit else None}
            rows.append(row)
            if not hit:
                missing.append(row)
    aud = Path(aud)
    with open(aud / "missing_docs.jsonl", "w", encoding="utf-8") as f:
        for r in missing:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    with open(aud / "missing_docs.md", "w", encoding="utf-8") as f:
        f.write("Census documents compared with the build's document plan by document type and period "
                "(date within 45 days; URL only as a tie-breaker).\n\n"
                "| in plan | plan id | census doc | type | date | periods | title |\n|---|---|---|---|---|---|---|\n")
        for r in rows:
            f.write("| %s | %s | %s | %s | %s | %s | %s |\n" % (
                "yes" if r["in_plan"] else "NO", r["plan_id"] or "", r["doc_id"], r["type"], r["date"],
                ",".join(r["periods"]), str(r["title"] or "")[:80].replace("|", "/")))
    print("census documents: %d | in plan: %d | missing from plan: %d (missing_docs.md)" % (
        len(rows), len(rows) - len(missing), len(missing)))
    return 0


# ---------------------------------------------------------------- double entry
def _key(r):
    if r.get("sheet") and r.get("row") is not None and r.get("period"):
        return ("cell", str(r["sheet"]), int(r["row"]), str(r["period"]))
    return ("doc", str(r.get("doc_id")), str(r.get("locator")), str(r.get("caption")), str(r.get("period")))


def _dec(r):
    m = re.search(r"\d[\d,]*\.(\d+)", str(r.get("value_printed") or r.get("value") or ""))
    return len(m.group(1)) if m else 0


def cmd_double_entry(aud, name, first, second):
    a = {_key(r): r for r in _jsonl(first)}
    b = {_key(r): r for r in _jsonl(second)}
    out, counts = [], {"agree": 0, "disagree": 0, "only_first": 0, "only_second": 0}
    for k in sorted(set(a) | set(b), key=str):
        ra, rb = a.get(k), b.get(k)
        if ra is None or rb is None:
            st = "only_second" if ra is None else "only_first"
        else:
            try:
                va, vb = float(ra.get("value")), float(rb.get("value"))
                tol = 0.5 * 10 ** -min(_dec(ra), _dec(rb)) + 1e-9
                st = "agree" if abs(va - vb) <= tol else "disagree"
            except (TypeError, ValueError):
                st = "agree" if str(ra.get("value")) == str(rb.get("value")) else "disagree"
        counts[st] += 1
        out.append({"status": st, "key": list(k), "first": ra and ra.get("value"), "second": rb and rb.get("value"),
                    "locator": (ra or rb).get("locator"), "doc_id": (ra or rb).get("doc_id")})
    with open(Path(aud) / ("double_entry_%s.jsonl" % name), "w", encoding="utf-8") as f:
        for x in out:
            f.write(json.dumps(x, ensure_ascii=False) + "\n")
    print("double entry %s: agree %d | disagree %d | only first %d | only second %d" % (
        name, counts["agree"], counts["disagree"], counts["only_first"], counts["only_second"]))
    return 0 if counts["disagree"] == counts["only_first"] == counts["only_second"] == 0 else 1


def main(argv):
    if len(argv) < 2 or argv[1] in ("-h", "--help"):
        print(__doc__)
        return 0
    cmd, args = argv[1], argv[2:]
    if cmd == "delivered" and len(args) == 2:
        return cmd_delivered(*args)
    if cmd == "freeze" and len(args) >= 4:
        return cmd_freeze(args[0], args[1], args[2], args[3:])
    if cmd == "verify-frozen" and len(args) in (1, 2):
        return cmd_verify_frozen(*args)
    if cmd == "census" and len(args) >= 3:
        return cmd_census(args[0], args[1], args[2:])
    if cmd == "double-entry" and len(args) == 4:
        return cmd_double_entry(*args)
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
