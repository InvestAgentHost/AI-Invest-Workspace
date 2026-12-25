#!/usr/bin/env python3
"""Build a NEW historical workbook using the approved shared style profile.

Default requires reviewed declarations and an independent raw-file audit.
--draft creates a conspicuously unverified preview. This never edits an existing
company workbook or any valuation extension. Engine recalculation is a later gate.
"""
from __future__ import annotations

import argparse
import json
import math
import unicodedata
from datetime import date
from pathlib import Path

from openpyxl import Workbook
from openpyxl.formatting.rule import CellIsRule
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.workbook.properties import CalcProperties

from model_contract import (DATA_START_ROW, cell_meta, contents_offset, is_number,
                            load_style, model_issues, sanitize_sheet_name,
                            ordered_sheets, sheet_role, tab_color, display_value)
from model_engine import FormulaPlan, Layout
from source_audit import audit_sources
from provenance import EvidenceIndex

# Keep build_registry import-compatible for existing initial-export helpers.
from model_contract import build_registry

PROFILE = load_style()


def fitted_height(text, width, minimum, font_size=10.5):
    """Conservative content fit, including explicit line breaks and CJK width."""
    units = lambda s: sum(2 if unicodedata.east_asian_width(c) in "WF" else 1 for c in str(s))
    capacity = max(4, (width - 2) * 10.5 / font_size)
    lines = sum(max(1, math.ceil(units(line) / capacity)) for line in str(text or "").split("\n"))
    heights = PROFILE["heights"]
    if lines == 1: return minimum
    if lines == 2: return max(minimum, heights["two_lines"])
    return max(minimum, heights["three_lines"] + (lines - 3) * 16)


class Builder:
    def __init__(self, model, draft=False):
        self.model, self.draft = model, draft
        self.evidence_index = EvidenceIndex(model)
        self.plan = FormulaPlan(model)
        self.layout = self.plan.layout
        self.registry, self.sheet_names = self.plan.registry, self.plan.sheet_names
        self.style, self.colors = PROFILE, PROFILE["colors"]
        self.wb = Workbook()
        self.wb.remove(self.wb.active)
        self.wb.calculation = CalcProperties(calcId=0, fullCalcOnLoad=True, forceFullCalc=True)
        self.wb.properties.title = model.get("company", {}).get("name", "Historical research workbook")
        self.wb.properties.description = (
            "Historical 10-K/10-Q export. DRAFT — unverified."
            if draft else "Source-bound historical export; run engine recalculation and verification before release."
        )

    def font(self, role="body", color="text", bold=False, italic=False):
        return Font(name=self.style["font"], size=self.style["sizes"][role],
                    color=self.colors.get(color, color), bold=bold, italic=italic)

    def text(self, ws, r, c, value):
        cell = ws.cell(r, c, value)
        # External source text is always literal, never executable spreadsheet text.
        if isinstance(value, str): cell.data_type = "s"
        return cell

    def band(self, ws, row, title, last_col, role="section"):
        for ci in range(1, last_col + 1):
            cell = ws.cell(row, ci)
            cell.fill = PatternFill("solid", fgColor=self.colors["title"])
            cell.font = self.font(role, "white", bold=True)
            cell.alignment = Alignment(vertical="center", wrap_text=True)
        ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=last_col)
        self.text(ws, row, 1, title)
        ws.row_dimensions[row].height = fitted_height(
            title, self.style["widths"]["label"] + (last_col - 1) * self.style["widths"]["period"],
            self.style["heights"][role], self.style["sizes"][role])

    def base(self, name, last_col, title, scope):
        ws = self.wb.create_sheet(sanitize_sheet_name(name))
        ws.sheet_view.showGridLines = False
        ws.sheet_view.zoomScale = self.style["zoom"]
        self.band(ws, 1, ("DRAFT · " if self.draft else "") + title, last_col, "title")
        ws.merge_cells(start_row=2, start_column=1, end_row=2, end_column=last_col)
        cell = self.text(ws, 2, 1, scope)
        cell.font = self.font("note", "note")
        cell.fill = PatternFill("solid", fgColor=self.colors["date_fill"])
        cell.alignment = Alignment(wrap_text=True, vertical="center")
        cell.border = Border(bottom=Side(style="thin", color=self.colors["border"]))
        ws.row_dimensions[2].height = fitted_height(
            scope, self.style["widths"]["label"] + (last_col - 1) * self.style["widths"]["period"],
            self.style["heights"]["note"], self.style["sizes"]["note"])
        ws.sheet_properties.pageSetUpPr.fitToPage = True
        ws.page_setup.orientation = "landscape"
        ws.page_setup.paperSize = ws.PAPERSIZE_A3
        ws.page_setup.fitToWidth = 1
        ws.page_setup.fitToHeight = 0
        return ws

    def table_profile(self, sheet_name, headers):
        """Reader-facing layout hints for the compact operating schedules.

        These tables are intentionally kept as clean data panels.  The profile
        only affects widths, number display and row spacing, never the values or
        source bindings in the model.
        """
        name = str(sheet_name or "")
        h = [str(x or "").strip().casefold() for x in headers]
        p = {"label": 28, "metric": 28, "period": 15, "body": 20,
             "column_widths": {}, "formats": {}, "group_first": False, "quarter_headers": False}
        if name == "Segment EBITDA":
            p.update(label=28, period=15)
        elif name == "Segment Financials":
            p.update(label=24, metric=34, period=15, group_first=True)
        elif name == "Operating Metrics":
            # Basis and long operating labels need room to wrap.  Site and ton
            # counts are whole reported units, while tons per site is a ratio.
            p.update(label=38, metric=18, period=15, body=22,
                     column_widths={1: 38})
            for i, key in enumerate(h):
                if "sites" in key or "tons (000s)" in key:
                    p["formats"][i + 1] = "num"
                elif "tons per site" in key:
                    p["formats"][i + 1] = "num1"
        elif name == "Capital Allocation":
            p.update(label=38, period=15)
        elif name == "Debt & Leases":
            p.update(label=40, period=15)
        elif name == "Goodwill & Intangibles":
            p.update(label=36, period=15)
        elif name == "Share & Distribution":
            p.update(label=42, period=15)
            for i, key in enumerate(h):
                if "eps" in key or "per common share" in key:
                    p["formats"][i + 1] = "ps"
        elif name == "Service Line Revenue":
            p.update(label=38, period=15)
        # A quarter/YTD header is visually distinct whenever a table carries it.
        p["quarter_headers"] = any("q1" in key or "q2" in key or "q3" in key or "q4" in key or "ytd" in key for key in h)
        return p

    def statement(self, sheet):
        short = sheet["short"]
        co = self.model.get("company", {})
        scope = sheet.get("scope") or " | ".join(str(v) for v in (
            co.get("currency"), co.get("units") or co.get("scale"), co.get("reporting_framework"),
            f"As of {co['as_of_date']}" if co.get("as_of_date") else None) if v)
        ws = self.base(sheet["name"], self.layout.last_col, sheet.get("title", sheet["name"]), scope)
        ws.sheet_properties.tabColor = tab_color(sheet)
        widths, heights = self.style["widths"], self.style["heights"]
        ws.column_dimensions["A"].width = widths["label"]
        notes = any(row.get("note") for block in sheet.get("blocks", []) for row in block.get("rows", []))
        ws.column_dimensions["B"].width = widths["note"] if notes else widths["gutter"]
        ws.column_dimensions["B"].hidden = bool(notes)
        ws.column_dimensions["B"].outlineLevel = 1 if notes else 0
        ws.column_dimensions["B"].collapsed = bool(notes)
        ws.row_dimensions[3].height = heights["header"]
        ws.row_dimensions[4].height = heights["date"]
        ws.row_dimensions[5].height = heights["note"]
        metric_header = self.text(ws, 3, 1, "Metric")
        metric_header.font = self.font("header", "white", bold=True)
        metric_header.fill = PatternFill("solid", fgColor=self.colors["annual_header"])
        metric_header.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        basis_note = self.text(ws, 5, 1, "Units / period basis: see section notes")
        basis_note.font = self.font("note", "note")
        basis_note.fill = PatternFill("solid", fgColor=self.colors["date_fill"])
        basis_note.alignment = Alignment(vertical="center")
        for info in self.layout.entries:
            label, ci = info["label"], self.layout.col_of[info["label"]]
            ws.column_dimensions[get_column_letter(ci)].width = widths["period"]
            color = "annual_header" if label in self.layout.annual_labels else "quarter_header"
            cell = self.text(ws, 3, ci, label)
            cell.font = self.font("header", "white", bold=True)
            cell.fill = PatternFill("solid", fgColor=self.colors[color])
            cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
            if info.get("end"):
                cell = ws.cell(4, ci, date.fromisoformat(info["end"]))
                cell.number_format = "yyyy-mm-dd"
                cell.font = self.font("date", "note")
                cell.fill = PatternFill("solid", fgColor=self.colors["date_fill"])
                cell.alignment = Alignment(horizontal="center", vertical="center")
            grain = info.get("grain", "annual" if label in self.layout.annual_labels else "discrete")
            self.text(ws, 5, ci, grain).font = self.font("note", "note")
        for ci in self.layout.scrap_cols:
            ws.column_dimensions[get_column_letter(ci)].width = widths["separator"]
        ws.freeze_panes = "C6"
        ws.print_title_rows = "1:5"
        if sheet.get("contents"):
            for i, block in enumerate(sheet.get("blocks", []), DATA_START_ROW):
                cell = self.text(ws, i, 1, block["title"])
                target = self.plan.block_rows[short][i - DATA_START_ROW]
                safe_name = ws.title.replace("'", "''")
                cell.hyperlink = f"#'{safe_name}'!A{target}"
                cell.font = self.font("note", "link")
                ws.row_dimensions[i].height = fitted_height(block["title"], widths["label"], heights["note"], 9)
        for bi, block in enumerate(sheet.get("blocks", [])):
            r = self.plan.block_rows[short][bi]
            self.band(ws, r, block["title"], self.layout.last_col)
            r += 1
            if block.get("note"):
                ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=self.layout.last_col)
                cell = self.text(ws, r, 1, block["note"])
                cell.font = self.font("note", "note")
                cell.alignment = Alignment(wrap_text=True, vertical="center")
                ws.row_dimensions[r].height = fitted_height(
                    block["note"], widths["label"] + (self.layout.last_col - 1) * widths["period"], heights["note"], 9)
                r += 1
            for row in block.get("rows", []):
                kind = row.get("type", "input")
                if kind == "spacer":
                    ws.row_dimensions[r].height = heights["gap"]
                    r += 1
                    continue
                if kind == "note":
                    ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=self.layout.last_col)
                    cell = self.text(ws, r, 1, row.get("label", ""))
                    cell.font = self.font("note", "note")
                    cell.alignment = Alignment(wrap_text=True, vertical="center")
                    ws.row_dimensions[r].height = fitted_height(
                        row.get("label", ""), widths["label"] + (self.layout.last_col - 1) * widths["period"], heights["note"], 9)
                    r += 1
                    continue
                ratio = row.get("fmt") in {"pct", "x"} or kind.startswith("growth_")
                total = row.get("bold", False) or kind == "subtotal"
                variant = row.get("font_variant", "")
                row_bold = total or variant in {"bold", "bold_italic"}
                row_italic = ratio or variant in {"italic", "bold_italic"}
                minimum = heights["total"] if total else heights["ratio"] if ratio else heights["body"]
                label = self.text(ws, r, 1, row.get("label", row["id"]))
                label.font = self.font(bold=row_bold, italic=row_italic)
                label.alignment = Alignment(horizontal="left", vertical="center", wrap_text=True,
                                            indent=int(row.get("indent", 0)))
                # Use explicit white for the unstriped rows.  Artifact Tool and
                # some spreadsheet renderers interpret a fill with no type as
                # black, which makes an otherwise clean table unreadable.
                stripe = PatternFill("solid", fgColor="F8FBFE") if r % 2 == 0 else PatternFill("solid", fgColor="FFFFFF")
                for ci in range(1, self.layout.last_col + 1):
                    ws.cell(r, ci).fill = stripe
                h = fitted_height(label.value, widths["label"] - int(row.get("indent", 0)) * 2, minimum)
                ws.row_dimensions[r].height = max(h, row.get("row_height", 0))
                if row.get("note"):
                    cell = self.text(ws, r, 2, row["note"])
                    cell.font = self.font("note", "note")
                    cell.alignment = Alignment(wrap_text=True, vertical="center")
                    # Column B is a hidden audit-note column.  Its text should
                    # not dictate the visible row height of the data table.
                    ws.row_dimensions[r].height = max(
                        ws.row_dimensions[r].height,
                        min(fitted_height(row["note"], widths["note"], minimum, 9), 28),
                    )
                for period in self.layout.labels:
                    ci = self.layout.col_of[period]
                    value = self.plan.cell_value(short, row, period)
                    cell = ws.cell(r, ci, value)
                    formula = isinstance(value, str) and value.startswith("=")
                    if isinstance(value, str) and not formula: cell.data_type = "s"
                    color = "input" if is_number(value) else "link" if formula and "!" in value else "text"
                    cell.font = self.font(color=color, bold=row_bold, italic=row_italic)
                    cell.number_format = self.style["formats"][row.get("fmt", "pct" if kind.startswith("growth_") else "num")]
                    cell.alignment = Alignment(horizontal="right", vertical="center", wrap_text=False)
                    if kind == "check" and formula:
                        tolerance = row.get("tolerance", 1e-9)
                        ws.conditional_formatting.add(cell.coordinate, CellIsRule(
                            operator="notBetween", formula=[str(-tolerance), str(tolerance)],
                            fill=PatternFill("solid", fgColor=self.colors["error_fill"]),
                            font=self.font(color="error_text", bold=True)))
                if total:
                    for ci in [1, *self.layout.col_of.values()]:
                        cell = ws.cell(r, ci)
                        cell.fill = PatternFill("solid", fgColor=self.colors["subtotal"])
                        cell.border = Border(top=Side(style="thin", color=self.colors["border"]))
                r += 1
            ws.row_dimensions[r].height = heights["gap"]
        ws.print_options.horizontalCentered = False

    def table(self, sheet):
        rows = sheet.get("table", [])
        evidence = {(e["row"], e["column"]): e for e in sheet.get("cell_evidence", [])}
        last_col = max(2, max((len(r) for r in rows), default=2))
        ws = self.base(sheet["name"], last_col, sheet.get("title", sheet["name"]), sheet.get("scope", ""))
        ws.sheet_properties.tabColor = tab_color(sheet)
        is_contents = sheet_role(sheet) == 'contents'
        ws.row_dimensions[3].height = 8
        headers = [str(v or "") for v in (rows[0] if rows else [])]
        header_keys = [h.strip().casefold() for h in headers]
        has_source_col = bool(headers) and header_keys[-1] in {"source", "source ref", "source id", "source key"}
        is_notes_archive = str(sheet.get("name", "")).casefold() == "notes & source coverage"
        is_material_note = str(sheet.get("name", "")).casefold() == "note"
        profile = self.table_profile(sheet.get("name", ""), headers)
        support_names = {"Segment EBITDA", "Segment Financials", "Operating Metrics",
                         "Capital Allocation", "Debt & Leases", "Goodwill & Intangibles",
                         "Share & Distribution", "Service Line Revenue"}
        is_support = sheet.get("name") in support_names
        import re as _re
        for ci in range(1, last_col + 1):
            htxt = headers[ci - 1] if ci - 1 < len(headers) else ""
            hkey = htxt.strip().casefold()
            if is_notes_archive:
                width = {1: 24, 2: 24, 3: 18, 4: 72, 5: 48}.get(ci, 24)
            elif is_material_note:
                # Material-note schedules need a wide narrative column and
                # compact numeric columns.  The prior generic table widths
                # made long debt and tax labels wrap into unreadable blocks.
                width = {1: 26, 2: 62, 3: 16, 4: 16, 5: 18}.get(ci, 20)
            elif is_support:
                if ci in profile.get("column_widths", {}):
                    width = profile["column_widths"][ci]
                elif ci == 1:
                    width = profile["label"]
                elif ci == 2 and len(headers) > 2 and header_keys[1] in {"metric", "basis", "unit"}:
                    width = profile["metric"]
                else:
                    width = profile["period"]
            elif ci == 1:
                width = 60 if is_contents else 26
            elif is_contents:
                width = 100
            elif has_source_col and ci == last_col:
                width = 48
            elif _re.fullmatch(r"FY\d{4}(?:Q[1-4])?(?: YTD)?", htxt.strip()):
                width = 15
            elif hkey in {"total sites", "total tons (000s)", "fy2022", "fy2023", "fy2024", "fy2025"}:
                width = 15
            elif hkey in {"metric", "scope"}:
                width = 28
            else:
                width = 24
            ws.column_dimensions[get_column_letter(ci)].width = width
        ws.auto_filter.ref = f"A4:{get_column_letter(last_col)}{max(4, 3 + len(rows))}"
        previous_note_section = None
        previous_group = None
        for ri, record in enumerate(rows, 4):
            h = self.style["heights"]["contents" if is_contents else "body"]
            first_value = str(record[0] if record else "")
            second_value = str(record[1] if len(record) > 1 else "")
            is_note_section_start = bool(is_material_note and ri > 4 and first_value and first_value != previous_note_section)
            if is_material_note and first_value:
                previous_note_section = first_value
            is_total = (first_value.casefold() in {"total", "total collection", "consolidated"}
                        or second_value.casefold() in {"total assets", "segment ebitda"}
                        or first_value.casefold().startswith(("total ", "net ", "free cash flow", "cash after")))
            group_key = first_value if (is_support and profile.get("group_first")) else None
            is_group_start = bool(group_key and group_key != previous_group and ri > 4)
            if group_key:
                previous_group = group_key
            stripe = PatternFill("solid", fgColor="F8FBFE") if (ri > 4 and ri % 2 == 0) else PatternFill("solid", fgColor="FFFFFF")
            for ci, value in enumerate(record, 1):
                # Repeat section labels only on the first row of each section
                # in the visible sheet.  Preserve the literal model value so
                # verification remains exact, and hide only the repeated label
                # through a font color matching the row fill.
                repeated_note_label = bool(is_material_note and ci == 1 and ri > 4 and first_value == previous_note_section and not is_note_section_start)
                cell = self.text(ws, ri, ci, display_value(value))
                # Notes has a second logical header before the source-key map.
                # Keep it visually distinct while retaining the table's filter
                # header at row 4.
                header = ri == 4 or (is_notes_archive and first_value.casefold() == "source key")
                is_numeric_value = is_number(value)
                cell_color = "white" if header else "input" if is_numeric_value else "text"
                if repeated_note_label:
                    cell_color = "F8FBFE" if ri % 2 == 0 else "FFFFFF"
                cell.font = self.font("header" if header else "note", cell_color,
                                      bold=header or is_total or is_note_section_start or (is_group_start and ci == 1))
                if not header:
                    cell.fill = PatternFill("solid", fgColor=(self.colors["subtotal"] if (is_total or is_note_section_start) else ("F8FBFE" if ri % 2 == 0 else "FFFFFF")))
                cell.border = (Border(top=Side(style="medium", color=self.colors["title"]),
                                      bottom=Side(style="hair", color=self.colors["border"]))
                               if is_note_section_start else
                               Border(top=Side(style="medium", color=self.colors["title"]),
                                      bottom=Side(style="hair", color=self.colors["border"])) if is_group_start else
                               Border(bottom=Side(style="hair", color=self.colors["border"])) if ri > 4 else Border())
                if is_number(value):
                    ref = evidence.get((ri - 4, ci - 1), {})
                    if ref.get("table"):
                        ref = self.evidence_index.resolve({"id": ref.get("metric", f"cell_{ri}_{ci}")}, ref["period_label"], ref)
                    fmt = ref.get("fmt", profile.get("formats", {}).get(ci, sheet.get("default_fmt", "num")))
                    if is_support and sheet.get("name") == "Operating Metrics":
                        metric_key = first_value.casefold()
                        if "tons per site" in metric_key:
                            fmt = "num1"
                        elif "site" in metric_key or "tons" in metric_key:
                            fmt = "num"
                    cell.number_format = self.style["formats"].get(fmt, self.style["formats"][sheet.get("default_fmt", "num")])
                cell.alignment = Alignment(horizontal="center" if header else ("right" if is_numeric_value else "left"), vertical="center", wrap_text=True)
                htxt = headers[ci - 1] if ci - 1 < len(headers) else ""
                hkey = htxt.strip().casefold()
                if header:
                    hcolor = "quarter_header" if profile.get("quarter_headers") and ("q" in hkey or "ytd" in hkey) else "annual_header"
                    cell.fill = PatternFill("solid", fgColor=self.colors[hcolor])
                cell_width = ({1: 24, 2: 24, 3: 18, 4: 72, 5: 48}.get(ci, 24) if is_notes_archive else
                              {1: 26, 2: 62, 3: 16, 4: 16, 5: 18}.get(ci, 20) if is_material_note else
                              (profile.get("column_widths", {}).get(ci, profile["label"] if ci == 1 else profile["metric"] if ci == 2 and len(headers) > 2 and header_keys[1] in {"metric", "basis", "unit"} else profile["period"]) if is_support else
                              (60 if ci == 1 and is_contents else 26 if ci == 1 else 100 if is_contents else 48 if has_source_col and ci == last_col else 15 if _re.fullmatch(r"FY\d{4}(?:Q[1-4])?(?: YTD)?", htxt.strip()) or hkey in {"total sites", "total tons (000s)"} else 28 if hkey in {"metric", "scope"} else 24)))
                if not is_contents:h = max(h, fitted_height(value, cell_width, h, 10 if header else 9))
            # Source strings are references, not narrative. Cap visible schedule
            # rows so one long provenance list cannot make the sheet unusable.
            if has_source_col and not is_contents and ri > 4:
                h = min(h, 42)
            if is_notes_archive and ri > 4:
                # Coverage notes contain long URLs and methodology text.  Keep
                # fitted heights for the first note block instead of forcing
                # every row to 24pt, which clips wrapped text in rows 22-26.
                h = min(h, 48)
            if is_material_note and ri > 4:
                # Long note metrics should wrap cleanly in the narrative column
                # while keeping the section hierarchy visible.
                h = min(max(h, 22), 54)
            if is_total and ri > 4: h = max(h, self.style["heights"]["total"])
            ws.row_dimensions[ri].height = h
        ws.freeze_panes = "D5" if is_support and header_keys[:3] == ["metric", "unit", "basis"] else "B5"
        if is_contents:
            for ri in range(5, 4 + len(rows)):
                target = str(ws.cell(ri, 1).value or "")
                if target in self.sheet_names.values():
                    ws.cell(ri, 1).hyperlink = f"#'{target.replace(chr(39), chr(39)*2)}'!A1"
                    ws.cell(ri, 1).font = self.font("note", "link", bold=True)

    def run(self, output, workspace=None, overwrite=False):
        output = Path(output)
        if output.exists() and not overwrite:
            raise FileExistsError("Initial export will not overwrite a workbook; use a new path")
        if not self.draft:
            issues = model_issues(self.model)
            if issues: raise ValueError("Declaration gate failed:\n" + "\n".join(issues))
            audit = audit_sources(self.model, workspace or Path.cwd())
            if audit["status"] != "PASS":
                raise ValueError("Original-source audit failed:\n" + json.dumps(audit, ensure_ascii=False, indent=2))
        for sheet in ordered_sheets(self.model["sheets"]):
            if sheet.get("kind") == "statement": self.statement(sheet)
            elif sheet.get("kind") == "table": self.table(sheet)
            else: raise ValueError(f"Unknown sheet kind: {sheet.get('kind')}")
        output.parent.mkdir(parents=True, exist_ok=True)
        self.wb.save(output)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("model", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--workspace", type=Path, default=Path.cwd())
    parser.add_argument("--draft", action="store_true", help="Unverified visual preview; never a release")
    # No generic --overwrite: existing manually edited workbooks use scoped editing.
    args = parser.parse_args()
    model = json.loads(args.model.read_text(encoding="utf-8"))
    Builder(model, draft=args.draft).run(args.output, workspace=args.workspace)
    print(json.dumps({"status": "DRAFT" if args.draft else "BUILT_PENDING_ENGINE_AND_AGENT_REVIEW",
                      "output": str(args.output)}, ensure_ascii=False))


if __name__ == "__main__":
    main()
