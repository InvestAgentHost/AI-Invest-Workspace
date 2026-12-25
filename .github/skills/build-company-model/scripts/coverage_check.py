#!/usr/bin/env python3
"""Coverage gate — the three separated progress measures (shared-rules §7).

Usage:
    python3 scripts/coverage_check.py raw/ [--threshold 95]

Reads from the raw directory:
    document_plan.json : {"documents": [{"id", "category", "periods",
                          "url", "status": "reviewed|outstanding|inaccessible",
                          "reason"?}]}
    kpi_register.json  : {"metrics": [...]} — schema in shared-rules §5.
                         Every metric carries a UNIQUE stable "metric_id",
                         "kind", and (for actuals) its confirmed
                         "applicable_periods" with a "scope_basis".
    kpi_coverage.json  : {"cells": [...]} — schema in shared-rules §7.
                         Unique key (metric_id, period).

What it enforces (findings F1/F3/F4 of the 2026-09-10 review):
  * The EXPECTED cell set is built from the register's applicable_periods
    — never from whichever coverage records happen to exist. Missing
    expected cells stay in the denominator and block completion;
    duplicate, unknown-metric, and out-of-range records fail.
  * Identity is metric_id (which separates unit, kind, definition
    version, and segment) — a guidance series can never fill an actual,
    and same-name metrics with different units cannot cover each other.
  * Input integrity before percentages: enums, required fields, unique
    ids, foreign keys into the document plan, "sourced" needs a real
    numeric value (zero counts, absence does not) plus a resolvable
    source locator, "ndisclosed" needs two recorded independent checks,
    "inaccessible" must point at a plan document that is actually
    inaccessible. Empty inputs are never a PASS.
  * Machine-readable gate states and a documented exit contract:
        exit 0 = every applicable gate passed
        exit 1 = at least one gate FAILED
        exit 3 = no failure, but at least one gate BLOCKED /
                 NOT_APPLICABLE (unfinished work, outstanding or
                 inaccessible evidence, or an explicit N/A needing the
                 user's sign-off)
        exit 2 = inputs unreadable / schema violation (incl. a legacy
                 register without metric_id — migrate explicitly;
                 ambiguous legacy records are never silently merged)
    The last line is one JSON object: {"gates": {...}, "overall": ...,
    "limitations": [...], "numeric": {...}}.

A passing numeric gate never certifies register completeness (that is
the independent parity gate), and confirmed gaps are never removed from
the denominator. When everything is confirmed and the threshold is
still unmet, the stopping rule of shared-rules §8 applies — that is a
user decision, not a retry loop and not an engineering-failure excuse.
"""
import argparse
import json
import math
import sys
from collections import Counter
from pathlib import Path

PLAN_STATUSES = {"reviewed", "outstanding", "inaccessible"}
CELL_STATUSES = {"sourced", "ndisclosed", "inaccessible", "pending"}
VALUE_KINDS = {"exact", "approx", "range", "bound"}
KINDS = {"actual", "guidance", "target", "illustrative"}
GATE_ORDER = ["input_validity", "source_review", "register_integrity",
              "expected_alignment", "numeric_coverage", "evidence_resolution",
              "guidance_output"]


def load(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def finish(gates, limitations, numeric, notes):
    for line in notes:
        print(line)
    states = [gates.get(g) for g in GATE_ORDER]
    if any(s == "fail" for s in states):
        overall, code = "fail", 1
    elif any(s in ("blocked", "not_applicable") for s in states):
        overall, code = "blocked", 3
    elif "limited" in states:
        overall, code = "limited", 3
    else:
        overall, code = "pass", 0
    print("GATES: " + json.dumps({"gates": gates, "overall": overall,
                                  "limitations": limitations,
                                  "numeric": numeric}, sort_keys=True))
    return code


def is_number(value):
    return (isinstance(value, (int, float)) and not isinstance(value, bool)
            and math.isfinite(value))


def observation_error(cell):
    """Validate disclosed semantics without manufacturing a point estimate."""
    kind = cell.get("value_kind", "exact")
    if kind not in VALUE_KINDS:
        return f"invalid value_kind {kind!r}"
    if kind == "approx" and (not isinstance(cell.get("reported_text"), str)
                             or not cell["reported_text"].strip()):
        return "approximate observation requires the exact reported_text"
    if kind in ("exact", "approx"):
        if not is_number(cell.get("value")):
            return "has no numeric value (requires a finite number; zero is valid; absence is not)"
        if cell.get("range") is not None or cell.get("bound") is not None:
            return "point observation may not also carry range/bound metadata"
    else:
        if cell.get("value") is not None:
            return "range/bound must not carry a fabricated point value"
        if not isinstance(cell.get("reported_text"), str) or not cell["reported_text"].strip():
            return "range/bound requires the exact reported_text"
        if kind == "range":
            band = cell.get("range") or {}
            if not isinstance(band, dict) or not all(is_number(band.get(k)) for k in ("lower", "upper")):
                return "range requires finite lower and upper values"
            if band["lower"] > band["upper"]:
                return "range lower exceeds upper"
            if cell.get("bound") is not None:
                return "range may not also carry bound metadata"
        else:
            bound = cell.get("bound") or {}
            if (not isinstance(bound, dict)
                    or bound.get("operator") not in (">", ">=", "<", "<=")
                    or not is_number(bound.get("value"))):
                return "bound requires operator >, >=, <, <= and a finite value"
            if cell.get("range") is not None:
                return "bound may not also carry range metadata"
    return None


def _main():
    ap = argparse.ArgumentParser()
    ap.add_argument("raw_dir")
    ap.add_argument("--threshold", type=float, default=95.0)
    ap.add_argument("--policy", choices=("legacy", "evidence_complete"), default="legacy")
    ap.add_argument("--register", default="kpi_register.json")
    ap.add_argument("--coverage", default="kpi_coverage.json")
    ap.add_argument("--scope", choices=("kpi", "notes"), default="kpi")
    args = ap.parse_args()
    if not 0 <= args.threshold <= 100:
        ap.error("threshold must be between 0 and 100")
    raw = Path(args.raw_dir)

    try:
        plan_doc = load(raw / "document_plan.json")
        reg_doc = load(raw / args.register)
        cov_doc = load(raw / args.coverage)
        plan = plan_doc["documents"]
        register = reg_doc["metrics"]
        cells = cov_doc["cells"]
        if not all(isinstance(items, list) and all(isinstance(x, dict) for x in items)
                   for items in (plan, register, cells)):
            raise ValueError("documents, metrics, and cells must be lists of objects")
    except (OSError, KeyError, TypeError, ValueError) as e:
        print(f"INPUT ERROR: {e}")
        return 2

    # Legacy-format refusal: identity repairs must be explicit (F3).
    if any("metric_id" not in m for m in register):
        print("INPUT ERROR: register record(s) without metric_id — this is "
              "a legacy register. Migrate it explicitly (assign stable "
              "metric_ids distinguishing segment, unit, kind, and "
              "definition version); ambiguous legacy records must NOT be "
              "silently merged.")
        return 2
    if any("metric_id" not in c for c in cells):
        print("INPUT ERROR: coverage cell(s) without metric_id — migrate "
              "explicitly to the (metric_id, period) key.")
        return 2

    gates = {g: "pass" for g in GATE_ORDER}
    limitations = []
    notes = []
    fails = []

    def fail(gate, msg):
        gates[gate] = "fail"
        fails.append(msg)
        notes.append(f"FAIL[{gate}]: {msg}")

    # ---- input validity: plan -----------------------------------------
    if not plan:
        fail("input_validity", "document plan is empty — the plan is the "
             "denominator for source review and must be defined by "
             "company, period, and source category before any gate can "
             "be scored")
    plan_ids = set()
    for d in plan:
        did = d.get("id")
        if not did or did in plan_ids:
            fail("input_validity", f"plan document with missing or "
                 f"duplicate id: {did!r}")
        plan_ids.add(did)
        if d.get("status") not in PLAN_STATUSES:
            fail("input_validity", f"plan document {did!r} has invalid "
                 f"status {d.get('status')!r}")
        if d.get("status") == "inaccessible" and not d.get("reason"):
            fail("input_validity", f"inaccessible document {did!r} has no "
                 "recorded reason")
        if d.get("required", True) is False and not d.get("reason"):
            fail("input_validity", f"document {did!r} is marked "
                 "required:false with no recorded reason — record WHY it "
                 "is irrelevant or superseded; never downgrade a required "
                 "document merely to obtain a pass")
    inaccessible_ids = {d["id"] for d in plan
                        if d.get("status") == "inaccessible" and d.get("id")}
    outstanding = [d for d in plan if d.get("status") == "outstanding"]
    reviewed = [d for d in plan if d.get("status") == "reviewed"]

    # ---- register integrity -------------------------------------------
    if not register:
        na = reg_doc.get("register_na")
        na_evidence = na.get("evidence", []) if isinstance(na, dict) else []
        reviewed_ids = {d.get("id") for d in plan if d.get("status") == "reviewed"}
        note_na_ok = (args.policy == "evidence_complete"
                      and isinstance(na, dict) and na.get("basis")
                      and isinstance(na_evidence, list) and bool(na_evidence)
                      and all(isinstance(e, dict) and e.get("doc_id") in reviewed_ids
                              and e.get("locator") for e in na_evidence))
        if note_na_ok:
            limitations.append(f"{args.scope} register not applicable: " + str(na["basis"]))
            notes.append(f"NOTE: {args.scope} register absence is supported by reviewed evidence")
        elif na and na.get("basis"):
            gates["register_integrity"] = "not_applicable"
            gates["numeric_coverage"] = "not_applicable"
            gates["guidance_output"] = "not_applicable"
            limitations.append("register marked not-applicable: "
                               + str(na["basis"])
                               + " — needs the user's sign-off; this is "
                               "never a normal PASS or a 100% coverage")
            notes.append("NOTE: empty register with explicit "
                         "register_na basis — gates not_applicable")
        else:
            fail("register_integrity", "register is empty with no explicit "
                 "register_na basis — empty inputs are not a PASS")
    seen_ids = set()
    by_id = {}
    for m in register:
        mid = m["metric_id"]
        if not isinstance(mid, str) or not mid.strip():
            print("INPUT ERROR: metric_id must be a nonempty string")
            return 2
        if args.scope == "notes":
            for field in ("face_row_ref", "schedule_id", "reconciliation_kind"):
                if not m.get(field):
                    fail("register_integrity", f"note metric {mid!r} missing {field}")
            if m.get("reconciliation_kind") not in ("component", "rollforward", "supplemental"):
                fail("register_integrity", f"note metric {mid!r} invalid reconciliation_kind")
        if mid in seen_ids:
            fail("register_integrity", f"duplicate metric_id {mid!r}")
        seen_ids.add(mid)
        by_id[mid] = m
        if m.get("kind") not in KINDS:
            fail("register_integrity", f"metric {mid!r} invalid kind "
                 f"{m.get('kind')!r}")
        if m.get("kind") == "actual":
            ap_ = m.get("applicable_periods")
            if (not isinstance(ap_, list) or not ap_
                    or not all(isinstance(p, str) and p.strip() for p in ap_)):
                fail("register_integrity", f"actual metric {mid!r} has no "
                     "applicable_periods — the expected set is built from "
                     "the window, cadence, and documented scope, never "
                     "from coverage records")
            elif len(ap_) != len(set(ap_)):
                fail("register_integrity", f"metric {mid!r} has duplicate "
                     "applicable_periods")
    actual_ids = {m["metric_id"] for m in register
                  if m.get("kind") == "actual"}
    nonactual_ids = {m["metric_id"] for m in register
                     if m.get("kind") in ("guidance", "target",
                                          "illustrative")}

    # ---- 1. source review ---------------------------------------------
    # Only REQUIRED outstanding documents block completion. A document
    # confirmed irrelevant or superseded (required:false with its
    # reason recorded) stays in the plan and in this status report —
    # never deleted, never marked reviewed — but forces no further
    # research.
    req_outstanding = [d for d in outstanding
                       if d.get("required", True) is not False]
    opt_outstanding = [d for d in outstanding
                       if d.get("required", True) is False]
    notes.append(f"1. SOURCE REVIEW: {len(reviewed)}/{len(plan)} planned "
                 f"documents reviewed | outstanding: {len(outstanding)} "
                 f"({len(req_outstanding)} required, "
                 f"{len(opt_outstanding)} not required) | "
                 f"inaccessible: {len(inaccessible_ids)}")
    for d in req_outstanding:
        notes.append(f"   outstanding: {d.get('id')} ({d.get('category')})")
    for d in opt_outstanding:
        notes.append(f"   outstanding, not required: {d.get('id')} — "
                     f"{d.get('reason', '')}")
    for d in plan:
        if d.get("status") == "inaccessible":
            notes.append(f"   inaccessible: {d.get('id')} — "
                         f"{d.get('reason', '')}")
    # An inaccessible REQUIRED document blocks normal completion unless a
    # documented, adequate alternative resolves the evidence gap
    # ("resolution": {"by": <reviewed plan doc id>, "note": ...}) or the
    # document is marked "required": false (irrelevant / superseded).
    unresolved = []
    for d in plan:
        if d.get("status") != "inaccessible":
            continue
        if d.get("required", True) is False:
            limitations.append(f"inaccessible but not required: "
                               f"{d.get('id')} ({d.get('reason', '')})")
            continue
        res = d.get("resolution") or {}
        by = res.get("by")
        alt_ok = by and any(p.get("id") == by
                            and p.get("status") == "reviewed"
                            for p in plan)
        if alt_ok:
            limitations.append(f"inaccessible {d.get('id')} resolved by "
                               f"documented alternative {by}"
                               + (f": {res['note']}" if res.get("note")
                                  else ""))
        else:
            unresolved.append(d.get("id"))
    if opt_outstanding:
        limitations.append(f"{len(opt_outstanding)} not-required documents "
                           "outstanding (reasons recorded) — kept in the "
                           "plan and reported, not blocking")
    if req_outstanding:
        gates["source_review"] = "blocked"
        limitations.append(f"{len(req_outstanding)} required planned "
                           "documents not yet reviewed — the register and "
                           "denominators may still grow; normal "
                           "completion is blocked")
    elif unresolved:
        gates["source_review"] = "limited" if args.policy == "evidence_complete" else "blocked"
        limitations.append("required evidence inaccessible and unresolved: "
                           + ", ".join(map(str, unresolved))
                           + " — blocked until a documented alternative "
                           "resolves it or the user accepts a clearly "
                           "labeled limited delivery (which stays labeled "
                           "limited, never a normal PASS)")
    elif inaccessible_ids:
        limitations.append(f"{len(inaccessible_ids)} planned documents "
                           "inaccessible (all resolved or not required) — "
                           "limitation recorded; the cells they would "
                           "source stay unfilled in the denominator")

    # ---- cell validation (F4) -----------------------------------------
    key_counter = Counter()
    valid_cells = []
    for c in cells:
        mid, per, st = c.get("metric_id"), c.get("period"), c.get("status")
        loc = f"({mid!r}, {per!r})"
        if st not in CELL_STATUSES:
            fail("input_validity", f"cell {loc} invalid status {st!r}")
            continue
        if not isinstance(mid, str) or not isinstance(per, str) or not per.strip():
            fail("input_validity", f"cell for {mid!r} has no period — "
                 "(metric_id, period) is the unique coverage key")
            continue
        if mid not in by_id:
            fail("expected_alignment", f"orphan cell {loc}: metric_id not "
                 "in the register")
            continue
        key_counter[(mid, per)] += 1
        if st == "sourced":
            src = c.get("source") or {}
            err = observation_error(c)
            if err:
                fail("input_validity", f"{st} cell {loc} {err}")
                continue
            if not isinstance(src, dict):
                fail("input_validity", f"cell {loc} source must be an object")
                continue
            if not src.get("doc_id") or not src.get("locator"):
                fail("input_validity", f"sourced cell {loc} lacks a source "
                     "doc_id + locator")
                continue
            if src["doc_id"] not in plan_ids:
                fail("input_validity", f"sourced cell {loc} cites doc "
                     f"{src['doc_id']!r} that is not in the document plan")
                continue
        elif st == "ndisclosed":
            checks = c.get("checks") or []
            ok = (isinstance(checks, list) and len(checks) >= 2
                  and all(isinstance(ch, dict) and ch.get("doc_id") in plan_ids
                          and ch.get("by") for ch in checks))
            if ok and args.policy == "evidence_complete":
                ok = len({(ch["doc_id"], str(ch["by"])) for ch in checks}) >= 2
            if c.get("value") is not None:
                ok = False
            if not ok:
                fail("input_validity", f"ndisclosed cell {loc} lacks the "
                     "required two recorded independent checks (each with "
                     "a plan doc_id and who/how)")
                continue
        elif st in ("pending", "inaccessible") and c.get("value") is not None:
            fail("input_validity", f"{st} cell {loc} must not carry a numeric value")
            continue
        elif st == "inaccessible":
            did = (c.get("source") or {}).get("doc_id") or c.get("doc_id")
            if did not in inaccessible_ids:
                fail("input_validity", f"inaccessible cell {loc} does not "
                     "reference a plan document that is actually "
                     "inaccessible")
                continue
        valid_cells.append(c)
    dupes = [k for k, n in key_counter.items() if n > 1]
    if dupes:
        fail("expected_alignment",
             f"duplicate (metric_id, period) keys: {sorted(dupes)[:5]} — "
             "duplicates never inflate coverage")

    # ---- expected set and alignment (F1) ------------------------------
    expected = {(mid, p) for mid in actual_ids
                for p in by_id[mid].get("applicable_periods", [])}
    got_actual = {}
    for c in valid_cells:
        k = (c["metric_id"], c["period"])
        if c["metric_id"] in actual_ids:
            if k not in expected:
                fail("expected_alignment", f"cell {k} is outside the "
                     "metric's applicable periods — out-of-range records "
                     "never enter the denominator or the numerator")
                continue
            if k not in got_actual:
                got_actual[k] = c
    missing = sorted(expected - set(got_actual))
    for k in missing[:5]:
        notes.append(f"   missing expected cell (counts in denominator, "
                     f"blocks completion): {k}")

    by_status = Counter(c["status"] for c in got_actual.values())
    n_missing = len(missing)
    n_expected = len(expected)
    n_sourced = sum(c["status"] == "sourced" and c.get("value_kind", "exact")
                    in ("exact", "approx") for c in got_actual.values())
    n_nonpoint = sum(c["status"] == "sourced" and c.get("value_kind")
                     in ("range", "bound") for c in got_actual.values())
    n_resolved = sum(c["status"] in ("sourced", "ndisclosed")
                     for c in got_actual.values())
    pct = (100.0 * n_sourced / n_expected) if n_expected else 0.0

    # ---- 2. register composition --------------------------------------
    candidates = [m for m in register if m.get("candidate")
                  or m.get("vendor_only")]
    notes.append(f"2. REGISTER: {len(register)} metrics — "
                 f"{len(actual_ids)} actual, {len(nonactual_ids)} "
                 f"guidance/target/illustrative (excluded from the numeric "
                 f"denominator), {len(candidates)} unresolved "
                 f"vendor/candidate entries (kept visible; vendor presence "
                 f"is not company-disclosure evidence).")
    notes.append("   Register COMPLETENESS is certified by the independent "
                 "parity/inventory review over the agreed window and "
                 "source categories — never by this script, and never by "
                 "a high fill rate.")

    # ---- 3. numeric coverage ------------------------------------------
    policy_note = (f"legacy threshold {args.threshold:.0f}%" if args.policy == "legacy"
                   else "informational; completion uses evidence resolution")
    notes.append(f"3. NUMERIC COVERAGE: sourced {n_sourced} / expected "
                 f"{n_expected} = {pct:.1f}%  ({policy_note})")
    notes.append(f"   denominator breakdown: sourced {n_sourced}, "
                 f"confirmed ndisclosed {by_status.get('ndisclosed', 0)}, "
                 f"inaccessible {by_status.get('inaccessible', 0)}, "
                 f"pending {by_status.get('pending', 0)}, "
                 f"missing {n_missing} — confirmed gaps and missing cells "
                 "stay in the denominator.")
    if gates["numeric_coverage"] != "not_applicable":
        if n_expected == 0:
            if gates["register_integrity"] == "pass" and not (not register and note_na_ok):
                fail("numeric_coverage", "no expected cells — an empty "
                     "grid is never 100% and never a PASS")
        elif by_status.get("pending", 0) > 0 or n_missing > 0:
            gates["numeric_coverage"] = "blocked"
            limitations.append(f"{by_status.get('pending', 0)} pending + "
                               f"{n_missing} missing expected cells — "
                               "unfinished work; completion blocked")
        elif args.policy == "legacy" and pct < args.threshold:
            fail("numeric_coverage",
                 f"numeric coverage {pct:.1f}% below "
                 f"{args.threshold:.0f}% with all cells confirmed")
            if not req_outstanding:
                notes.append("STOPPING RULE (shared-rules §8): the document "
                             "plan is exhausted and every cell is "
                             "confirmed. This is an evidence limitation — "
                             "stop automatic retries, report it, and ask "
                             "the user whether a limited deliverable is "
                             "acceptable. Never trim the denominator or "
                             "estimate gaps. (A fixable engineering error "
                             "is NOT this case — fix and revalidate.)")

    if args.policy == "evidence_complete" and n_expected:
        # Numeric coverage remains an honest statistic, never a completion proxy.
        if by_status.get("pending", 0) or n_missing:
            gates["evidence_resolution"] = "blocked"
        elif by_status.get("inaccessible", 0):
            gates["evidence_resolution"] = "limited"
            limitations.append("inaccessible observations remain unresolved; delivery is limited")
        elif n_resolved != n_expected:
            fail("evidence_resolution", "unresolved expected evidence remains")
        notes.append(f"4. EVIDENCE RESOLUTION: {n_resolved}/{n_expected}; "
                     f"numeric point observations {pct:.1f}%; "
                     f"range/bound {n_nonpoint}")
        if pct < args.threshold and n_resolved == n_expected:
            notes.append("INFO: numeric coverage below the legacy target; all evidence resolved without estimates")

    # ---- guidance output (unfinished non-actual work stays visible) ----
    guid_pending = [c for c in valid_cells
                    if c["metric_id"] in nonactual_ids
                    and c["status"] == "pending"]
    if guid_pending and gates["guidance_output"] != "not_applicable":
        gates["guidance_output"] = "blocked"
        limitations.append(f"{len(guid_pending)} guidance/target cells "
                           "still pending — excluded from the actual "
                           "denominator but never ignored")

    if args.policy == "evidence_complete" and gates["guidance_output"] == "pass":
        guid_inaccessible = [c for c in valid_cells if c["metric_id"] in nonactual_ids
                             and c["status"] == "inaccessible"]
        if guid_inaccessible:
            gates["guidance_output"] = "limited"
            limitations.append(f"{len(guid_inaccessible)} nonactual observations inaccessible")

    return finish(gates, limitations,
                  {"sourced": n_sourced, "expected": n_expected,
                   "pct": round(pct, 1), "policy": args.policy,
                   "evidence_resolved": n_resolved,
                   "evidence_pct": round(100.0 * n_resolved / n_expected, 1) if n_expected else 0.0,
                   "nonpoint_disclosed": n_nonpoint,
                   "ndisclosed": by_status.get("ndisclosed", 0),
                   "inaccessible": by_status.get("inaccessible", 0),
                   "pending": by_status.get("pending", 0),
                   "missing": n_missing},
                  notes)


def main():
    try:
        return _main()
    except (TypeError, KeyError, ValueError, AttributeError, OverflowError) as exc:
        print(f"INPUT ERROR: malformed input: {exc}")
        return 2


if __name__ == "__main__":
    sys.exit(main())
