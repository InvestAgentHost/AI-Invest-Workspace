#!/usr/bin/env python3
"""Presentation gate — reviewed continuous rows or an explicit filed-source view.

The modeling workflow supplies mapped_continuous for its analytical statements.
The CLI's legacy fallback remains filed_order_required for older manifests.

Usage:
    python3 scripts/presentation_check.py --actual actual.json \
        --expected expected.json [--mode mapped|filed|us-bs]

For mapped_continuous, use the source-occurrence mappings and display_order
contract in references/data-schema.md L1, and extract actual row IDs with
workbook_check.py --dump-rows --mapped. Pure renames and period-bounded
additional rows can preserve continuous history; the gate does not decide
recurrence, materiality or economic comparability for the researcher.

The legacy filed/us-bs contracts are:
actual.json  : {"rows": ["caption", ...]} — the POPULATED labels of one
               statement column, in row order, EXTRACTED FROM THE FINAL
               WORKBOOK (scripts/workbook_check.py --dump-rows does this;
               never reconstruct both lists from the same plan).
expected.json:
  {"statement": ..., "period": ...,
   "mode": "filed_order_required" | "us_bs_order_required",
   "blocks": [{"name": ..., "type": ..., "captions": [...]}, ...],  # FILED order
   "authorized_block_order": [...],     # optional, VALIDATED, never trusted
   "unclassified": false}

Semantics:
  * Row completeness is checked FIRST against the full filed manifest
    (occurrence-aware multiset over every block), independent of any
    authorized-order list. Missing rows, extra rows, duplicated rows,
    duplicate block names, and empty statements/blocks always fail.
  * filed_order_required (legacy CLI default): the rows must equal the filed
    sequence exactly. Use for an explicitly requested as-filed view, not as
    the workflow default for continuous analytical statements.
  * us_bs_order_required: for a CLASSIFIED IFRS balance sheet the rows
    MUST follow the fixed US policy order derived from block types —
    current_assets, non_current_assets, total_assets, current_liabilities,
    non_current_liabilities, total_liabilities, equity,
    total_equity_and_liabilities — with within-block order preserved.
    The unchanged filed order passes ONLY if it already satisfies that
    policy. An authorized_block_order, if supplied, is validated as a
    complete, duplicate-free permutation of the source blocks whose type
    sequence matches the policy — a malformed list fails even if the
    output matches it.
  * "unclassified": true (the source discloses no current/non-current
    classification): source fidelity is still checked against the filed
    manifest and filed order, but the presentation gate returns BLOCKED
    — never PASS, and never a guessed classification.

Exit contract: 0 = pass; 1 = fail; 3 = presentation blocked (source
fidelity reported separately); 2 = input/schema error. The last line is
one JSON object: {"gates": {"input_validity", "source_fidelity",
"presentation"}, "overall": ...}.
"""
import argparse
import json
import re
import sys
from collections import Counter

US_TYPE_ORDER = ["current_assets", "non_current_assets", "total_assets",
                 "current_liabilities", "non_current_liabilities",
                 "total_liabilities", "equity",
                 "total_equity_and_liabilities"]


def load(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def finish(gates, detail):
    for line in detail:
        print(line)
    vals = list(gates.values())
    if "fail" in vals:
        overall, code = "fail", 1
    elif "blocked" in vals:
        overall, code = "blocked", 3
    else:
        overall, code = "pass", 0
    print("GATES: " + json.dumps({"gates": gates, "overall": overall},
                                 sort_keys=True))
    return code


def diff_lines(actual, expected_seq, tag):
    a, e = Counter(actual), Counter(expected_seq)
    out = []
    missing = list((e - a).elements())
    extra = list((a - e).elements())
    dupes = [c for c, n in a.items() if n > 1 and n > e.get(c, 1)]
    if missing:
        out.append(f"  [{tag}] missing (omitted rows): " + "; ".join(missing))
    if extra:
        out.append(f"  [{tag}] extra (rows the filing does not carry): "
                   + "; ".join(extra))
    if dupes:
        out.append(f"  [{tag}] duplicated rows: " + "; ".join(dupes))
    if not missing and not extra:
        for i, (x, y) in enumerate(zip(actual, expected_seq)):
            if x != y:
                out.append(f"  [{tag}] order mismatch at row {i + 1}: "
                           f"workbook has '{x}', expected '{y}'")
                break
    return out


def mapped_check(actual_doc, exp):
    """Occurrence-by-occurrence review allows stable analytical captions.

    Each expected file is ONE period. A source occurrence is identified by
    (source_block, source_index), with a redundant source_caption check.
    It maps to one saved row_id, with reviewed=true and evidence. Multiple
    filed rows may not collapse to a single target row in the same period.
    Source truth and whether the identity rationale is sound remain review
    work; this gate proves manifest coverage and the actual saved mapping.
    """
    gates = {"input_validity": "pass", "source_fidelity": "pass", "presentation": "pass"}
    detail = []
    def invalid(message):
        gates["input_validity"] = "fail"
        detail.append("INPUT ERROR: " + message)
    blocks = exp.get("blocks")
    mappings = exp.get("mappings")
    actual = actual_doc.get("rows")
    if any(not isinstance(exp.get(field), str) or not exp[field] for field in ("statement", "period")):
        invalid("mapped_continuous requires a nonempty statement and period")
    if not isinstance(blocks, list) or not blocks or any(not isinstance(b, dict) for b in blocks):
        invalid("mapped_continuous requires nonempty source blocks")
    else:
        names = [b.get("name") for b in blocks]
        if any(not isinstance(n, str) or not n for n in names) or len(names) != len(set(names)):
            invalid("source block names must be unique nonempty strings")
        if any(not isinstance(b.get("captions"), list) or not b["captions"]
               or any(not isinstance(c, str) for c in b["captions"]) for b in blocks):
            invalid("source captions must be nonempty lists of strings; an unlabeled filed slot may be empty text")
    if not isinstance(mappings, list) or not mappings or any(not isinstance(m, dict) for m in mappings):
        invalid("mapped_continuous requires reviewed mappings for every source occurrence")
    if not isinstance(actual, list) or not actual or any(not isinstance(r, dict) for r in actual):
        invalid("mapped_continuous requires saved-workbook rows from --dump-rows --mapped")
    if actual_doc.get("extracted_from_saved_workbook") is not True or not re.fullmatch(r"[a-f0-9]{64}", str(actual_doc.get("xlsx_sha256", ""))):
        invalid("actual rows need saved-workbook extraction identity")
    if actual_doc.get("period") != exp.get("period") or actual_doc.get("statement") != exp.get("statement"):
        invalid("actual and expected statement/period must match exactly")
    if gates["input_validity"] == "fail":
        finish(gates, detail)
        return 2
    occurrences = {(b["name"], i): caption for b in blocks for i, caption in enumerate(b["captions"])}
    source_keys, targets = [], []
    for m in mappings:
        key = (m.get("source_block"), m.get("source_index"))
        if not isinstance(key[0], str) or type(key[1]) is not int or key not in occurrences:
            invalid("mapping source_block/source_index must identify a filed occurrence")
            continue
        source_keys.append(key)
        if m.get("source_caption") != occurrences[key]:
            invalid(f"source caption mismatch for occurrence {key}")
        if not isinstance(m.get("row_id"), str) or not m["row_id"] or not isinstance(m.get("display_caption"), str):
            invalid(f"occurrence {key} requires row_id and display_caption")
        else:
            targets.append(m["row_id"])
        if m.get("reviewed") is not True or not isinstance(m.get("evidence"), str) or not m["evidence"].strip():
            invalid(f"occurrence {key} has no reviewed identity mapping and evidence")
    if Counter(source_keys) != Counter(occurrences.keys()):
        gates["source_fidelity"] = "fail"
        detail.append("FAIL[source_fidelity]: every source occurrence must map exactly once; omitted, repeated, or invented occurrence")
    if len(targets) != len(set(targets)):
        gates["source_fidelity"] = "fail"
        detail.append("FAIL[source_fidelity]: multiple filed occurrences collapse onto one row_id; preserve separate disclosed rows")
    actual_ids = [r.get("row_id") for r in actual]
    if any(not isinstance(rid, str) or not rid for rid in actual_ids):
        invalid("every populated saved row needs a stable row_id")
    elif Counter(actual_ids) != Counter(targets) or len(actual_ids) != len(set(actual_ids)):
        gates["presentation"] = "fail"
        detail.append("FAIL[presentation]: saved rows differ from mapped targets (omitted, extra, or duplicated row IDs)")
    else:
        captions = {r["row_id"]: r.get("caption") for r in actual}
        for m in mappings:
            if captions.get(m.get("row_id")) != m.get("display_caption"):
                gates["presentation"] = "fail"
                detail.append(f"FAIL[presentation]: saved caption disagrees for {m.get('row_id')!r}")
    order = exp.get("display_order")
    if order is not None:
        if not isinstance(order, list) or any(not isinstance(x, str) for x in order) or Counter(order) != Counter(targets) or len(order) != len(set(order)):
            invalid("display_order must be a complete duplicate-free permutation of mapped row IDs")
        elif actual_ids != order:
            gates["presentation"] = "fail"
            detail.append("FAIL[presentation]: saved rows do not follow the reviewed display_order")
    if all(value == "pass" for value in gates.values()):
        detail.append(f"PASS: mapped_continuous {exp['statement']} {exp['period']} — {len(targets)} reviewed source occurrences preserved in saved rows")
    code = finish(gates, detail)
    return 2 if gates["input_validity"] == "fail" else code


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--actual", required=True)
    ap.add_argument("--expected", required=True)
    ap.add_argument("--mode", choices=["filed", "us-bs", "mapped"], default=None,
                    help="overrides expected.json's mode field")
    args = ap.parse_args()

    gates = {"input_validity": "pass", "source_fidelity": "pass",
             "presentation": "pass"}
    detail = []

    try:
        actual_doc = load(args.actual)
        if not isinstance(actual_doc, dict):
            raise ValueError("actual must be a JSON object")
        actual = actual_doc["rows"]
        exp = load(args.expected)
        if not isinstance(exp, dict):
            raise ValueError("expected must be a JSON object")
        blocks = exp["blocks"]
    except (KeyError, OSError, json.JSONDecodeError, ValueError) as e:
        print(f"INPUT ERROR: {e}")
        print('GATES: {"gates": {"input_validity": "fail"}, '
              '"overall": "fail"}')
        return 2

    mode = {"filed": "filed_order_required",
            "us-bs": "us_bs_order_required", "mapped": "mapped_continuous"}.get(args.mode) \
        or exp.get("mode", "filed_order_required")
    if mode == "mapped_continuous":
        return mapped_check(actual_doc, exp)
    label = f"{exp.get('statement', '?')} {exp.get('period', '?')}"
    unclassified = bool(exp.get("unclassified"))

    # ---- input validity: statement manifest itself --------------------
    def input_error(msg):
        gates["input_validity"] = "fail"
        detail.append(f"INPUT ERROR: {label} — {msg}")

    if not isinstance(blocks, list) or not blocks:
        input_error("empty required statement (no blocks)")
    names = [b.get("name") for b in blocks] if isinstance(blocks, list) else []
    if len(names) != len(set(names)) or any(not n for n in names):
        input_error(f"missing or duplicate block names: {names} — a "
                    "duplicate block id silently overwrites captions and "
                    "is an input failure")
    for b in blocks if isinstance(blocks, list) else []:
        caps = b.get("captions")
        if not isinstance(caps, list) or not caps or \
                any(not isinstance(c, str) or not c for c in caps):
            input_error(f"block {b.get('name')!r} has empty or malformed "
                        "captions")
    if not actual:
        input_error("actual rows are empty — an empty statement is a "
                    "completeness failure, not a trivial pass")
    if mode not in ("filed_order_required", "us_bs_order_required"):
        input_error(f"unknown mode {mode!r}")
    if gates["input_validity"] == "fail":
        gates["source_fidelity"] = "fail"
        gates["presentation"] = "fail"
        finish(gates, detail)
        return 2

    by_name = {b["name"]: b for b in blocks}
    filed_names = [b["name"] for b in blocks]
    filed_seq = [c for b in blocks for c in b["captions"]]

    # ---- source fidelity: completeness vs the FULL filed manifest -----
    # (occurrence-aware; independent of any authorized-order list)
    if Counter(actual) != Counter(filed_seq):
        gates["source_fidelity"] = "fail"
        detail.extend(diff_lines(actual, filed_seq, "manifest"))
        detail.append(f"FAIL[source_fidelity]: {label} — the workbook rows "
                      "are not the complete filed row set (nothing merged, "
                      "omitted, duplicated, split, or invented).")

    # ---- presentation order -------------------------------------------
    if mode == "filed_order_required":
        if actual == filed_seq:
            detail.append(f"PASS: {label} matches filed order "
                          f"({len(filed_seq)} captions).")
        else:
            gates["presentation"] = "fail"
            detail.extend(diff_lines(actual, filed_seq, "filed"))
            detail.append(f"FAIL[presentation]: {label} does not match the "
                          "filed order (no authorized transformation "
                          "applies to this statement).")
        return finish(gates, detail)

    # ---- us_bs_order_required ------------------------------------------
    if unclassified:
        # Source fidelity may pass on the filed manifest and filed order,
        # but presentation is BLOCKED: no reordering without disclosed
        # classification, no guessed classification, never overall PASS.
        if gates["source_fidelity"] == "pass" and actual != filed_seq:
            gates["source_fidelity"] = "fail"
            detail.extend(diff_lines(actual, filed_seq, "filed"))
            detail.append(f"FAIL[source_fidelity]: {label} — classification "
                          "is undisclosed, so the rows must stay in filed "
                          "order; this output reordered them.")
        gates["presentation"] = "blocked"
        detail.append(f"BLOCKED[presentation]: {label} — the source does "
                      "not disclose the current/non-current classification "
                      "for this era. Keep filed order, flag the mapping "
                      "UNRESOLVED on the Cover and in STATE.md, and ask "
                      "the user for direction. Source fidelity is reported "
                      "separately; the deliverable is never fully passed "
                      "on this gate.")
        return finish(gates, detail)

    # Classified: derive the mandatory display order from block TYPES.
    types = {}
    for b in blocks:
        t = b.get("type")
        if t not in US_TYPE_ORDER:
            input_error(f"block {b['name']!r} has unknown or missing "
                        f"semantic type {t!r} — us_bs_order_required needs "
                        "every block typed (or the era marked unclassified)")
        elif t in types:
            input_error(f"two blocks share semantic type {t!r} "
                        f"({types[t]!r}, {b['name']!r})")
        else:
            types[t] = b["name"]
    if gates["input_validity"] == "fail":
        gates["presentation"] = "fail"
        finish(gates, detail)
        return 2

    policy_names = [types[t] for t in US_TYPE_ORDER if t in types]
    policy_seq = [c for n in policy_names for c in by_name[n]["captions"]]

    # Validate any supplied authorized_block_order — never trust it (F2).
    auth = exp.get("authorized_block_order")
    if auth is not None:
        problems = []
        if sorted(auth) != sorted(filed_names):
            problems.append("not a complete, duplicate-free permutation of "
                            f"the source blocks (got {auth}, source blocks "
                            f"{filed_names})")
        if auth != policy_names:
            problems.append("does not follow the required US sequence "
                            f"{policy_names} (current assets → non-current "
                            "assets → total assets → current liabilities → "
                            "non-current liabilities → total liabilities → "
                            "equity → total equity and liabilities)")
        if problems:
            gates["presentation"] = "fail"
            for p in problems:
                detail.append(f"FAIL[presentation]: {label} — "
                              f"authorized_block_order is malformed: {p}. "
                              "A malformed list fails even if the output "
                              "matches it.")
            return finish(gates, detail)

    if actual == policy_seq:
        note = (" (filed order already satisfies the US policy)"
                if policy_seq == filed_seq else
                " (authorized presentation transformation — Cover "
                "disclosure required)")
        detail.append(f"PASS: {label} matches the required US block order"
                      f"{note}; within-block order preserved, "
                      f"{len(policy_seq)} captions.")
    else:
        gates["presentation"] = "fail"
        detail.extend(diff_lines(actual, policy_seq, "us-policy"))
        if actual == filed_seq:
            detail.append(f"FAIL[presentation]: {label} — the output kept "
                          "the filed IFRS block order, but this era is "
                          "classified and the required presentation is the "
                          "US block order. Reorder the blocks (within-block "
                          "order unchanged) and rebuild.")
        else:
            detail.append(f"FAIL[presentation]: {label} — rows match "
                          "neither the required US order nor a valid "
                          "transformation of the filed statement.")
    return finish(gates, detail)


if __name__ == "__main__":
    sys.exit(main())
