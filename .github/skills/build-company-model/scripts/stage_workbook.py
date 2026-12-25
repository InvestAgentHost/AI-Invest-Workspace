"""Build a nonfinal workbook from an explicit reviewed slice of research.

The snapshot never changes the master register, observations, selections or
pipeline state. Scope exclusions are deferred work, never fabricated N/A.
"""
import copy
import json
import os
from pathlib import Path
import re
import shutil
import unicodedata

import model_pipeline as pipeline
from build_workbook import Layout, TOKEN_RE, sanitize_sheet_name, validate_row_options


def _layout_scope(model, metrics):
    """Require real source homes and reject references outside this layout."""
    grid = Layout(model["periods"])
    pipeline.require(grid.all_labels and len(grid.all_labels) == len(set(grid.all_labels)),
                     "Checkpoint needs unique, explicit period labels")
    homes, rows, names, shorts = {}, {}, set(), set()
    allowed = {"input", "label", "spacer", "calc", "check", "subtotal", "link",
               "growth_yoy", "monthly_rollup"}
    for sheet in model["sheets"]:
        name = sanitize_sheet_name(sheet["name"])
        pipeline.require(name and name not in names, "Duplicate/empty checkpoint sheet name")
        names.add(name)
        pipeline.require(sheet.get("kind") in {"statement", "table"},
                         f"{name}: invalid sheet kind")
        if sheet["kind"] == "table":
            pipeline.require(not sheet.get("blocks"), f"{name}: table cannot hide statement inputs")
            continue
        short = sheet.get("short")
        pipeline.require(short and short not in shorts, "Duplicate/empty statement short name")
        shorts.add(short)
        for block in sheet.get("blocks", []):
            labels = block.get("months") or grid.all_labels
            pipeline.require(len(labels) == len(set(labels)), "Duplicate monthly period labels")
            for row in block.get("rows", []):
                kind = row.get("type", "input")
                pipeline.require(kind in allowed, f"{name}: invalid row type {kind}")
                validate_row_options(row, labels)
                rid = row.get("id")
                if kind not in {"label", "spacer"}:
                    pipeline.require(rid and (short, rid) not in rows, "Missing/duplicate row ID")
                if rid:
                    pipeline.require((short, rid) not in rows, "Duplicate row ID")
                    rows[short, rid] = row
                mids = row.get("metric_ids") or ([row["metric_id"]] if row.get("metric_id") else [])
                if row.get("metric_ids") is not None:
                    pipeline.require(isinstance(row["metric_ids"], list) and len(row["metric_ids"]) >= 2
                                     and len(set(row["metric_ids"])) == len(row["metric_ids"])
                                     and not row.get("metric_id"),
                                     f"{name}:{rid}: metric_ids lists two or more distinct identities")
                if mids:
                    row_periods = []
                    for mid in mids:
                        pipeline.require(mid in metrics, f"Unknown row metric_id {mid}")
                        pipeline.require(kind == "input" and mid not in homes,
                                         f"{mid}: duplicate or non-input source home")
                        periods = [p for p in metrics[mid]["applicable_periods"] if p in labels]
                        if block.get("months"):
                            periods = [p for p in periods if p in row.get("applicable_periods", labels)]
                        else:
                            periods = [p for p in periods if grid.spec_in_span(row, p)
                                       and grid.spec_in_span(block.get("periods", {}), p)]
                        pipeline.require(periods, f"{mid}: source home has no applicable checkpoint periods")
                        pipeline.require(not set(periods) & set(row_periods),
                                         f"{name}:{rid}: identities on one row must cover different periods")
                        row_periods += periods
                        homes[mid] = periods
                elif kind == "input":
                    pipeline.require(False, f"{name}:{rid}: input requires an accepted metric_id")
                else:
                    pipeline.require(not row.get("values"), f"{name}:{rid}: unregistered input values")
    # Check references even when missing inputs would prevent formula evaluation.
    for (short, rid), row in rows.items():
        refs = []
        for field in ("expr", "expr_q"):
            if row.get(field):
                refs.extend((m.group(1) or "", m.group(2)) for m in TOKEN_RE.finditer(row[field]))
        for expr in row.get("period_expr", {}).values():
            if expr:
                refs.extend((m.group(1) or "", m.group(2)) for m in TOKEN_RE.finditer(expr))
        for ref in [row.get("ref"), *row.get("period_ref", {}).values()]:
            if ref:
                parts = ref.split(":")
                pipeline.require(len(parts) <= 2, f"{rid}: malformed row reference")
                refs.append((parts[0] if len(parts) == 2 else "", parts[-1]))
        refs.extend(("", child) for child in row.get("children", []))
        if row.get("of"):
            refs.append(("", row["of"]))
        for prefix, target in refs:
            pipeline.require((prefix.rstrip(":") or short, target) in rows,
                             f"{short}:{rid}: unknown input/formula reference {prefix}{target}")
    pipeline.require(homes, "Checkpoint has no registered statement inputs; empty shell rejected")
    return homes, grid.all_labels


def _master_inputs(root, layout):
    paths = [root / "raw" / "metric_register.json", root / "raw" / "document_plan.json", layout]
    paths.extend(p for p in (root / "raw").glob("*") if p.is_file() and p.name != "execution_state.json")
    paths.extend(sorted((root / "raw" / "observations").glob("*.jsonl")))
    return {str(p.resolve()): pipeline.digest(p) for p in paths if p.is_file()}


def _record_documents(record):
    ids = set()
    if record.get("source", {}).get("doc_id"):
        ids.add(record["source"]["doc_id"])
    if record.get("doc_id"):
        ids.add(record["doc_id"])
    ids.update(c["doc_id"] for c in record.get("checks", []) if c.get("doc_id"))
    return ids


def _invalid_constant(value):
    raise ValueError(f"Nonfinite JSON number {value}")


def _drift(before, after):
    return sorted(p for p in set(before) | set(after) if before.get(p) != after.get(p))


def _wrap_metadata(rows, widths):
    """Wrap generated metadata into physical rows; leave source tables alone.

    Conservative display widths account for wide CJK characters. Every text
    character and dictionary style survives; numeric values are never split.
    """
    def chunks(value, width):
        if not isinstance(value, str) or not value:
            return [value]
        remaining, parts = value, []
        limit = max(8, int(width * 0.85))
        while remaining:
            used, end = 0, 0
            for character in remaining:
                cost = 2 if unicodedata.east_asian_width(character) in {"W", "F"} else 1
                if used + cost > limit:
                    break
                used += cost
                end += 1
            if end < len(remaining):
                word_end = remaining.rfind(" ", 0, end + 1) + 1
                if word_end > 0:
                    end = word_end
            parts.append(remaining[:end])
            remaining = remaining[end:]
        return parts

    wrapped = []
    for row in rows:
        columns = []
        for index, cell in enumerate(row):
            width = widths[min(index, len(widths) - 1)]
            if isinstance(cell, dict):
                columns.append([{**cell, "text": part} for part in chunks(cell.get("text", ""), width)])
            else:
                columns.append(chunks(cell, width))
        for line in range(max(map(len, columns), default=1)):
            wrapped.append([parts[line] if line < len(parts) else "" for parts in columns])
    return wrapped


def checkpoint(root, layout, phase, reason, soffice=None):
    """Return a bounded mechanical result; all errors leave a failure manifest."""
    root, layout = Path(root).resolve(), Path(layout).resolve()
    run = root / "outputs" / "checkpoints" / pipeline.stamp()
    run.mkdir(parents=True)
    manifest_path = run / "phase_manifest.json"
    manifest = {"run": str(run), "workbook": None, "phase": phase, "reason": reason,
                "status": "working_issues", "final": False, "scope": {}, "deferred": [], "deferred_scopes": [],
                "checks": [], "master_input_hashes": {},
                "note": "Nonfinal checkpoint. Mechanical checks only; independent source, presentation and visual review remain pending. Full master scope remains open."}
    pipeline.write(manifest_path, manifest)
    try:
        pipeline.require(phase in {"core", "supporting"}, "Invalid checkpoint phase")
        pipeline.require(isinstance(reason, str) and reason.strip(), "A checkpoint needs a scope/reason label")
        manifest["master_input_hashes"] = _master_inputs(root, layout)
        pipeline.write(manifest_path, manifest)
        master = pipeline.read(root / "raw" / "metric_register.json")
        master_metrics = master["metrics"]
        pipeline.require(isinstance(master_metrics, list), "Malformed master register")
        metrics = {}
        for metric in master_metrics:
            mid = metric.get("metric_id")
            periods = metric.get("applicable_periods")
            pipeline.require(isinstance(mid, str) and mid and mid not in metrics,
                             "Missing/duplicate master metric_id")
            pipeline.require(isinstance(periods, list) and periods and
                             all(isinstance(p, str) and p for p in periods) and len(periods) == len(set(periods)),
                             f"{mid}: malformed master applicable_periods")
            metrics[mid] = metric
        model = pipeline.read(layout)
        homes, labels = _layout_scope(model, metrics)
        manifest["scope"] = {"periods": labels, "metrics": homes,
                             "original_requested_annual_years": model.get("company", {}).get("requested_annual_years"),
                             "included_cells": sum(map(len, homes.values()))}
        for mid, metric in metrics.items():
            excluded = [p for p in metric["applicable_periods"] if p not in homes.get(mid, [])]
            if excluded:
                manifest["deferred"].append({"metric_id": mid, "periods": excluded,
                    "reason": "No source home in reviewed checkpoint layout" if mid not in homes
                              else "Outside explicit checkpoint row/period scope"})
        for metric_scope, schedule in (("kpi", "kpi"), ("note", "balance_sheet_notes")):
            if not any(metrics[mid]["scope"] == metric_scope for mid in homes):
                admitted = any(m.get("scope") == metric_scope for m in metrics.values())
                manifest["deferred_scopes"].append({"scope": schedule, "status": "pending",
                    "reason": "Schedule not included in this checkpoint" if admitted
                              else "No accepted identities in captured register; schedule research/coverage assessment remains pending"})
        manifest["deferred_observation_ids"] = []
        manifest["deferred_selections"] = []
        pipeline.write(manifest_path, manifest)
        raw = run / "raw"
        (raw / "observations").mkdir(parents=True)
        if (root / "raw" / "analysis_spec.json").exists():
            shutil.copy2(root / "raw" / "analysis_spec.json", raw / "analysis_spec.json")
        if (root / "raw" / "cover_spec.json").exists():
            shutil.copy2(root / "raw" / "cover_spec.json", raw / "cover_spec.json")
        if sorted((root / "raw" / "guidance").glob("*.jsonl")):
            # the Guide History travels with checkpoints too (its actual links need the rows in scope)
            shutil.copytree(root / "raw" / "guidance", raw / "guidance")
        # Validate accepted identity only inside the checkpoint. The complete
        # master register is retained byte-for-byte and its exclusions recorded.
        subset = []
        for mid, periods in homes.items():
            metric = copy.deepcopy(metrics[mid])
            metric["applicable_periods"] = periods
            for field in ("comparable_prev", "comparability_reasons"):
                if field in metric:
                    metric[field] = {p: v for p, v in metric[field].items() if p in periods}
            subset.append(metric)
        pipeline.write(raw / "metric_register.json", {"metrics": subset})
        pipeline.registry(raw)
        retained, doc_ids = [], set()
        for path in sorted((root / "raw" / "observations").glob("*.jsonl")):
            for line_no, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                if not line.strip():
                    continue
                try:
                    record = json.loads(line, parse_constant=_invalid_constant)
                except ValueError as exc:
                    raise ValueError(f"{path.name}:{line_no}: malformed JSONL: {exc}") from exc
                pipeline.require(isinstance(record, dict), f"{path.name}:{line_no}: observation must be an object")
                mid, period = record.get("metric_id"), record.get("period")
                pipeline.require(mid in metrics and period in metrics[mid]["applicable_periods"] and
                                 record.get("observation_id") and record.get("status") in pipeline.STATUSES,
                                 f"{path.name}:{line_no}: malformed observation identity/status/period")
                if period in homes.get(mid, []):
                    retained.append(record)
                    doc_ids.update(_record_documents(record))
                else:
                    manifest["deferred_observation_ids"].append(record["observation_id"])
        source_choices = root / "raw" / "selections.json"
        choices = []
        if source_choices.exists():
            for choice in pipeline.read(source_choices)["selections"]:
                mid, period = choice.get("metric_id"), choice.get("period")
                pipeline.require(mid in metrics and period in metrics[mid]["applicable_periods"],
                                 "Malformed selection identity/period")
                if period in homes.get(mid, []):
                    choices.append(choice)
                else:
                    manifest["deferred_selections"].append(choice)
        pipeline.write(raw / "selections.json", {"selections": choices})
        pipeline.require(any(r.get("status") == "sourced" and pipeline.number(r.get("value")) and
                             metrics[r["metric_id"]].get("scope") == "statement" and
                             metrics[r["metric_id"]].get("kind") == "actual" and
                             metrics[r["metric_id"]].get("measurement_type") in {"stock", "flow"}
                             for r in retained),
                         "No populated actual financial statement content; empty shell rejected")
        plan = pipeline.read(root / "raw" / "document_plan.json")
        docs = {d["id"]: d for d in plan["documents"]}
        pipeline.require(len(docs) == len(plan["documents"]), "Duplicate master document IDs")
        pipeline.require(doc_ids <= set(docs), "Selected observation names unknown source document")
        snapshot_docs, source_hashes = [], {}
        for did in sorted(doc_ids):
            doc = copy.deepcopy(docs[did])
            for field, sha in (("cached_path", "sha256"), ("parsed_path", "parsed_sha256")):
                if doc.get(field):
                    source = (root / doc[field]).resolve()
                    pipeline.require(source.is_file() and pipeline.digest(source) == doc.get(sha),
                                     f"Source cache changed: {did}/{field}")
                    doc[field] = str(source)
                    manifest["master_input_hashes"][str(source)] = doc[sha]
                    source_hashes[str(source)] = doc[sha]
            snapshot_docs.append(doc)
        pipeline.write(raw / "document_plan.json", {"documents": snapshot_docs})
        (raw / "observations" / "checkpoint.jsonl").write_text(
            "".join(json.dumps(r, ensure_ascii=False, allow_nan=False) + "\n" for r in retained), encoding="utf-8")
        # Finish a coherent capture before numerical work. Subsequent master
        # research may evolve independently of these already-copied inputs.
        capture_hashes = _master_inputs(root, layout)
        capture_hashes.update({p: pipeline.digest(p) for p in source_hashes if Path(p).is_file()})
        capture_drift = _drift(manifest["master_input_hashes"], capture_hashes)
        pipeline.require(not capture_drift, "Master inputs changed during snapshot capture: " + ", ".join(capture_drift))
        manifest["snapshot_captured_at"] = pipeline.stamp()
        manifest["retained_source_hashes"] = source_hashes
        pipeline.write(manifest_path, manifest)
        pipeline.merge(run)
        cells = pipeline.read(raw / "selected_observations.json")["cells"]
        meaningful = [c for c in cells if c["status"] == "sourced" and pipeline.number(c.get("value"))
                      and metrics[c["metric_id"]]["scope"] == "statement"
                      and metrics[c["metric_id"]]["kind"] == "actual"
                      and metrics[c["metric_id"]]["measurement_type"] in {"flow", "stock"}]
        pipeline.require(meaningful, "No populated actual financial statement content; empty shell rejected")
        pending = [{"metric_id": c["metric_id"], "period": c["period"], "status": c["status"]}
                   for c in cells if c["status"] in {"pending", "inaccessible"}]
        manifest["scope"]["unresolved_selected_cells"] = pending
        manifest["scope"]["populated_statement_cells"] = len(meaningful)
        # The stage's annual-window check uses its explicit window; original
        # scope is retained in the manifest and full master register.
        model.setdefault("company", {})["requested_annual_years"] = len(model["periods"].get("annual", []))
        cover = next((s for s in model["sheets"] if s["name"] == "Cover"), None)
        if cover is None:
            cover = {"name": "Cover", "kind": "table", "table": [], "col_widths": [30, 70]}
            model["sheets"].insert(0, cover)
        pipeline.require(cover.get("kind") == "table" and isinstance(cover.get("table"), list),
                         "Checkpoint Cover must be a table")
        scope_name = "Checkpoint Scope"
        pipeline.require(not any(s["name"] == scope_name for s in model["sheets"]),
                         "Checkpoint Scope is reserved for the generated scope record")
        scope_rows = [["WORKING DRAFT — NOT FINAL", ""],
                      ["Phase / reason", f"{phase}: {reason}"],
                      ["Included period columns", ", ".join(labels)],
                      ["Review status", "Mechanical checks only; independent source, presentation and visual review pending."],
                      ["Full scope", "Master scope remains open; exclusions below are deferred work, never N/A."],
                      ["Included source identities", str(len(homes))],
                      ["Deferred identities / cells", f"{len(manifest['deferred'])} / {sum(len(d['periods']) for d in manifest['deferred'])}"],
                      ["Included / deferred details", "See Checkpoint Scope worksheet and phase_manifest.json."],
                      ["Pending schedules", ", ".join(s["scope"] for s in manifest["deferred_scopes"]) or "See scoped metric/period details"],
                      ["Unresolved selected cells", str(len(pending))]]
        detail_rows = [["Status", "Source identity", "Periods / remaining work"]]
        detail_rows += [["Included", mid, ", ".join(periods)] for mid, periods in homes.items()]
        detail_rows += [["Deferred", d["metric_id"], ", ".join(d["periods"])] for d in manifest["deferred"]]
        detail_rows += [[s["status"], "Schedule: " + s["scope"], s["reason"]] for s in manifest["deferred_scopes"]]
        detail_rows += [["Pending", c["metric_id"], c["period"] + ": " + c["status"]] for c in pending]
        detail_widths = [18, 45, 70]
        model["sheets"].append({"name": scope_name, "kind": "table", "table": _wrap_metadata(detail_rows, detail_widths),
                                "col_widths": detail_widths})
        # front_page.py puts these lines at the top of the Cover; the host's own rows stay as they are
        cover["draft"] = scope_rows
        pipeline.write(run / "layout.json", model)
        pipeline.assemble(run, run / "layout.json", analysis_skip_missing=True)
        pf = pipeline.preflight(soffice)
        pipeline.require(pf["openpyxl"], "This Python lacks openpyxl")
        env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
        if pf["soffice"]:
            env["WORKBOOK_CHECK_SOFFICE"] = pf["soffice"]
        checks = manifest["checks"]
        checks.append(pipeline.call("build_workbook.py", [run / "model.json", run / "model.xlsx"], run / "build.log", env))
        if checks[-1]["exit_code"] == 0:
            manifest["workbook"] = str(run / "model.xlsx")
            if pf["soffice"]:      # results beside the formulas, so a preview of the checkpoint shows figures; never a reason to stop
                stored = pipeline.call("store_results.py", [run / "model.xlsx"], run / "stored_results.log", env, timeout=300)
                if stored["exit_code"] != 0:
                    manifest["preview_note"] = "The calculated results could not be stored; previews show empty formula cells."
            checks.append(pipeline.call("verify_model.py", [run / "model.json", run / "model.xlsx"], run / "formulas.log", env))
            # Pending evidence can make a tie-out unavailable. Preserve its
            # failed check and classify only pure missing-input results as limited.
            if pending and checks[-1]["exit_code"] in {1, 2}:
                failures = [line for line in (run / "formulas.log").read_text().splitlines() if line.startswith("FAIL:")]
                pending_periods = {c["period"] for c in pending}

                def only_pending_gaps(line):
                    # a required_where check that could not run only in periods whose inputs are pending
                    m = re.search(r"not evaluated in (.+?) \(a value it needs", line)
                    return bool(m) and set(x.strip() for x in m.group(1).split(",")) <= pending_periods
                if failures and all("OFF or UNVERIFIED: no numeric result" in line or
                                    "period columns with <50% of in-span input coverage" in line or
                                    only_pending_gaps(line) for line in failures):
                    checks[-1]["limitation"] = "Selected input evidence pending; no numeric error waived"
            checks.append(pipeline.call("workbook_check.py", [run / "model.json", run / "model.xlsx", "--record",
                run / "verification.json", "--recalc-scan"], run / "workbook.log", env, timeout=65))
            checks.append(pipeline.call("cell_mapping_check.py", [raw, run / "model.xlsx", "--model", run / "model.json"],
                                        run / "cell_mapping.log", env))
        failed = [c for c in checks if c["exit_code"] not in {0, 3} and not c.get("limitation")]
        limited = pending or [c for c in checks if c["exit_code"] == 3 or c.get("limitation")]
        generation_failed = checks[0]["exit_code"] != 0
        manifest["status"] = "working_issues" if failed or generation_failed else "working_limited" if limited else "working_checked"
        if generation_failed:
            manifest["error"] = "Workbook generation failed or timed out; no validated workbook artifact is available."
        manifest["model_sha256"] = pipeline.digest(run / "model.json")
        if manifest["workbook"]:
            manifest["workbook_sha256"] = pipeline.digest(run / "model.xlsx")
        # Retained evidence bytes are still shared with the master cache and
        # must remain immutable. Later register/observation evolution is merely
        # newer research; it cannot invalidate the coherent captured generation.
        changed_sources = [p for p, sha in source_hashes.items()
                           if not Path(p).is_file() or pipeline.digest(p) != sha]
        later_hashes = _master_inputs(root, layout)
        later_hashes.update({p: pipeline.digest(p) for p in source_hashes if Path(p).is_file()})
        manifest["later_master_input_drift"] = _drift(manifest["master_input_hashes"], later_hashes)
        if manifest["later_master_input_drift"]:
            manifest["snapshot_note"] = "Master research evolved after capture; this immutable checkpoint reflects the recorded captured generation."
        if changed_sources:
            manifest["status"] = "working_issues"
            manifest["error"] = "Retained source bytes changed during checkpoint: " + ", ".join(changed_sources)
        pipeline.write(manifest_path, manifest)
        return {**manifest, "manifest": str(manifest_path)}
    except (ValueError, KeyError, OSError, TypeError, AttributeError) as exc:
        manifest["status"] = "working_issues"
        manifest["error"] = str(exc)
        pipeline.write(manifest_path, manifest)
        raise ValueError(f"{exc}; checkpoint failure manifest: {manifest_path}") from exc
