#!/usr/bin/env python3
"""Export the evaluated value of every row in a model.json, for other skills.

The delivered workbook stores subtotals, ratios and analysis sheets as formulas,
and a workbook written by openpyxl has no cached results. A reader therefore
needs either a spreadsheet engine or an expression evaluator. This script runs
the skill's own evaluator (verify_model.Evaluator, the same one the checks use)
and writes the results as plain numbers:

    python3 scripts/model_values.py RUN/model.json RUN/model_values.json \
        [--spec raw/analysis_spec.json] [--workbook RUN/model.xlsx] \
        [--cell-map raw/workbook_cell_map.json]

Output (format "build-company-model/values-1"):
    {"format", "generated", "model_sha256", "workbook_sha256", "spec_sha256",
     "cell_map": {"path", "sha256"},
     "periods": {"annual": [...], "quarterly": [...]},
     "spec": <analysis_spec.json, when given>,
     "rows": [{"token": "IS:rev", "sheet": "Income Statement", "id", "label",
               "type", "fmt", "values": {"FY2025": 8352.5, "1Q24": null, ...},
               "definition_changes": [...]   # only when the row has one
              }, ...],
     "errors": [...], "notes": [...]}

null means no number: not disclosed, not meaningful ("n.m.", e.g. growth across
a definition change), or outside the row's span. Values are in the model's own
units (see money_scale, shares_scale and unit.scale in analysis_spec.json).
Exit code 0 = every row evaluated, 1 = some rows failed (listed in "errors").
"""
import argparse
import hashlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from build_workbook import resolve_definition_changes  # noqa: E402
from verify_model import Evaluator  # noqa: E402

FORMAT = "build-company-model/values-1"


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def export(model_path, spec_path=None, workbook=None, cell_map=None):
    model = json.loads(Path(model_path).read_text())
    ev = Evaluator(model)
    out = {"format": FORMAT,
           "generated": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
           "model_sha256": sha(model_path),
           "workbook_sha256": sha(workbook) if workbook and Path(workbook).is_file() else None,
           "spec_sha256": sha(spec_path) if spec_path and Path(spec_path).is_file() else None,
           "cell_map": ({"path": str(Path(cell_map).resolve()), "sha256": sha(cell_map)}
                        if cell_map and Path(cell_map).is_file() else None),
           "periods": {"annual": ev.annual, "quarterly": ev.quarterly},
           "spec": json.loads(Path(spec_path).read_text()) if spec_path and Path(spec_path).is_file() else None,
           "rows": [], "errors": [],
           "notes": ["null = no number: not disclosed, not meaningful (n.m.), or outside the row's span",
                     "values are in the model's own units; see money_scale, shares_scale and unit.scale in spec",
                     "per-cell sources: cell_map (raw/workbook_cell_map.json) and the workbook's source column"]}
    for sheet in model["sheets"]:
        if sheet.get("kind") != "statement":
            continue
        short = sheet["short"]
        for block in sheet.get("blocks", []):
            if block.get("months"):
                # month-column tables are not on the period grid; their quarterly roll-ups are rows
                out["notes"].append(f"{short}: monthly table {block.get('title', '')!r} not exported "
                                    "(read its quarterly roll-up rows)")
                continue
            for row in block.get("rows", []):
                rid = row.get("id")
                if not rid or row.get("type") in ("label", "spacer"):
                    continue
                rec = {"token": f"{short}:{rid}", "sheet": sheet["name"], "id": rid,
                       "label": row.get("label", ""), "type": row.get("type", "input"),
                       "fmt": row.get("fmt", "num"), "values": {}}
                if block.get("role"):
                    rec["block_role"] = block["role"]
                try:
                    for label in ev.labels:
                        rec["values"][label] = ev.value(short, rid, label)
                except (ValueError, ArithmeticError) as exc:
                    out["errors"].append(f"{short}:{rid}: {exc}")
                    rec["values"] = {}
                    rec["error"] = str(exc)
                _o_short, _o_row, changes = resolve_definition_changes(ev.rows, short, row)
                if changes:
                    rec["definition_changes"] = changes
                out["rows"].append(rec)
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("model")
    ap.add_argument("out")
    ap.add_argument("--spec")
    ap.add_argument("--workbook")
    ap.add_argument("--cell-map")
    a = ap.parse_args(argv)
    out = export(a.model, a.spec, a.workbook, a.cell_map)
    Path(a.out).write_text(json.dumps(out, indent=1))
    print(json.dumps({"rows": len(out["rows"]), "errors": len(out["errors"]), "out": str(a.out)}))
    return 1 if out["errors"] else 0


if __name__ == "__main__":
    sys.exit(main())
