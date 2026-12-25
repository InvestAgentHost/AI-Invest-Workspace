#!/usr/bin/env python3
"""Independent audit, step A0: write grid.csv (one line per row x period column) and
grid_summary.md from the SAVED workbook, with formula results from a recalculated copy.

Usage:
  python3 audit_grid.py WORKBOOK.xlsx AUDIT_DIR [--soffice PATH] [--no-recalc]

grid.csv columns: sheet, row, label, section, row_type, period, value, comment, row_id,
model_row_type. row_type comes from the cell itself (input = typed value or blank, formula,
check, empty = a row with no values at all), so it also works on a workbook edited by hand.
row_id and model_row_type come from the hidden '_Model Row Map' when it exists; on a hand-edited
workbook they can be stale, which is why the matcher does not use them.

A formula cell whose result is blank or an error counts as blank. Without a spreadsheet engine
(or with --no-recalc) formula values are left blank and the summary says so: never treat that
grid as complete.
"""
import argparse
import csv
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import openpyxl
from openpyxl.reader import excel as reader

PER = re.compile(r"^(FY\d{4}|[1-4]Q\d{2})$")
HEADER_ROW = 3          # period labels (verify_model.py HDR_LABEL_ROW)
SKIP = {"Cover", "Charts", "Guide Scorecard", "Guide History", "Definition Changes", "Blank Cell Audit", "Sources"}


def recalc_copy(src, soffice=None, timeout=300):
    """Recalculate a disposable copy; return (path, None) or (None, reason)."""
    soffice = soffice or os.environ.get("WORKBOOK_CHECK_SOFFICE") or shutil.which("soffice")
    if not soffice or not Path(soffice).exists():
        return None, "no spreadsheet engine"
    td = tempfile.mkdtemp(prefix="audit_grid_")
    cp = Path(td) / "in.xlsx"
    shutil.copy(src, cp)
    try:
        p = subprocess.run([soffice, "-env:UserInstallation=" + (Path(td) / "profile").as_uri(), "--headless",
                            "--convert-to", "xlsx", "--outdir", str(Path(td) / "out"), str(cp)],
                           capture_output=True, text=True, timeout=timeout)
    except (subprocess.TimeoutExpired, OSError) as exc:
        return None, "engine failed: %s" % exc
    out = Path(td) / "out" / "in.xlsx"
    if p.returncode != 0 or not out.exists():
        return None, "engine produced no output"
    return str(out), None


def row_map(wb):
    if "_Model Row Map" not in wb.sheetnames:
        return {}
    m = {}
    for i, row in enumerate(wb["_Model Row Map"].iter_rows(values_only=True)):
        if i == 0 or not row or row[0] is None or row[2] is None:
            continue
        m[(str(row[0]), int(row[2]))] = (str(row[1] or ""), str(row[4] or ""))
    return m


def full_labels(wb):
    """{(sheet, row): full label} where the sheet shows a shortened one (workbooks from build-company-model v1.8 on)."""
    if "_Model Labels" not in wb.sheetnames:
        return {}
    return {(s, r): t for s, r, t in wb["_Model Labels"].iter_rows(min_row=2, max_col=3, values_only=True)}


def build_grid(src, recalculated=None):
    # without the charts: one that Excel wrote can be more than openpyxl can read, and the audit needs the cells only
    find, reader.find_images = reader.find_images, lambda *_a: ([], [])
    try:
        wf = openpyxl.load_workbook(src, data_only=False)
        wv = openpyxl.load_workbook(recalculated, data_only=True) if recalculated else None
    finally:
        reader.find_images = find
    rmap, names = row_map(wf), full_labels(wf)
    rows_out, summary = [], []
    for ws in wf.worksheets:
        if ws.title in SKIP or ws.title.startswith("_") or ws.sheet_state != "visible":
            continue
        vs = wv[ws.title] if wv is not None and ws.title in wv.sheetnames else None
        cols = {c.column: str(c.value).strip() for c in ws[HEADER_ROW]
                if c.value is not None and PER.match(str(c.value).strip())}
        if not cols:
            continue
        section = ""
        n_rows = n_inputs = n_blank = 0
        for r in range(HEADER_ROW + 1, ws.max_row + 1):
            label = ""
            for c in (1, 2):
                v = ws.cell(row=r, column=c).value
                if isinstance(v, str) and v.strip() and not v.startswith("="):
                    label = v.strip()
                    break
            if not label:
                continue
            full = names.get((ws.title, r), "")          # on a hand-edited workbook the row may hold another label now
            if full.startswith(re.sub(r"\s*\([^()]*\)$", "", label)):
                label = full
            cells = []
            for col in cols:
                fv = ws.cell(row=r, column=col).value
                vv = vs.cell(row=r, column=col).value if vs is not None else (None if isinstance(fv, str) and fv.startswith("=") else fv)
                cells.append((col, fv, vv))
            has_any = any(fv is not None for _, fv, _ in cells)
            # a section title; beside it may stand its unit and source, which are words, no figure
            if re.match(r"^\d+\.\s", label) and not any(isinstance(fv, (int, float)) or str(fv or "").startswith("=") for _, fv, _ in cells):
                # the unit and source beside the title belong to it: readers match rows by them ("per ton")
                beside = next((str(fv).split("   (folded")[0].strip() for _, fv, _ in cells if fv), "")
                section = label + (" (%s)" % beside if beside else "")
                continue
            if not has_any and not any(vv is not None for _, _, vv in cells):
                kind = "empty"
            else:
                kind = "check" if re.match(r"(?i)^check\b", label) else None
            n_rows += 1
            rid, mtype = rmap.get((ws.title, r), ("", ""))
            for col, fv, vv in cells:
                is_formula = isinstance(fv, str) and fv.startswith("=")
                rtype = kind or ("formula" if is_formula else "input")
                if isinstance(vv, (int, float)) and not isinstance(vv, bool):
                    val = vv
                else:
                    val = "" if vv in (None, "") or (isinstance(vv, str) and vv.startswith("#")) else str(vv)
                if rtype == "input":
                    n_inputs += 1
                    if val == "":
                        n_blank += 1
                cm = ws.cell(row=r, column=col).comment
                rows_out.append([ws.title, r, label, section, rtype, cols[col], val,
                                 (cm.text[:200].replace("\n", " ") if cm else ""), rid, mtype])
        summary.append((ws.title, n_rows, n_inputs, n_blank))
    return rows_out, summary


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("workbook")
    ap.add_argument("audit_dir")
    ap.add_argument("--soffice")
    ap.add_argument("--no-recalc", action="store_true")
    a = ap.parse_args(argv)
    os.makedirs(a.audit_dir, exist_ok=True)
    rec, why = (None, "--no-recalc given") if a.no_recalc else recalc_copy(a.workbook, a.soffice)
    rows, summary = build_grid(a.workbook, rec)
    with open(os.path.join(a.audit_dir, "grid.csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["sheet", "row", "label", "section", "row_type", "period", "value", "comment",
                    "row_id", "model_row_type"])
        w.writerows(rows)
    with open(os.path.join(a.audit_dir, "grid_summary.md"), "w", encoding="utf-8") as f:
        if rec is None:
            f.write("LIMITATION: formula results not recalculated (%s); formula cells read as blank.\n\n" % why)
        f.write("| sheet | rows | input cells | blank input cells |\n|---|---|---|---|\n")
        for s in summary:
            f.write("| %s | %d | %d | %d |\n" % s)
    print("grid lines: %d | sheets: %d | input cells: %d | blank input cells: %d%s" % (
        len(rows), len(summary), sum(s[2] for s in summary), sum(s[3] for s in summary),
        "" if rec else " | LIMITATION: not recalculated (%s)" % why))
    return 0


if __name__ == "__main__":
    sys.exit(main())
