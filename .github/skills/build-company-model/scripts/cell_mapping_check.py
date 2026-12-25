#!/usr/bin/env python3
"""Verify registered observations survive into the saved workbook.

Usage: cell_mapping_check.py raw/ saved.xlsx --model model.json
       [--evaluated recalculated.xlsx] [--require-notes]

The map is raw/workbook_cell_map.json {"cells": [{metric_id, period,
sheet, row_id, expected_value, status, value_kind?}]}. `sheet` is either
model short name or final worksheet name. Source coverage, not the map,
determines the expected value. Every actual applicable cell and every
recorded sourced nonactual observation must map. N/D is genuinely blank.
For formula cells an evaluated saved copy must provide the same formula
and a finite matching cache. Missing caches block completion, never pass.
Exit 0 pass, 1 fail, 2 input error, 3 blocked (unfinished evidence/cache).
"""
import argparse
import json
import math
import sys
from pathlib import Path

from openpyxl import load_workbook
from openpyxl.utils import get_column_letter

from build_workbook import (Layout, build_registry, sheet_plan,
                            DATA_START_COL, HDR_LABEL_ROW)
from coverage_check import is_number, observation_error
from grid_audit import full_labels


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def same_value(left, right):
    if is_number(left) and is_number(right):
        return math.isclose(left, right, rel_tol=1e-10, abs_tol=1e-9)
    return type(left) is type(right) and left == right


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("raw_dir", type=Path)
    ap.add_argument("workbook", type=Path)
    ap.add_argument("--model", required=True, type=Path)
    ap.add_argument("--evaluated", type=Path)
    ap.add_argument("--require-notes", action="store_true")
    ap.add_argument("--register", help="Unified register filename within raw/")
    ap.add_argument("--observations", help="Unified coverage filename within raw/")
    args = ap.parse_args()
    failures, blocked, checked = [], [], 0
    try:
        raw = args.raw_dir
        model = read_json(args.model)
        maps = read_json(raw / "workbook_cell_map.json")["cells"]
        if not isinstance(maps, list) or not all(isinstance(c, dict) for c in maps):
            raise ValueError("map cells must be a list of objects")
        pairs = []
        if bool(args.register) != bool(args.observations):
            raise ValueError("--register and --observations must be supplied together")
        if not args.register and (raw / "metric_register.json").exists():
            args.register = "metric_register.json"
            args.observations = "selected_observations.json"
        if args.register:
            pairs.append((args.register, args.observations))
        else:
            pairs.append(("kpi_register.json", "kpi_coverage.json"))
            note_present = (raw / "note_detail_register.json").exists()
            if note_present or args.require_notes:
                pairs.append(("note_detail_register.json", "note_detail_coverage.json"))
        metrics, observations = {}, {}
        for reg_file, obs_file in pairs:
            reg = read_json(raw / reg_file)
            coverage = read_json(raw / obs_file)
            for metric in reg["metrics"]:
                mid = metric["metric_id"]
                if mid in metrics:
                    raise ValueError(f"duplicate metric id {mid}")
                metrics[mid] = metric
            for obs in coverage["cells"]:
                key = (obs["metric_id"], obs["period"])
                if key in observations:
                    raise ValueError(f"duplicate observation {key}")
                if key[0] not in metrics:
                    raise ValueError(f"orphan observation {key}")
                observations[key] = obs
        expected = {(mid, period) for mid, metric in metrics.items()
                    if args.register or metric.get("kind") == "actual"
                    for period in metric.get("applicable_periods", [])}
        expected.update(key for key, obs in observations.items()
                        if metrics[key[0]].get("kind") != "actual"
                        and obs.get("status") == "sourced")
        if not expected:
            raise ValueError("no expected observations; empty mapping cannot certify a workbook")
        map_by_key = {}
        for record in maps:
            key = (record["metric_id"], record["period"])
            if key in map_by_key:
                raise ValueError(f"duplicate cell mapping {key}")
            map_by_key[key] = record
            if key[0] not in metrics:
                # Legacy pair mode can check a subset of a unified map.
                if args.register:
                    failures.append(f"orphan mapping {key}")
            elif key not in expected:
                failures.append(f"out-of-scope mapping {key}")
        registry, sheet_names, _ = build_registry(model)
        layout = Layout(model["periods"])
        wb = load_workbook(args.workbook, data_only=False)
        values_wb = load_workbook(args.evaluated or args.workbook, data_only=True)
        evaluated_formulas = load_workbook(args.evaluated, data_only=False) if args.evaluated else wb
        if args.evaluated:
            # A matching formula alone is insufficient: a stale evaluated copy
            # can retain that formula while its dependencies have changed.
            for original_ws in wb:
                if original_ws.title not in evaluated_formulas:
                    failures.append(f"evaluated copy missing sheet {original_ws.title}")
                    continue
                compared_ws = evaluated_formulas[original_ws.title]
                occupied = {c.coordinate for c in original_ws._cells.values() if c.value is not None}
                occupied.update(c.coordinate for c in compared_ws._cells.values() if c.value is not None)
                for address in occupied:
                    if not same_value(original_ws[address].value, compared_ws[address].value):
                        failures.append(f"evaluated copy changed input/formula "
                                        f"{original_ws.title}!{address}")
            if set(wb.sheetnames) != set(evaluated_formulas.sheetnames):
                failures.append("evaluated copy has a different worksheet set")
        row_specs = {}
        for sheet in model["sheets"]:
            if sheet.get("kind") != "statement":
                continue
            for op in sheet_plan(sheet)[0]:
                if op[0] == "row" and op[3].get("id"):
                    block = sheet["blocks"][op[2]]
                    row_specs[(sheet["short"], op[3]["id"])] = (op[3], block, op[1])
        full = full_labels(wb)
        locations = {}
        for key in sorted(expected):
            label = f"{key[0]} / {key[1]}"
            if key not in observations:
                blocked.append(f"{label}: missing evidence record")
                continue
            obs = observations[key]
            status = obs.get("status")
            kind = obs.get("value_kind", "exact")
            if status not in ("sourced", "ndisclosed", "pending", "inaccessible"):
                failures.append(f"{label}: invalid status {status!r}")
                continue
            if status == "sourced":
                error = observation_error(obs)
                if error:
                    failures.append(f"{label}: {error}")
                    continue
                value = obs["value"] if kind in ("exact", "approx") else obs["reported_text"]
            else:
                value = None
                if obs.get("value") is not None:
                    failures.append(f"{label}: unavailable observation has a numeric value")
            if status in ("pending", "inaccessible"):
                blocked.append(f"{label}: evidence {status}")
            if key not in map_by_key:
                failures.append(f"{label}: missing workbook mapping")
                continue
            record = map_by_key[key]
            if record.get("status") != status or record.get("value_kind", "exact") != kind:
                failures.append(f"{label}: map status/value_kind differs from coverage")
            if "expected_value" not in record or not same_value(record["expected_value"], value):
                failures.append(f"{label}: map expected_value differs from coverage")
            short = record.get("sheet")
            if short not in registry:
                matches = [s for s, name in sheet_names.items() if name == short]
                short = matches[0] if len(matches) == 1 else None
            rid = record.get("row_id")
            if short not in registry or rid not in registry[short]:
                failures.append(f"{label}: unknown sheet/row_id mapping")
                continue
            sheet_name = sheet_names[short]
            row_spec, block, row_num = row_specs[(short, rid)]
            months = block.get("months")
            if months:
                if key[1] not in months:
                    failures.append(f"{label}: period absent from monthly row")
                    continue
                col_num = DATA_START_COL + months.index(key[1])
                # Monthly header is immediately above the block's first row.
                header_row = min(registry[short][r["id"]] for r in block["rows"] if r.get("id")) - 1
            else:
                col_num = layout.col_of.get(key[1])
                header_row = HDR_LABEL_ROW
            if col_num is None:
                failures.append(f"{label}: period absent from workbook layout")
                continue
            address = f"{get_column_letter(col_num)}{row_num}"
            location = (sheet_name, address)
            if location in locations:
                failures.append(f"{label}: same saved cell also maps {locations[location]}")
            locations[location] = label
            if sheet_name not in wb or sheet_name not in values_wb:
                failures.append(f"{label}: worksheet missing in saved/evaluated workbook")
                continue
            ws = wb[sheet_name]
            if full.get((sheet_name, row_num), ws.cell(row_num, 1).value) != row_spec.get("label", ""):
                failures.append(f"{label}: saved row label differs from model registry")
            if ws.cell(header_row, col_num).value != key[1]:
                failures.append(f"{label}: saved period header differs from mapping")
            actual = ws[address].value
            if ws[address].data_type == "f":
                if value is None:
                    failures.append(f"{label}: unavailable observation must be blank, not a formula")
                    continue
                if (sheet_name not in evaluated_formulas
                        or evaluated_formulas[sheet_name][address].value != actual):
                    failures.append(f"{label}: evaluated copy formula does not match saved workbook")
                    continue
                actual = values_wb[sheet_name][address].value
                if actual is None:
                    blocked.append(f"{label}: formula cache unavailable; recalculate and supply --evaluated")
                    continue
            elif args.evaluated and not same_value(values_wb[sheet_name][address].value, actual):
                failures.append(f"{label}: evaluated copy hardcode differs from saved workbook")
            if not same_value(actual, value):
                failures.append(f"{label}: {sheet_name}!{address} has {actual!r}, expected {value!r}")
            if status == "sourced" and kind == "approx":
                note = str(ws.cell(row_num, 2).value or "")
                comment = str(ws[address].comment.text if ws[address].comment else "")
                if obs["reported_text"] not in note + comment:
                    failures.append(f"{label}: saved approximate qualifier is missing")
            checked += 1
        wb.close()
        values_wb.close()
        if evaluated_formulas is not wb:
            evaluated_formulas.close()
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        print("INPUT ERROR: " + str(exc))
        return 2
    overall = "fail" if failures else "blocked" if blocked else "pass"
    print("CELL_MAPPING: " + json.dumps({"overall": overall, "checked": checked,
          "expected": len(expected), "failures": failures, "blocked": blocked}, sort_keys=True))
    return 1 if failures else 3 if blocked else 0


if __name__ == "__main__":
    sys.exit(main())
