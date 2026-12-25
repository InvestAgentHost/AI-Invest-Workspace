#!/usr/bin/env python3
"""Saved-workbook fidelity check — the final .xlsx against model.json,
cell by cell, using build_workbook's own generator as the single source
of expected content (finding F5).

Usage:
    python3 scripts/workbook_check.py model.json output.xlsx
        [--record raw/verification_record.json]
    python3 scripts/workbook_check.py model.json output.xlsx \
        --dump-rows "Balance Sheet" FY2025 [--block-index 1] [--out rows.json]

Fidelity mode checks, on EVERY statement sheet, EVERY data row, and
EVERY annual and quarterly column:
  * input cells equal the spec value (zero is a value; a float
    round-trip tolerance of 1e-9 is the only permitted normalization —
    far below the $0.05m materiality of the tie-out threshold);
  * formula cells (subtotal / calc / check / link / growth_yoy) carry
    EXACTLY the formula string the builder generates — the expected
    string comes from importing build_workbook.Builder.cell_content, so
    there is no second implementation to drift; a valid-looking but
    wrong formula fails;
  * cells outside a row's span, before growth history exists, or with
    no spec value are truly blank;
  * row labels in column A agree with the spec (visible captions and
    row mapping agree);
  * row heights: 15 pt sheet default (statement AND table sheets),
    15 pt section bars, 10 pt spacer rows above section bars.

The result is bound to identities: the record file stores the SHA-256
of both model.json and the .xlsx plus counts. Any later change to the
workbook changes its hash and invalidates the recorded result. A hash
is an identity control, not evidence that the financial content is
correct — the content evidence is the cell comparison plus the source
gates.

--dump-rows extracts the POPULATED row captions of one statement column
FROM THE SAVED WORKBOOK, scoped to the ONE filed block (face statement
or era block) that covers the requested period: blocks carry role
"filed" (default) or "analysis", and filed blocks carry an explicit
'periods' span when a sheet holds more than one (face + eras). Check,
growth, memo, spacer, and role-"analysis" rows are excluded, so the
continuous summary and supplementary analysis never pollute the filed
comparison — and are never deleted to make it pass. Output:
{"rows": [...]} for presentation_check.py, so the gate compares the
filing against the actual final file, not against a plan.

Exit codes: 0 = pass; 1 = fidelity or recalc-scan failure; 2 = input
error; 3 = recalc scan requested but no engine / no cached results
(an explicit LIMITATION, never a pass).
openpyxl reads stored formula strings, not computed results, so the
fidelity check alone is not a spreadsheet recalculation; add
--recalc-scan to recalculate a disposable copy with a real engine and
fail on any ordinary formula error value (#REF!, #VALUE!, #DIV/0!,
#NAME?, #NUM!, #N/A, #NULL!) anywhere in the workbook — designated
check rows are not enough.
"""
import argparse
import hashlib
import json
import math
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import build_workbook as bw  # noqa: E402  (single source of expected cells)

from openpyxl import load_workbook  # noqa: E402


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def same_content(got, expected):
    """Table-sheet cell equality. A decimal can change in its last binary digit when it is written to the
    file and read back; everything else must be identical."""
    if isinstance(got, float) and isinstance(expected, (int, float)) and not isinstance(expected, bool):
        return math.isclose(got, expected, rel_tol=1e-12, abs_tol=0.0)
    return got == expected


def close(a, b):
    return abs(a - b) <= max(1e-9, 1e-9 * max(abs(a), abs(b)))


def walk_rows(builder, sheet):
    """Yield (what, worksheet_row, payload, block_index) exactly as
    write_statement lays rows out — driven by bw.sheet_plan, the SAME
    single authority the builder and registry use, so placement can
    never drift. Every block has one 'title' band row (15 pt, with a
    10 pt air row above)."""
    blocks = sheet.get("blocks", [])
    ops, _displays, _anchor, _end = bw.sheet_plan(sheet)
    for op in ops:
        if op[0] == "bar":
            _, r, bi, n = op
            yield ("spacer_above", r - 1, None, bi)
            yield ("title", r, (builder.block_title(n, blocks[bi]), builder.block_basis(blocks[bi])), bi)
        elif op[0] == "contents":
            _, r, listed, per = op
            for k, bi in enumerate(listed):
                yield ("contents", *builder.contents_link(sheet["short"], r, per, k, bi, blocks[bi], _anchor[bi])[:1],
                       builder.contents_link(sheet["short"], r, per, k, bi, blocks[bi], _anchor[bi])[1:], bi)
        elif op[0] == "mhdr":
            _, r, bi = op
            yield ("mhdr", r, blocks[bi]["months"], bi)
        elif op[0] == "row":
            _, r, bi, row = op
            yield ("row", r, row, bi)


def saved_row_map(wb):
    if bw.ROW_MAP_SHEET not in wb.sheetnames:
        raise ValueError("saved workbook has no stable row map; rebuild with this Skill before mapped extraction")
    rows = list(wb[bw.ROW_MAP_SHEET].iter_rows(values_only=True))
    if not rows or list(rows[0]) != ["sheet", "row_id", "worksheet_row", "block_index", "row_type"]:
        raise ValueError("malformed saved row map header")
    mapping = {}
    for sheet, rid, r, bi, kind in rows[1:]:
        if not isinstance(sheet, str) or not isinstance(rid, str) or not rid or type(r) is not int or r < 1 or type(bi) is not int or bi < 1:
            raise ValueError("malformed stable row-map entry")
        if (sheet, r) in mapping:
            raise ValueError("duplicate worksheet row in saved row map")
        mapping[(sheet, r)] = (rid, bi, kind)
    return mapping


def check_workbook(model_path, xlsx_path, record_path):
    with open(model_path) as f:
        model = json.load(f)
    builder = bw.Builder(model)
    L = builder.layout
    wb = load_workbook(xlsx_path)  # formulas as stored strings
    mismatches = []
    checked = 0

    def bad(msg):
        mismatches.append(msg)
        if len(mismatches) <= 25:
            print("MISMATCH: " + msg)

    # Existing workbooks without metadata can still use legacy fidelity;
    # mapped extraction explicitly requires a fresh saved stable row map.
    if bw.ROW_MAP_SHEET in wb.sheetnames:
        saved = saved_row_map(wb)
        expected_map = {(bw.sanitize_sheet_name(s["name"]), r):
                        (row["id"], bi + 1, row.get("type", "input"))
                        for s in model["sheets"] if s.get("kind") == "statement"
                        for what, r, row, bi in walk_rows(builder, s)
                        if what == "row" and row.get("id")}
        if saved != expected_map:
            bad("stable row-map bindings differ from model row identities")

    # the model's own sheets and the generated ones (Charts, Definition Changes)
    for sheet in builder.sheets:
        name = bw.sanitize_sheet_name(sheet["name"])
        if name not in wb.sheetnames:
            bad(f"sheet {name!r} missing from workbook")
            continue
        ws = wb[name]
        drh = ws.sheet_format.defaultRowHeight
        if drh != 15:
            bad(f"{name}: default row height {drh} pt, expected 15 pt")
        if sheet.get("kind") != "statement":
            # Cover/Sources often contain the only visible source links,
            # scope and limitation disclosures. Verify their content too.
            table = builder.table_rows(sheet)
            expected_cells = {}
            for r, trow in enumerate(table, start=bw.TABLE_FIRST_ROW):
                for c, entry in enumerate(trow, start=1):
                    value = ((entry["value"] if "value" in entry else entry.get("text", ""))
                             if isinstance(entry, dict) else entry)
                    url = entry.get("url") if isinstance(entry, dict) else None
                    expected_cells[(r, c)] = (None if value == "" else value, url)
            for cells in ws.iter_rows(min_row=bw.TABLE_FIRST_ROW):
                for cell in cells:
                    expected, url = expected_cells.get((cell.row, cell.column), (None, None))
                    checked += 1
                    if not same_content(cell.value, expected):
                        bad(f"{name} {cell.coordinate}: table content {cell.value!r} != {expected!r}")
                    got_url = cell.hyperlink.target if cell.hyperlink else None
                    if got_url != url:
                        bad(f"{name} {cell.coordinate}: table hyperlink {got_url!r} != {url!r}")
            continue
        short = sheet["short"]
        sheet_blocks = sheet.get("blocks", [])
        for what, r, payload, _bi in walk_rows(builder, sheet):
            if what == "mhdr":
                for i, m in enumerate(payload):
                    got = ws.cell(row=r, column=bw.DATA_START_COL + i).value
                    if got != m:
                        bad(f"{name} month header col {i}: {got!r} != "
                            f"{m!r}")
                continue
            if what == "row" and sheet_blocks[_bi].get("months"):
                # monthly row: disclosed values on the block's own
                # month columns — they must SURVIVE in the saved file
                row = payload
                if row.get("type", "input") == "spacer":
                    continue
                exp_label = builder.label_of(short, r, row) or ""
                got_label = ws.cell(row=r, column=1).value or ""
                if got_label != exp_label:
                    bad(f"{name} A{r}: label {got_label!r} != "
                        f"{exp_label!r}")
                for i, m in enumerate(sheet_blocks[_bi]["months"]):
                    checked += 1
                    got = ws.cell(row=r, column=bw.DATA_START_COL + i).value
                    exp = (row.get("values") or {}).get(m)
                    if exp is None:
                        if got is not None:
                            bad(f"{name} {m} row {r}: expected blank, "
                                f"holds {got!r}")
                    elif not isinstance(got, (int, float)) \
                            or isinstance(got, bool) \
                            or not close(float(got), float(exp)):
                        bad(f"{name} {m} row {r}: value {got!r} != "
                            f"spec {exp!r} — monthly values are never "
                            "silently dropped")
                continue
            if what == "title":
                got = ws.cell(row=r, column=1).value
                if got != payload[0]:
                    bad(f"{name} A{r}: section title {got!r} != {payload[0]!r}")
                got = ws.cell(row=r, column=bw.DATA_START_COL).value or ""
                if got != payload[1]:
                    bad(f"{name} row {r}: unit and source line {got!r} != {payload[1]!r}")
                h = ws.row_dimensions[r].height
                if h != 15:
                    bad(f"{name} row {r} (section bar): height {h} pt, "
                        "expected 15 pt")
                continue
            if what == "contents":
                got = ws.cell(row=r, column=payload[0]).value
                if got != payload[1]:
                    bad(f"{name} row {r}: contents link {got!r} != {payload[1]!r}")
                continue
            if what == "spacer_above":
                h = ws.row_dimensions[r].height
                if h != 10:
                    bad(f"{name} row {r} (spacer above section): height "
                        f"{h} pt, expected 10 pt")
                continue
            row = payload
            kind = row.get("type", "input")
            if kind == "spacer":
                continue
            exp_label = builder.label_of(short, r, row) or ""
            got_label = ws.cell(row=r, column=1).value or ""
            if got_label != exp_label:
                bad(f"{name} A{r}: label {got_label!r} != {exp_label!r}")
            for label in L.all_labels:
                c = L.col_of[label]
                cell = ws.cell(row=r, column=c)
                checked += 1
                if not L.in_span(row, label):
                    if cell.value is not None:
                        bad(f"{name} {label} row {r}: out-of-span cell "
                            f"holds {cell.value!r}, expected blank")
                    continue
                try:
                    expected = builder.cell_content(short, row, kind,
                                                    label, c)
                except ValueError as e:
                    bad(f"{name} row {r}: spec error {e}")
                    continue
                got = cell.value
                if kind == "growth_yoy":
                    reasons = builder.growth_block_reasons(short, row, label)
                    if reasons:
                        expected_comment = "YoY unavailable: " + "; ".join(reasons)
                        if not cell.comment or cell.comment.text != expected_comment:
                            bad(f"{name} {label} row {r}: comparability explanation missing or changed")
                if expected is None:
                    if got is not None:
                        bad(f"{name} {label} row {r} "
                            f"({row.get('label')!r}): expected blank, "
                            f"workbook holds {got!r}")
                elif isinstance(expected, str):
                    if got != expected:
                        bad(f"{name} {label} row {r} "
                            f"({row.get('label')!r}): formula {got!r} != "
                            f"expected {expected!r}")
                else:
                    if not isinstance(got, (int, float)) \
                            or isinstance(got, bool) \
                            or not close(float(got), float(expected)):
                        bad(f"{name} {label} row {r} "
                            f"({row.get('label')!r}): value {got!r} != "
                            f"spec {expected!r}")

    # collapsed rows, the visible check summary and the hidden check
    # counts are part of what the analyst relies on: verify them too
    for sheet in model["sheets"]:
        if sheet.get("kind") != "statement":
            continue
        name = bw.sanitize_sheet_name(sheet["name"])
        if name not in wb.sheetnames:
            continue
        ws = wb[name]
        got_a5 = ws.cell(row=bw.SUMMARY_ROW, column=1).value
        if got_a5 != builder.summary_formula(sheet):
            bad(f"{name} A{bw.SUMMARY_ROW}: check summary {got_a5!r} differs from the generated summary")
        checked += 1
        _o, _d, _a, end = bw.sheet_plan(sheet)
        expected_hidden = builder.expected_hidden_rows(sheet)
        got_hidden = {r for r in range(bw.DATA_START_ROW, end)
                      if ws.row_dimensions[r].hidden}
        if got_hidden != expected_hidden:
            bad(f"{name}: hidden rows {sorted(got_hidden ^ expected_hidden)} differ from the model "
                "(check, memo and collapsed rows are hidden; nothing else is)")
        checked += 1
    # a shortened label keeps its full text on a hidden sheet: the filing comparison reads it there
    if bw.LABELS_SHEET not in wb.sheetnames:
        bad(f"sheet {bw.LABELS_SHEET!r} (full row labels) missing")
    elif [list(r) for r in wb[bw.LABELS_SHEET].iter_rows(max_col=3, values_only=True)] != builder.label_sheet():
        bad(f"{bw.LABELS_SHEET}: full row labels differ from the model")
    exp_rows, _spans = builder.check_sheet_plan()
    if bw.CHECKS_SHEET not in wb.sheetnames:
        bad(f"sheet {bw.CHECKS_SHEET!r} (check counts) missing")
    else:
        cs = wb[bw.CHECKS_SHEET]
        got_rows = [list(r) for r in cs.iter_rows(values_only=True)]
        got_rows = [r[:5] + [None] * (5 - len(r[:5])) for r in got_rows]
        if got_rows != exp_rows:
            bad(f"{bw.CHECKS_SHEET}: check-count formulas differ from the model")
        if cs.sheet_state != "veryHidden":
            bad(f"{bw.CHECKS_SHEET} must stay veryHidden")
        checked += 1

    result = "pass" if not mismatches else "fail"
    record = {
        "tool": "workbook_check.py",
        "checked_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "model_json_sha256": sha256(model_path),
        "xlsx_sha256": sha256(xlsx_path),
        "cells_checked": checked,
        "mismatches": len(mismatches),
        "result": result,
        "note": ("Result is bound to these hashes; any later change to "
                 "the workbook invalidates it. A hash is an identity "
                 "control, not evidence the financial content is "
                 "correct."),
    }
    if record_path:
        Path(record_path).parent.mkdir(parents=True, exist_ok=True)
        with open(record_path, "w", encoding="utf-8") as f:
            json.dump(record, f, indent=1)
    if len(mismatches) > 25:
        print(f"... and {len(mismatches) - 25} more mismatches")
    print(f"{'PASS' if result == 'pass' else 'FAIL'}: {checked} cells "
          f"checked against model.json via the builder's own generator; "
          f"{len(mismatches)} mismatch(es). xlsx sha256 "
          f"{record['xlsx_sha256'][:16]}…")
    return 0 if result == "pass" else 1


ERROR_VALUES = {"#REF!", "#VALUE!", "#DIV/0!", "#NAME?", "#NUM!",
                "#N/A", "#NULL!"}


def recalc_scan(xlsx_path, record_path=None, timeout_seconds=60):
    """Recalculate a DISPOSABLE copy of the workbook with a real
    spreadsheet engine and inspect EVERY ordinary formula result —
    not just the designated check rows. Any spreadsheet error value
    (#REF!, #VALUE!, #DIV/0!, #NAME?, #NUM!, #N/A, #NULL!) is a
    FAILURE, reported with sheet, cell, row label, and period/column
    header. The deliberate missing-data marker is the empty string
    produced by the availability guards (and truly blank cells) —
    this generator never emits NA(), so every #N/A is unexpected.
    Exit 0 = clean; 1 = errors found; 3 = no engine or no cached
    results — an explicit LIMITATION: formula-string comparison and
    Python evaluation do NOT prove engine correctness. The scan is
    bound to the scanned file's SHA-256, and the recalculated copy is
    discarded — the delivered file is the one hashed here."""
    if not math.isfinite(timeout_seconds) or timeout_seconds <= 0:
        raise ValueError("recalc timeout must be positive")
    src_sha = sha256(xlsx_path)
    def limited(reason):
        print("RECALC LIMITATION: " + reason + " — engine correctness is UNVERIFIED, never passed.")
        update_recalc_record(record_path, src_sha, {"result": "limited", "reason": reason,
                                                   "timeout_seconds": timeout_seconds})
        return 3
    soffice = os.environ.get("WORKBOOK_CHECK_SOFFICE") \
        or shutil.which("soffice")
    if not soffice or not Path(soffice).exists():
        return limited("no spreadsheet engine available; formula-string comparison and Python evaluation are not recalculation")
    with tempfile.TemporaryDirectory() as td:
        cp = Path(td) / Path(xlsx_path).name
        shutil.copy(xlsx_path, cp)
        if sha256(cp) != src_sha:
            print("INPUT ERROR: disposable copy does not match the "
                  "source workbook")
            return 2
        try:
            p = subprocess.run([soffice,
                                "-env:UserInstallation=" + (Path(td) / "profile").as_uri(),
                                "--headless", "--convert-to", "xlsx",
                                "--outdir", str(Path(td) / "out"), str(cp)],
                               capture_output=True, text=True, timeout=timeout_seconds)
        except subprocess.TimeoutExpired:
            return limited(f"engine exceeded {timeout_seconds:g}-second timeout")
        except OSError as error:
            return limited(f"engine could not start: {error}")
        rp = Path(td) / "out" / cp.name
        if p.returncode != 0 or not rp.exists():
            return limited("engine conversion failed or produced no output")
        orig = load_workbook(xlsx_path)          # stored formulas
        rec = load_workbook(str(rp), data_only=True)  # cached results
        errors = []
        n_formula = n_cached = 0
        for ws in orig.worksheets:
            wr = rec[ws.title]
            for cells in ws.iter_rows():
                for c in cells:
                    v = c.value
                    if not (isinstance(v, str) and v.startswith("=")):
                        continue
                    n_formula += 1
                    got = wr.cell(row=c.row, column=c.column).value
                    if got is not None:
                        n_cached += 1
                    if isinstance(got, str) and got in ERROR_VALUES:
                        label = ws.cell(row=c.row, column=1).value
                        period = ws.cell(row=3, column=c.column).value
                        errors.append(
                            f"{ws.title}!{c.coordinate} "
                            f"(row {label!r}, column {period!r}): "
                            f"{got}")
        if n_formula and n_cached == 0:
            return limited("the recalculated copy carries NO cached results")
    for e in errors[:25]:
        print("FORMULA ERROR: " + e)
    if len(errors) > 25:
        print(f"... and {len(errors) - 25} more")
    result = "pass" if not errors else "fail"
    print(f"{'PASS' if not errors else 'FAIL'}: recalc scan — "
          f"{n_formula} formula cells recalculated by a real engine, "
          f"{len(errors)} error value(s). Scanned xlsx sha256 "
          f"{src_sha[:16]}… (this hash identifies the verified file; "
          "any later change invalidates the result)")
    update_recalc_record(record_path, src_sha, {"result": result, "formula_cells": n_formula,
                                              "errors": len(errors), "timeout_seconds": timeout_seconds})
    return 0 if not errors else 1


def update_recalc_record(record_path, src_sha, result):
    if record_path and Path(record_path).exists():
        try:
            rec_doc = json.loads(Path(record_path).read_text())
            if rec_doc.get("xlsx_sha256") == src_sha:
                rec_doc["recalc_scan"] = result
                Path(record_path).write_text(json.dumps(rec_doc,
                                                        indent=1))
            else:
                print("NOTE: record not updated — it binds a "
                      "different xlsx hash than the scanned file")
        except (OSError, json.JSONDecodeError):
            pass


def block_covers(L, block, period):
    """A filed block covers a period when the period sits inside the
    block's explicit 'periods' span. Spans have separate annual and
    interim sides ({min_label, max_label} bound annual columns;
    {min_q, max_q} bound interim columns; a max_label with no q-bounds
    excludes interim periods) — same semantics as row spans, delegated
    to Layout.spec_in_span so builder and checker can never disagree.
    A block without a span covers every period."""
    return L.spec_in_span(block.get("periods") or {}, period)


def dump_rows(model_path, xlsx_path, sheet_name, period, block_index, out, mapped=False):
    with open(model_path) as f:
        model = json.load(f)
    builder = bw.Builder(model)
    L = builder.layout
    if period not in L.col_of:
        print(f"INPUT ERROR: unknown period {period!r}")
        return 2
    target = None
    for sheet in model["sheets"]:
        if sheet.get("kind") == "statement" and sheet["name"] == sheet_name:
            target = sheet
    if target is None:
        print(f"INPUT ERROR: unknown statement sheet {sheet_name!r}")
        return 2
    # Select the ONE filed block this period belongs to. Blocks carry
    # role "filed" (default: the filed statement — face or era block) or
    # "analysis" (per-share, bridges, margins, WC days — never part of
    # the filed manifest). With several filed blocks on the sheet (face
    # + era blocks), each must carry an explicit 'periods' span so the
    # period maps to exactly one. Supplementary analysis and the
    # continuous summary stay in the workbook; they are simply not part
    # of the filed-statement comparison.
    blocks = target.get("blocks", [])
    if block_index is not None:
        if not 1 <= block_index <= len(blocks):
            raise ValueError("block-index is outside the statement blocks")
        chosen = [block_index]
    else:
        cands = [i + 1 for i, b in enumerate(blocks)
                 if b.get("role", "filed") == "filed"
                 and not b.get("months")
                 and block_covers(L, b, period)]
        if not cands or (not mapped and len(cands) != 1):
            print(f"INPUT ERROR: {len(cands)} filed blocks cover "
                  f"{period!r} on {sheet_name!r} "
                  f"(block numbers {cands}). Give each filed block an "
                  "explicit 'periods' span (face block: the latest "
                  "presentation's periods; each era block: its own "
                  "years) so every period maps to exactly one filed "
                  "block, or pass --block-index.")
            return 2
        chosen = cands
    wb = load_workbook(xlsx_path)
    ws = wb[bw.sanitize_sheet_name(sheet_name)]
    full = ({(s, r): t for s, r, t in wb[bw.LABELS_SHEET].iter_rows(min_row=2, max_col=3, values_only=True)}
            if bw.LABELS_SHEET in wb.sheetnames else {})
    caption = lambda r: full.get((ws.title, r)) or ws.cell(r, 1).value or ""  # noqa: E731  the label as the model holds it
    col = L.col_of[period]
    rows = []
    stable = saved_row_map(wb) if mapped else {}
    if mapped:
        expected = {(bw.sanitize_sheet_name(sheet_name), r):
                    (row["id"], bi + 1, row.get("type", "input"))
                    for what, r, row, bi in walk_rows(builder, target)
                    if what == "row" and row.get("id")}
        got = {key: value for key, value in stable.items() if key[0] == ws.title}
        if got != expected:
            raise ValueError("saved stable row bindings differ from the model; rebuild before mapped extraction")
        known = {r for what, r, _, _ in walk_rows(builder, target) if what in ("row", "mhdr", "title", "contents")}
        # Scan physical rows for numeric/formula content not bound to a
        # declared row. A pasted extra line must not disappear from a dump.
        for r in range(bw.DATA_START_ROW, ws.max_row + 1):
            if ws.cell(r, col).value is not None and r not in known:
                raise ValueError(f"unbound saved content at {ws.title}!{ws.cell(r, col).coordinate}")
    for what, r, payload, bi in walk_rows(builder, target):
        if what != "row":
            continue
        if bi + 1 not in chosen:
            continue
        row = payload
        kind = row.get("type", "input")
        if kind in ("spacer", "check", "growth_yoy") or row.get("memo") \
                or row.get("basis_memo_of"):
            continue
        if row.get("role") == "analysis":
            continue
        if kind == "label":
            # a filed caption line (no numeric cells): part of the
            # filed presentation wherever its span covers the period
            if L.in_span(row, period):
                if mapped:
                    if (ws.title, r) not in stable:
                        raise ValueError(f"mapped caption row {r} requires a stable row id")
                    rows.append({"row_id": stable[(ws.title, r)][0],
                                 "caption": caption(r),
                                 "worksheet_row": r, "cell": ws.cell(r, col).coordinate,
                                 "value": None, "row_type": kind})
                else:
                    rows.append(caption(r))
            continue
        # populated = the SAVED workbook holds content in this column
        if ws.cell(row=r, column=col).value is None:
            continue
        if mapped:
            if (ws.title, r) not in stable:
                raise ValueError(f"populated mapped row {r} requires a stable row id")
            rows.append({"row_id": stable[(ws.title, r)][0],
                         "caption": caption(r),
                         "worksheet_row": r, "cell": ws.cell(r, col).coordinate,
                         "value": ws.cell(r, col).value, "row_type": kind})
        else:
            rows.append(caption(r))
    payload = {"statement": sheet_name, "period": period, "rows": rows}
    if mapped:
        payload.update({"mode": "mapped_continuous", "extracted_from_saved_workbook": True,
                        "model_json_sha256": sha256(model_path), "xlsx_sha256": sha256(xlsx_path)})
    if out:
        with open(out, "w", encoding="utf-8") as f:
            json.dump(payload, f, indent=1)
        print(f"wrote {out} ({len(rows)} populated rows from the saved "
              "workbook)")
    else:
        print(json.dumps(payload))
    return 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("model_json")
    ap.add_argument("xlsx")
    ap.add_argument("--record", default=None,
                    help="write the hash-bound verification record here")
    ap.add_argument("--dump-rows", nargs=2, metavar=("SHEET", "PERIOD"),
                    default=None)
    ap.add_argument("--block-index", type=int, default=None,
                    help="with --dump-rows: restrict to the Nth block "
                    "(1-based, e.g. the face statement)")
    ap.add_argument("--out", default=None)
    ap.add_argument("--mapped", action="store_true",
                    help="dump saved stable row IDs and captions for mapped_continuous review")
    ap.add_argument("--recalc-timeout", type=float, default=60,
                    help="LibreOffice subprocess timeout in seconds (default 60); isolated profile always used")
    ap.add_argument("--recalc-scan", action="store_true",
                    help="also recalculate a disposable copy with a "
                    "real spreadsheet engine and fail on any ordinary "
                    "formula error value; exit 3 (limitation) when no "
                    "engine or no cached results are available")
    args = ap.parse_args()
    try:
        if args.dump_rows:
            return dump_rows(args.model_json, args.xlsx,
                             args.dump_rows[0], args.dump_rows[1],
                             args.block_index, args.out, args.mapped)
        rc = check_workbook(args.model_json, args.xlsx, args.record)
        if args.recalc_scan:
            rc2 = recalc_scan(args.xlsx, args.record, args.recalc_timeout)
            rc = rc or rc2
        return rc
    except (OSError, KeyError, json.JSONDecodeError, ValueError) as e:
        print(f"INPUT ERROR: {e}")
        return 2


if __name__ == "__main__":
    sys.exit(main())
