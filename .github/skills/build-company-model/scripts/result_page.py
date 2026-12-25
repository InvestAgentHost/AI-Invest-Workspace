#!/usr/bin/env python3
"""One page that names every check of a build, its result and what is open: RUN/RESULT.md.

  result_page.py WORKSPACE RUN

model_pipeline.py writes it after every build and every evidence refresh. Read it instead of the logs.
Nothing is a pass on this page unless its check exited 0 and says pass.
"""
import json
import sys
from pathlib import Path

NAMES = {
    ("build_workbook.py", ""): "Workbook written",
    ("grid_audit_sheet", ""): "Blank-cell reasons shown in the workbook",
    ("verify_model.py", ""): "Formulas give the stored values",
    ("model_values.py", ""): "Values exported for other skills",
    ("workbook_check.py", ""): "Saved workbook equals the model; recalculation clean",
    ("coverage_check.py", "kpi"): "Every planned KPI has a result",
    ("coverage_check.py", "note"): "Every planned note line has a result",
    ("cell_mapping_check.py", ""): "Every cell equals its recorded source value",
    ("grid_audit.py", ""): "Every blank cell has a reason",
    ("blank_recheck.py", ""): "Blanks one reader called \"before the first\" or \"after the last\" disclosure were searched again",
    ("store_results.py", ""): "Results stored beside the formulas for previews",
    ("disclosure_inventory.py", ""): "Every printed row and repeated sentence is in the model or decided",
    ("schedules.py", ""): "Every schedule the company prints is in the model or left out for an allowed reason",
    ("pictures.py", ""): "Every chart picture in the documents was looked at",
    ("document_types.py", ""): "Every kind of document is in the plan for every period",
    ("required_items.py", ""): "Standard items (dividends, share count, debt, leases ...) are present",
}


def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8")) if Path(path).is_file() else {}


def folder_of(run, check):
    return (Path(run) / check["log"]).parent


def detail(run, check):
    """What is open in one check, in numbers."""
    base = folder_of(run, check)
    s = check["script"]
    if s == "grid_audit.py":
        g = read(base / "grid_audit.json")
        if g:
            return (f"{g['populated']:,} of {g['grid_cells']:,} cells filled; {g['explained']:,} blanks explained; "
                    f"{g['unresolved_total']:,} open; {len(g.get('invalid_entries', []))} invalid reasons; "
                    f"{len(g.get('split_rows_unacknowledged', []))} split rows")
    if s == "disclosure_inventory.py":
        d = read(base / "disclosure_inventory.json")
        if d:
            return (f"{d['unresolved']:,} open items in {d.get('unresolved_tables', 0)} tables and the text; "
                    f"{len(d.get('fillable_blanks', []))} blanks a document prints a number for; "
                    f"{len(d.get('value_differs', []))} values no document prints; "
                    f"{d.get('exclusions_without_home', 0)} exclusions name no row; "
                    f"{len(d.get('documents_unreadable', []))} documents without a readable table")
    if s == "blank_recheck.py":
        d = read(base / "blank_recheck.json")
        if d:
            gone = ["%s, %s %s (%s)" % (x["sheet"], x["label"][:40], x["period"], x["doc_id"]) for x in d["places"] if x["state"] == "open"]
            return "%d cells searched again; %d places print a number: %d open, %d settled%s%s" % (
                d["cells_searched_again"], len(d["places"]), d["open"], d["settled"], "; first: " + "; ".join(gone[:4]) if gone else "",
                "; " + d["invalid"][0] if d["invalid"] else "")
    if s == "schedules.py":
        d = read(base / "schedules.json")
        if d:
            gone = [x["name"][:50] for x in d.get("schedules", []) if x["state"] in ("missing", "undecided")]
            return ("; ".join(x for x in (
                "%d missing" % d["missing"] if d.get("missing") else "", "%d without a decision" % d["undecided"] if d.get("undecided") else "",
                "%d decisions not allowed" % len(d["not_allowed"]) if d.get("not_allowed") else "", "first: " + ", ".join(gone[:5]) if gone else "") if x))
    if s == "pictures.py":
        d = read(base / "pictures.json")
        if d:
            return "%d pictures: %d looked at (%d with numbers), %d open, %d unreachable, %d unreadable%s%s" % (
                d["pictures"] - d["decoration"] - d["same_picture"], d["settled"], d["with_numbers"], d["open"], d["unreachable"], d["unreadable"],
                "; run pictures.py merge again" if d["merge_again"] else "",
                "; nobody can see the pictures of " + ", ".join(d["documents_not_seen"][:6]) if d["documents_not_seen"] else "")
    if s == "document_types.py":
        d = read(base / "document_types.json")
        if d:
            return "; ".join(["missing %s: %s" % (k, ", ".join(v[:8]) + (" ..." if len(v) > 8 else "")) for k, v in d["missing"].items()] + d["invalid"][:3]
                             + ["not obtained (%s): %s" % (k, ", ".join(v[:8])) for k, v in d["not_obtained"].items()])
    if s == "required_items.py":
        r = read(base / "required_items.json")
        if r:
            gone = [i["name"] for i in r["items"] if i["state"] == "missing"]
            part = [i["name"] for i in r["items"] if i["state"] == "partly"]
            return ("missing: " + "; ".join(gone) if gone else "none missing") + ("; partly filled: " + "; ".join(part) if part else "")
    log = Path(run) / check["log"]
    lines = [ln.strip() for ln in log.read_text(encoding="utf-8", errors="replace").splitlines() if ln.strip()] if log.is_file() else []
    if check.get("state") == "pass":
        return ""
    for ln in reversed(lines):                     # coverage_check prints its reasons as one JSON line
        if ln.startswith("GATES:"):
            try:
                gates = json.loads(ln[len("GATES:"):])
            except ValueError:
                break
            told = [str(x) for x in gates.get("limitations", [])] or \
                [k for k, v in gates.get("gates", {}).items() if v not in ("pass", "not_applicable")]
            return "; ".join(told)[:400]
    bad = [ln for ln in lines if any(w in ln.lower() for w in ("fail", "error", "missing", "blocked", "pending", "mismatch", "timeout"))]
    return " / ".join(x[:160] for x in (bad or lines)[:3])


def open_questions(root):
    p = Path(root) / "raw" / "open_questions.json"
    return [q for q in read(p).get("questions", []) if q.get("status", "open") != "closed"]


def feed_line(root):
    """Which data feeds checked this model, and which refused or were never pulled."""
    s = read(Path(root) / "raw" / "feeds" / "status.json")
    if not s:
        return "Data feeds: none pulled; every number was read by an agent"
    told = ["%s %s%s" % (k, v["status"], " (%s)" % v["why"][:120] if v.get("why") else "") for k, v in s.items()]
    late = " TELL THE ANALYST: a feed refused; calls or release figures may be missing." if any(v["status"] == "refused" for v in s.values()) else ""
    return "Data feeds: " + "; ".join(told) + "." + late


def write_result(root, run, manifest):
    root, run = Path(root), Path(run)
    rows, bad = [], []
    for c in manifest["checks"]:
        part = "note" if "note_coverage" in c.get("log", "") else "kpi" if c["script"] == "coverage_check.py" else ""
        name = NAMES.get((c["script"], part), c["script"])
        state = c.get("state") or ("pass" if c["exit_code"] == 0 else "fail")
        text = detail(run, c)
        rows.append((state, name, text, c.get("log", "")))
        if state != "pass":
            bad.append(name)
    import row_fill
    told, clean = row_fill.summary(root)
    if not told.endswith("not used"):              # finalize refuses open numbers, so they count here too
        rows.append(("pass" if clean else "blocked", "Every number a script filled is accepted or rejected", "" if clean else told, "raw/row_fill"))
        if not clean:
            bad.append(rows[-1][1])
    asked = open_questions(root)
    off_grid = read(root / "raw" / "off_grid_series.json").get("series", [])
    inv = next((read(folder_of(run, c) / "disclosure_inventory.json") for c in manifest["checks"]
                if c["script"] == "disclosure_inventory.py"), {})
    from schedules import headline
    listed = next((read(folder_of(run, c) / "schedules.json") for c in manifest["checks"] if c["script"] == "schedules.py"), {})
    left_out = [r for r in inv.get("candidates", []) if r.get("status") == "excluded" and len(r.get("periods", [])) >= 3
                and not (r.get("decision") or {}).get("schedule") and (r.get("decision") or {}).get("reason_code") not in
                ("duplicate", "statement_line", "other_schedule")]
    lines = [f"# Build result: {manifest['status']}", "", headline(listed), "",
             f"{len(rows) - len(bad)} of {len(rows)} checks pass." + (" NOT passing: " + "; ".join(bad) + "." if bad else ""), "",
             "| Result | Check | What is open | Log |", "|---|---|---|---|"]
    order = {"fail": 0, "blocked": 1, "limited": 2, "pass": 3}
    for state, name, text, log in sorted(rows, key=lambda r: order.get(r[0], 0)):
        lines.append("| %s | %s | %s | %s |" % (state.upper() if state != "pass" else "pass", name,
                                                text.replace("|", "/").replace("\n", " "), log))
    lines += ["", f"Open questions of the assembling agents: {len(asked)}"
              + ("" if not asked else " (raw/open_questions.json; every one needs an answer before delivery)")]
    lines += [f"- {q.get('by', '?')}: {str(q.get('question', ''))[:200]}" for q in asked[:20]]
    lines += ["", feed_line(root), "", told]
    lines += ["", f"Series captured for periods that are not columns of the workbook (trailing twelve months): {len(off_grid)}"
              + (" (raw/off_grid_series.json; the ratios among them need their own row)" if off_grid else "")]
    calls = listed.get("close_calls", 0)
    lines += ["", f"Left out although the company prints it again and again: {listed.get('left_out', 0)} schedules and {len(left_out)} single items; "
              f"close calls that are in: {calls}" + (" (one list for the analyst: raw/exclusions_for_analyst.md)" if left_out or calls or listed.get("left_out") else ""), ""]
    (run / "RESULT.md").write_text("\n".join(lines), encoding="utf-8")
    return {"result_page": str(run / "RESULT.md"), "checks_not_passing": bad}


def main(argv=None):
    argv = argv if argv is not None else sys.argv[1:]
    if len(argv) != 2 or argv[0].startswith("-"):
        print(__doc__)
        return 0 if argv[:1] in (["-h"], ["--help"]) else 2
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from model_pipeline import effective_manifest
    print(json.dumps(write_result(argv[0], argv[1], effective_manifest(argv[1]))))
    return 0


if __name__ == "__main__":
    sys.exit(main())
