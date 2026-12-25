#!/usr/bin/env python3
"""File-backed execution for accepted company-model research.

Research and semantic source decisions remain with the host. This CLI caches
documents, validates/merges accepted observations, assembles a reviewed layout,
and builds versioned workbooks without executing commands from source files.
See references/execution.md for contracts. No network or LLM service required.
"""
import argparse
import copy
from datetime import datetime, timezone
import hashlib
import importlib.util
import json
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time

SCRIPTS = Path(__file__).resolve().parent
STATUSES = {"sourced", "ndisclosed", "inaccessible", "pending"}
IDENTITY = ("basis_id", "kind", "measurement_type")


def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def write(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    data = json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=path.parent,
                                     delete=False) as f:
        f.write(data)
        tmp = Path(f.name)
    try:
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def digest(path):
    h = hashlib.sha256()
    with Path(path).open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def stamp():
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")


def require(ok, message):
    if not ok:
        raise ValueError(message)


def number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def object_digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False,
                                     allow_nan=False).encode()).hexdigest()


def path_key(root, p):
    """Fingerprint key for a file: relative to the workspace or the skill's scripts, so a workspace
    restored into another folder (session_pack.py unpack) keeps the same fingerprints."""
    p = Path(p).resolve()
    for prefix, base in (("ws:", Path(root).resolve()), ("skill:", SCRIPTS.resolve())):
        try:
            return prefix + p.relative_to(base).as_posix()
        except ValueError:
            pass
    return str(p)


def stored_path(root, p):
    """A path to write into a manifest: workspace-relative when inside the workspace."""
    p = Path(p).resolve()
    try:
        return p.relative_to(Path(root).resolve()).as_posix()
    except ValueError:
        return str(p)


def workspace_path(root, s):
    """Read back a stored_path (old manifests hold absolute paths)."""
    p = Path(s)
    return p if p.is_absolute() else Path(root) / p


def plan_fingerprint(root, evidence=False):
    plan = read(Path(root) / "raw" / "document_plan.json")
    if not evidence:
        # Narrow administrative allowlist, never source identity, status,
        # eligibility, resolution, scope or content hashes.
        admin = {"review_receipt", "review_receipts", "reviewed_at", "last_checked_at"}
        plan["documents"] = [{k: v for k, v in doc.items() if k not in admin}
                             for doc in plan["documents"]]
    return object_digest(plan)


def evidence_fingerprint(root):
    raw = Path(root) / "raw"
    return object_digest({name: digest(raw / name) for name in
                          ("document_plan.json", "kpi_register.json", "kpi_coverage.json",
                           "note_detail_register.json", "note_detail_coverage.json",
                           "candidate_decisions.json", "inventory_keywords.json", "kpi_admission.json",
                           "open_questions.json", "schedule_decisions.json", "pictures.json",
                           "blank_recheck.json", "filings.json")
                          if (raw / name).is_file()})


def preflight(soffice=None):
    engine = soffice or os.environ.get("WORKBOOK_CHECK_SOFFICE") or shutil.which("soffice")
    if not engine and Path("/Applications/LibreOffice.app/Contents/MacOS/soffice").is_file():
        engine = "/Applications/LibreOffice.app/Contents/MacOS/soffice"
    return {"python": sys.executable, "openpyxl": importlib.util.find_spec("openpyxl") is not None,
            "soffice": str(Path(engine).resolve()) if engine and Path(engine).is_file() else None,
            "research": "Host supplies issuer-authorized documents and reviewed observations; no automatic research API."}


def init(root):
    root = Path(root)
    for name in ("raw/observations", "raw/cache", "outputs"):
        (root / name).mkdir(parents=True, exist_ok=True)
    # Do not manufacture a denominator or mark an empty plan complete.
    for name, content in (("document_plan.json", {"documents": []}),
                          ("metric_register.json", {"metrics": []})):
        path = root / "raw" / name
        if not path.exists():
            write(path, content)
    from execution_progress import progress
    progress(root)
    return {"workspace": str(root.resolve()), "next": "Populate the source plan, register and reviewed observations; see execution.md."}


def cache(root, doc_id, source, parsed=None):
    root, source = Path(root), Path(source)
    raw = root / "raw"
    plan = read(raw / "document_plan.json")
    docs = [d for d in plan["documents"] if d.get("id") == doc_id]
    require(len(docs) == 1, "Cache requires exactly one preplanned document ID")
    doc = docs[0]
    require(source.is_file(), "Source file is unavailable")
    sha = digest(source)
    require(not doc.get("sha256") or doc["sha256"] == sha,
            "Document ID is immutable: new or amended bytes require a new document ID")
    dest = raw / "cache" / sha / ("source" + source.suffix.lower())
    dest.parent.mkdir(parents=True, exist_ok=True)
    reused = dest.exists()
    if reused:
        require(digest(dest) == sha, "Corrupted source cache")
    else:
        shutil.copyfile(source, dest)
    doc.update({"sha256": sha, "cached_path": str(dest.relative_to(root))})
    if parsed:
        parsed = Path(parsed)
        psha = digest(parsed)
        target = dest.parent / ("parsed-" + psha + parsed.suffix.lower())
        if not target.exists():
            shutil.copyfile(parsed, target)
        doc.update({"parsed_path": str(target.relative_to(root)), "parsed_sha256": psha})
    write(raw / "document_plan.json", plan)
    return {"doc_id": doc_id, "sha256": sha, "reused": reused,
            "status": doc.get("status"), "note": "Caching does not establish source review."}


def registry(raw):
    reg = read(raw / "metric_register.json")
    metrics = reg["metrics"]
    require(isinstance(metrics, list) and metrics, "Accepted metric register is empty")
    by_id = {}
    for m in metrics:
        mid = m.get("metric_id")
        require(isinstance(mid, str) and mid and mid not in by_id, "Missing or duplicate metric_id")
        for field in ("basis_id", "unit", "definition", "scope_basis"):
            require(isinstance(m.get(field), str) and bool(m[field].strip()), f"{mid}: missing {field}")
        require(m.get("scope") in {"statement", "kpi", "note"}, f"{mid}: invalid scope")
        require(m.get("kind") in {"actual", "guidance", "target", "illustrative"}, f"{mid}: invalid kind")
        require(m.get("measurement_type") in {"stock", "flow", "rate"}, f"{mid}: missing measurement_type")
        periods = m.get("applicable_periods")
        require(isinstance(periods, list) and periods and len(periods) == len(set(periods))
                and all(isinstance(p, str) and p for p in periods), f"{mid}: invalid applicable_periods")
        require(not m.get("candidate"), f"{mid}: candidate is not an accepted metric; retain it in candidate research output")
        by_id[mid] = m
    return reg, by_id


def normalize(record, metric, docs):
    r = copy.deepcopy(record)
    mid = metric["metric_id"]
    require(r.get("observation_id"), f"{mid}: observation_id required")
    require(r.get("status") in STATUSES, f"{mid}: invalid status")
    require(r.get("period") in metric["applicable_periods"], f"{mid}: observation outside accepted applicable periods")
    for field in IDENTITY:
        require(r.get(field) == metric[field], f"{mid}: incompatible {field}; reviewed identity mapping required")
    unit = r.get("unit")
    target = metric["unit"]
    factor = 1.0
    if unit != target:
        conversion = metric.get("unit_conversions", {}).get(unit)
        require(isinstance(conversion, dict) and number(conversion.get("factor"))
                and conversion["factor"] > 0 and conversion.get("reason"),
                f"{mid}: no reviewed conversion from {unit!r} to {target!r}")
        factor = conversion["factor"]
    r["source_unit"] = unit
    r["unit"] = target
    if r["status"] != "sourced":
        require(all(r.get(k) is None for k in ("value", "range", "bound")),
                f"{mid}: unresolved/non-disclosed record cannot carry a numeric value")
    if r["status"] == "sourced":
        src = r.get("source", {})
        require(src.get("doc_id") in docs and src.get("locator"), f"{mid}: source/locator missing")
        require(docs[src["doc_id"]].get("status") == "reviewed", f"{mid}: source not reviewed")
        vk = r.setdefault("value_kind", "exact")
        require(vk in {"exact", "approx", "range", "bound"}, f"{mid}: invalid value_kind")
        if vk in {"exact", "approx"}:
            require(r.get("range") is None and r.get("bound") is None, f"{mid}: point observation also carries range/bound")
            require(number(r.get("value")), f"{mid}: numeric value required")
            if vk == "approx":
                require(r.get("reported_text"), f"{mid}: approximate figure requires reported_text")
            r["source_value"] = r["value"]
            r["value"] *= factor
        else:
            require(r.get("value") is None and r.get("reported_text"), f"{mid}: range/bound cannot invent a scalar")
            if vk == "range":
                require(r.get("bound") is None, f"{mid}: range also carries bound")
                v = r.get("range", {})
                require(number(v.get("lower")) and number(v.get("upper")) and v["lower"] <= v["upper"], f"{mid}: malformed range")
                r["range"] = {k: v[k] * factor for k in ("lower", "upper")}
            else:
                require(r.get("range") is None, f"{mid}: bound also carries range")
                v = r.get("bound", {})
                require(v.get("operator") in {">", ">=", "<", "<="} and number(v.get("value")), f"{mid}: malformed bound")
                r["bound"] = {"operator": v["operator"], "value": v["value"] * factor}
            # Text is displayed verbatim. A differing display unit needs an
            # explicit reviewed display label, not an automatic string rewrite.
            if factor != 1:
                require(r.get("display_text"), f"{mid}: range/bound conversion needs reviewed display_text in target units")
                r["source_reported_text"] = r["reported_text"]
                r["reported_text"] = r["display_text"]
    elif r["status"] == "ndisclosed":
        checks = r.get("checks", [])
        require(isinstance(checks, list) and len({c.get("by") for c in checks if isinstance(c, dict) and c.get("by")}) >= 2,
                f"{mid}: non-disclosure requires two distinct reviewers/check methods")
        require(all(c.get("doc_id") in docs and docs[c["doc_id"]].get("status") == "reviewed" for c in checks), f"{mid}: invalid non-disclosure evidence")
    elif r["status"] == "inaccessible":
        did = r.get("doc_id") or r.get("source", {}).get("doc_id")
        require(did in docs and docs[did].get("status") == "inaccessible", f"{mid}: unresolved access requires inaccessible plan document")
        r["doc_id"] = did
    return r


def research_fingerprint(root):
    root = Path(root)
    raw = root / "raw"
    files = [raw / "metric_register.json"]
    if (raw / "selections.json").exists():
        files.append(raw / "selections.json")
    files.extend(sorted((raw / "observations").glob("*.jsonl")))
    pairs = {path_key(root, p): digest(p) for p in files}
    pairs[path_key(root, raw / "document_plan.json")] = plan_fingerprint(root)
    return hashlib.sha256(json.dumps(pairs, sort_keys=True).encode()).hexdigest()


def require_current_merge(root):
    root = Path(root)
    manifest = read(root / "raw" / "merge_manifest.json")
    require(manifest["research_fingerprint"] == research_fingerprint(root),
            "Research/register/source decisions changed; rerun merge")
    require(manifest["selected_sha256"] == digest(root / "raw" / "selected_observations.json"),
            "Accepted observations changed outside merge")


def off_grid_series(raw):
    """Series the research captured for periods that are not workbook columns (trailing twelve months,
    year to date): a ratio printed for those periods cannot be derived, so it needs its own row. Listed
    on the result page; the inventory blocks the ones no row holds."""
    series = {}
    for path in sorted((raw / "candidates").glob("*.jsonl")) if (raw / "candidates").is_dir() else ():
        for line in path.read_text(encoding="utf-8").splitlines():
            try:
                r = json.loads(line)
            except ValueError:
                continue
            period = str(r.get("period") or "").upper() if isinstance(r, dict) else ""
            kind = "trailing twelve months" if period.startswith(("TTM", "LTM")) else None
            if kind and number(r.get("value")):
                s = series.setdefault((r.get("candidate_key") or r.get("caption"), kind),
                                      {"key": r.get("candidate_key"), "caption": r.get("caption"), "period_kind": kind,
                                       "periods": set(), "unit": r.get("unit"), "doc_id": r.get("doc_id")})
                s["periods"].add(period)
    return [{**s, "periods": sorted(s["periods"])} for s in series.values() if len(s["periods"]) >= 3]


def merge(root):
    root, started = Path(root), time.monotonic()
    raw = root / "raw"
    reg, metrics = registry(raw)
    plan = read(raw / "document_plan.json")["documents"]
    docs = {d["id"]: d for d in plan}
    require(len(docs) == len(plan) and docs, "Document plan empty or duplicate IDs")
    for d in plan:
        if d.get("cached_path"):
            require((root / d["cached_path"]).is_file(), f"Cached document missing: {d['id']} ({d['cached_path']}). "
                    "A checkpoint packed without --include-docs leaves the source documents out: unpack one packed "
                    "with them, or cache the documents again (model_pipeline.py cache)")
            require(d.get("sha256") and digest(root / d["cached_path"]) == d["sha256"], f"Source cache changed: {d['id']}")
    selections_path = raw / "selections.json"
    choices = read(selections_path).get("selections", []) if selections_path.exists() else []
    selected = {}
    for c in choices:
        key = (c.get("metric_id"), c.get("period"))
        require(key not in selected and c.get("observation_id") and c.get("evidence_reason"), "Malformed/duplicate reviewed source selection")
        selected[key] = c
    grouped, ids = {}, {}
    for path in sorted((raw / "observations").glob("*.jsonl")):
        for line_no, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if not line.strip():
                continue
            record = json.loads(line)
            mid = record.get("metric_id")
            require(mid in metrics, f"{path.name}:{line_no}: unknown metric_id {mid}")
            obs_id = record.get("observation_id")
            require(obs_id and (obs_id not in ids or ids[obs_id] == record), f"Conflicting observation ID {obs_id}")
            if obs_id in ids:
                continue
            ids[obs_id] = record
            norm = normalize(record, metrics[mid], docs)
            norm["record_file"] = str(path.relative_to(root))
            grouped.setdefault((mid, norm["period"]), []).append(norm)
    off_grid = off_grid_series(raw)
    write(raw / "off_grid_series.json", {"series": off_grid})
    cells, conflicts = [], []
    for mid, metric in metrics.items():
        for period in metric["applicable_periods"]:
            key = mid, period
            options = grouped.get(key, [])
            if key in selected:
                choice = selected[key]
                options = [v for v in options if v["observation_id"] == choice["observation_id"]]
                require(len(options) == 1, f"Selection names an absent/incompatible observation: {key}")
                options[0]["selection_reason"] = choice["evidence_reason"]
            if not options:
                cells.append({"metric_id": mid, "period": period, "status": "pending", "reason": "No accepted observation"})
                continue
            # Unambiguous sourced evidence supersedes a prior unresolved record;
            # opposing sourced/non-disclosure findings require adjudication.
            resolved = [v for v in options if v["status"] in {"sourced", "ndisclosed"}]
            options = resolved or options
            signatures = {json.dumps({k: v.get(k) for k in ("status", "value_kind", "value", "range", "bound", "reported_text")}, sort_keys=True) for v in options}
            if len(signatures) > 1:
                conflicts.append({"metric_id": mid, "period": period,
                                  "observation_ids": [v["observation_id"] for v in options]})
                continue
            # Equivalent records only: deterministic source choice. Recency never
            # decides a conflict or substitutes incompatible reporting bases.
            chosen = sorted(options, key=lambda v: v["observation_id"])[0]
            chosen["equivalent_observation_ids"] = [v["observation_id"] for v in options]
            cells.append(chosen)
    write(raw / "merge_conflicts.json", {"conflicts": conflicts})
    require(not conflicts, f"{len(conflicts)} source conflicts require raw/selections.json with evidence_reason; prior accepted files retained")
    out = {"cells": cells}
    write(raw / "selected_observations.json", out)
    for scope, prefix in (("kpi", "kpi"), ("note", "note_detail")):
        subset = [m for m in metrics.values() if m["scope"] == scope]
        mids = {m["metric_id"] for m in subset}
        subreg = {"metrics": subset}
        if not subset and reg.get(prefix + "_na"):
            subreg["register_na"] = reg[prefix + "_na"]
        write(raw / (prefix + "_register.json"), subreg)
        write(raw / (prefix + "_coverage.json"), {"cells": [c for c in cells if c["metric_id"] in mids]})
    write(raw / "merge_manifest.json", {"research_fingerprint": research_fingerprint(root),
                                       "selected_sha256": digest(raw / "selected_observations.json")})
    return {"metrics": len(metrics), "expected_cells": len(cells),
            "captured_series_the_grid_does_not_show": len(off_grid), "states": {s: sum(c["status"] == s for c in cells) for s in STATUSES},
            "seconds": round(time.monotonic() - started, 3)}


def assemble(root, layout_path, analysis_skip_missing=False):
    sys.path.insert(0, str(SCRIPTS))
    root, layout_path = Path(root), Path(layout_path)
    raw = root / "raw"
    require_current_merge(root)
    _, metrics = registry(raw)
    model = read(layout_path)
    cells = read(raw / "selected_observations.json")["cells"]
    import doc_names
    known = doc_names.names(read(raw / "document_plan.json"))      # documents in the reader's words
    by_key = {(c["metric_id"], c["period"]): c for c in cells}
    require(len(by_key) == len(cells), "Duplicate selected observations")
    homes, mapping = {}, []
    for sheet in model["sheets"]:
        if sheet.get("kind") != "statement":
            continue
        for block in sheet.get("blocks", []):
            for row in block.get("rows", []):
                if row.get("type") in {"calc", "check"}:
                    row.setdefault("missing_policy", "strict")
                mids = row.get("metric_ids")
                if mids is not None:
                    require(isinstance(mids, list) and len(mids) >= 2 and len(set(mids)) == len(mids)
                            and not row.get("metric_id"),
                            f"{sheet['name']}:{row.get('id')}: metric_ids lists two or more distinct "
                            "identities (one per definition) and replaces metric_id")
                else:
                    mids = [row["metric_id"]] if row.get("metric_id") else []
                if not mids:
                    require(not row.get("values"), f"{sheet['name']}:{row.get('id')}: numeric/source inputs need metric_id, not retyped values")
                    continue
                row_periods, notes = [], [row.get("note", "")]
                row["values"] = {}
                for mid in mids:
                    require(mid in metrics, f"Unknown row metric_id {mid}")
                    require(row.get("type", "input") == "input", f"{mid}: source home must be input; duplicate appearances use link")
                    require(row.get("id") and mid not in homes, f"{mid}: missing row ID or duplicate source home")
                    homes[mid] = (sheet["name"], row["id"])
                    metric = metrics[mid]
                    clash = set(row_periods) & set(metric["applicable_periods"])
                    require(not clash, f"{sheet['name']}:{row['id']}: identities on one row must cover "
                            f"different periods (one definition per period); overlap {sorted(clash)}")
                    row_periods += metric["applicable_periods"]
                    notes.append(doc_names.basis_words(metric["basis_id"], metric["unit"])
                                 + (f" ({', '.join(metric['applicable_periods'])})" if len(mids) > 1 else ""))
                    sources = []
                    for period in metric["applicable_periods"]:
                        c = by_key.get((mid, period))
                        require(c is not None, f"Selected observations missing {mid}/{period}; rerun merge")
                        entry = {"metric_id": mid, "period": period, "sheet": sheet["name"], "row_id": row["id"], "status": c["status"], "scope": metric["scope"]}
                        if c["status"] == "sourced":
                            vk = c.get("value_kind", "exact")
                            value = c.get("value") if vk in {"exact", "approx"} else c["reported_text"]
                            row["values"][period] = value
                            entry.update({"expected_value": value, "value_kind": vk, "source": c["source"]})
                            if c.get("reported_text"):
                                entry["reported_text"] = c["reported_text"]
                                notes.append(f"{period}: {c['reported_text']}")
                            sources.append((period, c["source"]["doc_id"], c["source"]["locator"]))
                        else:
                            entry["expected_value"] = None
                            notes.append(f"{period}: {c['status']} — {c.get('reason', c.get('limitations', 'see source coverage'))}")
                        mapping.append(entry)
                    if sources:                # document, table and page; the text line stays in workbook_cell_map.json
                        notes.append(doc_names.note_line(sources, known, row.get("label", "")))
                    for field in ("comparable_prev", "comparability_reasons"):
                        if field in metric:
                            row.setdefault(field, {}).update(copy.deepcopy(metric[field]))
                types = {metrics[m]["measurement_type"] for m in mids}
                require(len(types) == 1, f"{sheet['name']}:{row['id']}: identities on one row share a measurement_type")
                row["measurement_type"] = types.pop()
                bases = {metrics[m].get("period_basis") for m in mids}
                require(len(bases) == 1, f"{sheet['name']}:{row['id']}: identities on one row share a period_basis")
                if bases != {None}:
                    row["period_basis"] = bases.pop()
                derived = list((row.get("period_expr") or {}).keys())
                if derived:
                    # a derived cell (e.g. Q4 = FY - 9M) only for additive flows
                    require(row["measurement_type"] == "flow",
                            f"{sheet['name']}:{row['id']}: derived period_expr cells are allowed only "
                            "on additive flows — never balances, per-share, share counts or rates")
                    require(not set(derived) & set(row_periods),
                            f"{sheet['name']}:{row['id']}: a period is both sourced and derived")
                row["applicable_periods"] = row_periods + derived
                row["note"] = "\n".join(n for n in notes if n)
    missing = set(metrics) - set(homes)
    require(not missing, "Accepted metrics have no worksheet home: " + ", ".join(sorted(missing)))
    # formula-only analysis sheets (Revenue Model, Cost Structure, Unit Economics, Algorithm) from
    # raw/analysis_spec.json, on the model's own period grid; checkpoints defer them when their
    # rows are outside the checkpoint scope
    analysis = {"added": [], "notes": ["no raw/analysis_spec.json"]}
    spec_path = raw / "analysis_spec.json"
    if spec_path.exists():
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import analysis_sheets
        try:
            model, analysis = analysis_sheets.apply(model, read(spec_path), skip_missing=analysis_skip_missing)
        except analysis_sheets.SpecError as exc:
            raise ValueError(str(exc)) from exc
        analysis["spec_sha256"] = digest(spec_path)
    analysis_spec = read(spec_path) if spec_path.exists() else {}
    guide = add_guide_history(raw, model, analysis_spec)
    # what the Cover and the Charts sheet show, and which rows are key totals (scripts/front_page.py)
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import front_page
    cover_path = raw / "cover_spec.json"
    front_page.resolve(model, analysis_spec, read(cover_path) if cover_path.exists() else {}, skip_missing=analysis_skip_missing)
    write(root / "model.json", model)
    write(raw / "workbook_cell_map.json", {"cells": mapping})
    write(raw / "assembly_manifest.json", {"cover_spec_sha256": digest(cover_path) if cover_path.exists() else None, "layout_path": stored_path(root, layout_path), "layout_sha256": digest(layout_path),
          "model_sha256": digest(root / "model.json"), "selected_sha256": digest(raw / "selected_observations.json"),
          "cell_map_sha256": digest(raw / "workbook_cell_map.json"), "analysis_sheets": analysis,
          "guide_history": guide})
    return {"model": str(root / "model.json"), "mapped_cells": len(mapping), "analysis_sheets": analysis["added"],
            "guide_history": guide}


def guidance_digest(raw):
    """One hash over raw/guidance/*.jsonl (names and bytes), or None when there are none."""
    files = sorted((Path(raw) / "guidance").glob("*.jsonl"))
    if not files:
        return None
    h = hashlib.sha256()
    for f in files:
        h.update(f.name.encode() + b"\0" + f.read_bytes() + b"\0")
    return h.hexdigest()


def add_guide_history(raw, model, spec):
    """Insert the Guide Scorecard and the Guide History (scripts/guide_history.py) from raw/guidance/*.jsonl,
    after the analysis sheets and before Blank Cell Audit / Sources. Invalid records stop assembly."""
    gd = guidance_digest(raw)
    if gd is None:
        return {"added": False, "note": "no raw/guidance/*.jsonl"}
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import doc_names
    import guide_history as gh
    records, errors = gh.load_records(str(raw))
    if not errors:
        more, _warnings = gh.validate(records)
        errors += more
    require(not errors, "Guidance records are invalid (fix raw/guidance/*.jsonl; run guide_history.py validate "
            "WORKSPACE/raw): " + "; ".join(errors[:5]) + (" ..." if len(errors) > 5 else ""))
    actuals = gh.resolve_model_actuals(model, spec, records)
    annual = [p["label"] for p in model.get("periods", {}).get("annual", [])]
    sheet_list = gh.guide_sheets(records, actuals, (model.get("company") or {}).get("name")
                                 or spec.get("company_name", ""), coverage=spec.get("guide_coverage"),
                                 latest_fy=annual[-1] if annual else None,
                                 metric_order=spec.get("guide_metric_order"),
                                 doc_words_of=doc_names.names(read(raw / "document_plan.json")))
    sheets = [x for x in model["sheets"] if x.get("name") not in {s["name"] for s in sheet_list}]
    at = next((i for i, x in enumerate(sheets) if x.get("name") in ("Blank Cell Audit", "Sources")), len(sheets))
    sheets[at:at] = sheet_list
    model["sheets"] = sheets
    return {"added": True, "guidance_sha256": gd, "table_rows": len(sheet_list[1].get("table", [])),
            "flags": gh.all_flags(records), "segment_guides_without_actual": gh.segments_without_mapping(records, spec),
            "coverage_recorded": bool(spec.get("guide_coverage"))}


def input_fingerprint(root):
    # Explicit dependency list: adding an audit receipt must not invalidate
    # numerical work or cause a cycle when final reviews are attached.
    root = Path(root)
    inputs = ("metric_register.json", "selections.json", "blank_cells.json",
              "selected_observations.json", "kpi_register.json", "kpi_coverage.json",
              "note_detail_register.json", "note_detail_coverage.json",
              "workbook_cell_map.json", "assembly_manifest.json", "merge_manifest.json")
    files = [root / "model.json"] + [root / "raw" / name for name in inputs]
    files += list((root / "raw" / "observations").glob("*.jsonl"))
    files += list((root / "raw" / "blank_cells").glob("*.json"))
    # the analysis spec and the guide records shape the workbook too
    files += [root / "raw" / "analysis_spec.json", root / "raw" / "cover_spec.json"] + list((root / "raw" / "guidance").glob("*.jsonl"))
    files += list(SCRIPTS.glob("*.py"))
    pairs = {path_key(root, p): digest(p) for p in sorted(files) if p.is_file()}
    pairs[path_key(root, root / "raw" / "document_plan.json")] = plan_fingerprint(root)
    assembly = root / "raw" / "assembly_manifest.json"
    if assembly.exists():
        layout = workspace_path(root, read(assembly)["layout_path"])
        require(layout.is_file(), f"Layout file missing: {layout} (rerun assemble with the layout)")
        pairs[path_key(root, layout)] = digest(layout)
    plan = read(root / "raw" / "document_plan.json")
    for doc in plan["documents"]:
        for field, sha in (("cached_path", "sha256"), ("parsed_path", "parsed_sha256")):
            if doc.get(field):
                path = root / doc[field]
                require(path.is_file(), f"Cached document missing: {doc['id']} ({doc[field]}). A checkpoint "
                        "packed without --include-docs leaves the source documents out: unpack one packed "
                        "with them, or cache the documents again (model_pipeline.py cache)")
                require(digest(path) == doc.get(sha), f"Cached document modified: {doc['id']}")
                pairs[path_key(root, path)] = doc[sha]
    return hashlib.sha256(json.dumps(pairs, sort_keys=True).encode()).hexdigest()


def call(script, arguments, log, env, timeout=60):
    start = time.monotonic()
    try:
        result = subprocess.run([sys.executable, "-B", str(SCRIPTS / script), *map(str, arguments)],
                                capture_output=True, text=True, env=env, timeout=timeout)
        code, output = result.returncode, result.stdout + result.stderr
    except subprocess.TimeoutExpired:
        # a check that never finished is a FAILURE, never a limitation
        code, output = 1, f"TIMEOUT: {script} after {timeout}s; result unavailable — treated as a failure.\n"
    Path(log).write_text(output, encoding="utf-8")
    return {"script": script, "exit_code": code, "state": result_state(code, output),
            "seconds": round(time.monotonic() - start, 3), "log": Path(log).name}


def result_state(code, output):
    """pass / fail / limited / blocked. Exit 3 means different things per
    script: coverage_check prints GATES overall (blocked = unfinished
    work, limited = inaccessible evidence); grid_audit and
    disclosure_inventory print a JSON status; workbook_check prints
    RECALC LIMITATION when no engine is available. An exit 3 whose
    meaning cannot be read is BLOCKED, never limited."""
    if code == 0:
        return "pass"
    if code != 3:
        return "fail"
    if "RECALC LIMITATION" in output:
        return "limited"
    for line in reversed(output.strip().splitlines()):
        line = line.strip()
        if line.startswith("GATES:"):
            line = line[len("GATES:"):].strip()
        if not line.startswith("{"):
            continue
        try:
            obj = json.loads(line)
        except ValueError:
            continue
        state = obj.get("overall") or obj.get("status")
        if state in ("blocked", "limited"):
            return state
    return "blocked"


def classify(checks):
    states = [c.get("state") or result_state(c["exit_code"], "") for c in checks]
    if "fail" in states:
        return "draft_issues"
    if "blocked" in states:
        return "draft_blocked"
    if "limited" in states:
        return "draft_limited"
    return "verified_draft"


def effective_manifest(run):
    run = Path(run).resolve()
    original = read(run / "build_manifest.json")
    pointer = run / "evidence_state.json"
    if not pointer.exists():
        return original
    state = read(pointer)
    path = (run / state["manifest"]).resolve()
    require(path.is_relative_to(run / "evidence") and digest(path) == state["sha256"],
            "Evidence refresh identity is invalid")
    current = read(path)
    for key in ("input_fingerprint", "workbook_sha256", "model_sha256"):
        require(current[key] == original[key], "Evidence refresh cannot replace numerical artifacts")
    return current


AUDIT_SHEET = "Blank Cell Audit"


def grid_audit_args(root, run, *extra):
    args = [run / "model.xlsx", "--model", run / "model.json"]
    for flag, name in (("--reasons", "blank_cells.json"), ("--plan", "document_plan.json"),
                       ("--register", "metric_register.json"), ("--cell-map", "workbook_cell_map.json"),
                       ("--selected", "selected_observations.json")):
        if (root / "raw" / name).is_file():
            args += [flag, root / "raw" / name]
    if (root / "raw" / "blank_cells").is_dir():
        args += ["--reasons-dir", root / "raw" / "blank_cells"]
    return args + list(extra)


def inject_audit_sheet(run, sheet_path):
    """Put the generated Blank Cell Audit table sheet into the run's model.json
    (before Sources when present). It is a table sheet, so the period grid the
    audit tests is unchanged by the insertion."""
    model, sheet = read(run / "model.json"), read(sheet_path)
    names = [s.get("name") for s in model["sheets"]]
    if AUDIT_SHEET in names:
        model["sheets"][names.index(AUDIT_SHEET)] = sheet
    elif "Sources" in names:
        model["sheets"].insert(names.index("Sources"), sheet)
    else:
        model["sheets"].append(sheet)
    write(run / "model.json", model)


def inventory_args(root, run, out):
    """Disclosure inventory of the run: every recurring quantity in the planned documents must be in the
    workbook, admitted, or excluded with a reason in raw/candidate_decisions.json."""
    args = [root, "--workbook", run / "model.xlsx", "--out", out,
            "--worklist", root / "raw" / "candidate_worklist.md"]
    if (run / "model_values.json").is_file():      # compare what the documents print with the model by value
        args += ["--values", run / "model_values.json"]
    return args


def required_check(root, run, folder, env):
    """Standard items (dividends, share counts, debt, leases ...) the documents print and no row holds."""
    check = call("required_items.py", [root, "--values", run / "model_values.json", "--out", folder / "required_items.json"],
                 folder / "required_items.log", env, timeout=300)
    if (folder / "required_items.json").is_file():
        check["output_sha256"] = digest(folder / "required_items.json")
    return check


def recheck(root, run, folder, env):
    """Search the documents again for the blanks one reader explained as before the first or after the last disclosure."""
    out = folder / "blank_recheck.json"
    check = call("blank_recheck.py", [root, run, "--out", out], folder / "blank_recheck.log", env, timeout=300)
    check["log"] = str((folder / "blank_recheck.log").relative_to(run))
    if out.is_file():
        check["output_sha256"] = digest(out)
    return check


SOURCE_CHECKS = (("pictures.py", "pictures"), ("document_types.py", "document_types"), ("schedules.py", "schedules"))


def source_checks(root, run, folder, env):
    """What the documents hold against what the model holds: pictures read, kinds of documents, whole schedules.
    Pictures come first: a chart that was read is a schedule."""
    out = []
    for script, name in SOURCE_CHECKS:
        result = folder / (name + ".json")
        args = {"pictures.py": ["check", root], "document_types.py": [root],
                "schedules.py": ["check", root, "--values", run / "model_values.json"]}[script]
        check = call(script, [*args, "--out", result], folder / (name + ".log"), env, timeout=600)
        check["log"] = str((folder / (name + ".log")).relative_to(run))
        if result.is_file():
            check["output_sha256"] = digest(result)
        out.append(check)
    return out


def refresh_evidence(root, run, manifest, env):
    folder = run / "evidence" / stamp()
    folder.mkdir(parents=True)
    checks = [c for c in manifest["checks"]
              if c["script"] not in ("coverage_check.py", "grid_audit.py", "disclosure_inventory.py", "required_items.py",
                                       "blank_recheck.py", *(s for s, _ in SOURCE_CHECKS))]
    checks += source_checks(root, run, folder, env)
    check = call("grid_audit.py", grid_audit_args(root, run, "--out", folder / "grid_audit.json"),
                 folder / "grid_audit.log", env)
    check["log"] = str((folder / "grid_audit.log").relative_to(run))
    if (folder / "grid_audit.json").is_file():
        check["output_sha256"] = digest(folder / "grid_audit.json")
    checks.append(check)
    checks.append(recheck(root, run, folder, env))
    check = call("disclosure_inventory.py", inventory_args(root, run, folder / "disclosure_inventory.json"),
                 folder / "disclosure_inventory.log", env, timeout=600)
    check["log"] = str((folder / "disclosure_inventory.log").relative_to(run))
    if (folder / "disclosure_inventory.json").is_file():
        check["output_sha256"] = digest(folder / "disclosure_inventory.json")
    checks.append(check)
    check = required_check(root, run, folder, env)
    check["log"] = str((folder / "required_items.log").relative_to(run))
    checks.append(check)
    for args, name in (([], "kpi_coverage.log"),
                       (["--register", "note_detail_register.json", "--coverage",
                         "note_detail_coverage.json", "--scope", "notes"], "note_coverage.log")):
        check = call("coverage_check.py", [root / "raw", "--policy", "evidence_complete", *args],
                     folder / name, env)
        check["log"] = str((folder / name).relative_to(run))
        checks.append(check)
    updated = {**manifest, "checks": checks, "evidence_fingerprint": evidence_fingerprint(root),
               "status": classify(checks)}
    path = folder / "manifest.json"
    write(path, updated)
    write(run / "evidence_state.json", {"manifest": str(path.relative_to(run)), "sha256": digest(path)})
    from result_page import write_result
    return {**updated, **write_result(root, run, updated)}


def build(root, soffice=None):
    root = Path(root).resolve()
    pf = preflight(soffice)
    require(pf["openpyxl"], "This Python lacks openpyxl; use the host's bundled runtime shown by load_workspace_dependencies")
    require_current_merge(root)
    a = read(root / "raw" / "assembly_manifest.json")
    require(digest(workspace_path(root, a["layout_path"])) == a["layout_sha256"], "Layout changed; rerun assemble")
    spec_now = root / "raw" / "analysis_spec.json"
    require((digest(spec_now) if spec_now.is_file() else None) == (a.get("analysis_sheets") or {}).get("spec_sha256"),
            "raw/analysis_spec.json changed since assemble; rerun assemble")
    cover_now = root / "raw" / "cover_spec.json"
    require("cover_spec_sha256" not in a or a["cover_spec_sha256"] == (digest(cover_now) if cover_now.exists() else None),
            "raw/cover_spec.json changed since assemble; rerun assemble")
    require(guidance_digest(root / "raw") == (a.get("guide_history") or {}).get("guidance_sha256"),
            "raw/guidance/*.jsonl changed since assemble; rerun assemble")
    for path, key in ((root / "model.json", "model_sha256"),
                      (root / "raw" / "selected_observations.json", "selected_sha256"),
                      (root / "raw" / "workbook_cell_map.json", "cell_map_sha256")):
        require(digest(path) == a[key], "Assembly inputs changed; rerun assemble before build")
    fingerprint = input_fingerprint(root)
    state_path = root / "raw" / "pipeline_state.json"
    state = read(state_path) if state_path.exists() else {}
    previous = workspace_path(root, state["run"]) if state.get("run") else Path("/nonexistent")
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
    if pf["soffice"]:
        env["WORKBOOK_CHECK_SOFFICE"] = pf["soffice"]
    if state.get("input_fingerprint") == fingerprint and state.get("soffice") == pf["soffice"] and (previous / "build_manifest.json").is_file():
        m = effective_manifest(previous)
        if ((previous / "model.xlsx").is_file() and digest(previous / "model.xlsx") == m.get("workbook_sha256")
                and (previous / "model.json").is_file() and digest(previous / "model.json") == m.get("model_sha256")):
            refreshed = m.get("evidence_fingerprint") != evidence_fingerprint(root)
            if refreshed:
                m = refresh_evidence(root, previous, m, env)
            return {"reused": True, "evidence_refreshed": refreshed, **m}
    run = root / "outputs" / stamp()
    run.mkdir(parents=True)
    shutil.copyfile(root / "model.json", run / "model.json")
    checks = []
    checks.append(call("build_workbook.py", [run / "model.json", run / "model.xlsx"], run / "build.log", env))
    require(checks[-1]["exit_code"] == 0, f"Build failed; see {run / 'build.log'}")
    # Every blank grid cell needs a reason; the reasons are shown in the
    # workbook on the Blank Cell Audit sheet, then the audit runs on the final file.
    pre = call("grid_audit.py", grid_audit_args(root, run, "--emit-sheet", run / "blank_audit_sheet.json"),
               run / "grid_audit_pre.log", env)
    if pre["exit_code"] in (0, 1, 3) and (run / "blank_audit_sheet.json").is_file():
        inject_audit_sheet(run, run / "blank_audit_sheet.json")
        checks[-1] = call("build_workbook.py", [run / "model.json", run / "model.xlsx"], run / "build.log", env)
        require(checks[-1]["exit_code"] == 0, f"Build failed; see {run / 'build.log'}")
    else:  # the delivered workbook must show its blank-cell reasons; a missing sheet is a defect
        checks.append({**pre, "exit_code": 1, "state": "fail", "script": "grid_audit_sheet"})
    if pf["soffice"]:         # results beside the formulas, so previews and data readers show figures
        stored = call("store_results.py", [run / "model.xlsx"], run / "stored_results.log", env, timeout=300)
        if stored["exit_code"] != 0:
            checks.append(stored)
    checks.append(call("verify_model.py", [run / "model.json", run / "model.xlsx"], run / "formulas.log", env))
    # Evaluated values for other skills (market data, deep dive): plain numbers, no engine needed.
    values_args = [run / "model.json", run / "model_values.json", "--workbook", run / "model.xlsx",
                   "--cell-map", root / "raw" / "workbook_cell_map.json"]
    if (root / "raw" / "analysis_spec.json").is_file():
        values_args += ["--spec", root / "raw" / "analysis_spec.json"]
    checks.append(call("model_values.py", values_args, run / "model_values.log", env))
    if (run / "model_values.json").is_file():
        checks[-1]["output_sha256"] = digest(run / "model_values.json")
    checks.append(call("workbook_check.py", [run / "model.json", run / "model.xlsx", "--record", run / "verification.json", "--recalc-scan"], run / "workbook.log", env, timeout=65))
    checks.append(call("coverage_check.py", [root / "raw", "--policy", "evidence_complete"], run / "kpi_coverage.log", env))
    checks.append(call("coverage_check.py", [root / "raw", "--policy", "evidence_complete", "--register", "note_detail_register.json", "--coverage", "note_detail_coverage.json", "--scope", "notes"], run / "note_coverage.log", env))
    checks.append(call("cell_mapping_check.py", [root / "raw", run / "model.xlsx", "--model", run / "model.json"], run / "cell_mapping.log", env))
    checks.append(call("grid_audit.py", grid_audit_args(root, run, "--out", run / "grid_audit.json",
                                                        "--worklist", root / "raw" / "blank_worklist.json"),
                       run / "grid_audit.log", env))
    if (run / "grid_audit.json").is_file():
        checks[-1]["output_sha256"] = digest(run / "grid_audit.json")
    checks.append(recheck(root, run, run, env))
    checks += source_checks(root, run, run, env)
    # Rows that were never created: every recurring quantity in the documents needs a row or a reason.
    checks.append(call("disclosure_inventory.py", inventory_args(root, run, run / "disclosure_inventory.json"),
                       run / "disclosure_inventory.log", env, timeout=600))
    if (run / "disclosure_inventory.json").is_file():
        checks[-1]["output_sha256"] = digest(run / "disclosure_inventory.json")
    checks.append(required_check(root, run, run, env))
    manifest = {"run": str(run), "input_fingerprint": fingerprint,
                "evidence_fingerprint": evidence_fingerprint(root),
                "model_sha256": digest(run / "model.json"), "workbook_sha256": digest(run / "model.xlsx"),
                "status": classify(checks),
                "checks": checks, "note": "Mechanical results only; source, presentation and visual reviews remain required for finalization."}
    write(run / "build_manifest.json", manifest)
    write(state_path, {"run": stored_path(root, run), "input_fingerprint": fingerprint, "soffice": pf["soffice"]})
    from execution_progress import record_artifact
    record_artifact(root, {**manifest, "workbook": str(run / "model.xlsx"), "phase": "final"})
    from result_page import write_result
    return {"reused": False, **manifest, **write_result(root, run, manifest)}


def decide(root, question, answer):
    """Append the analyst's answer VERBATIM to raw/decisions.md with a UTC timestamp. Compaction
    summaries lose nuance; this file does not. Never re-ask a question already logged here."""
    root = Path(root)
    require(question.strip() and answer.strip(), "decide needs the question and the analyst's answer")
    path = root / "raw" / "decisions.md"
    if not path.exists():
        path.write_text("# Analyst decisions (verbatim, newest last)\n\nRead this before asking the analyst "
                        "anything. Never re-ask a logged question.\n", encoding="utf-8")
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    with open(path, "a", encoding="utf-8") as f:
        f.write(f"\n## {stamp}\n- Question: {question.strip()}\n- Answer (verbatim): {answer.strip()}\n")
    return {"logged": str(path), "at": stamp}


def resume(root):
    """FIRST command after a compaction or in a new session: what is done, what was decided, what is
    next — all from disk, nothing from memory. Prints raw/STATE.md and raw/decisions.md in full, the
    document-plan status counts, the pipeline/checkpoint status and the next command."""
    root = Path(root)
    raw = root / "raw"
    require(raw.is_dir(), f"{root} is not a workspace (no raw/); restore a checkpoint zip with "
            "session_pack.py unpack, or run init")
    out = {"workspace": str(root.resolve())}
    for name in ("STATE.md", "decisions.md"):
        p = raw / name
        out[name] = p.read_text(encoding="utf-8") if p.exists() else f"(missing: write raw/{name})"
    plan = read(raw / "document_plan.json") if (raw / "document_plan.json").exists() else {"documents": []}
    counts = {}
    for d in plan.get("documents", []):
        counts[d.get("status", "planned")] = counts.get(d.get("status", "planned"), 0) + 1
    out["document_plan"] = counts
    out["analysis_spec"] = (raw / "analysis_spec.json").exists()
    for name in ("codex_tasks_state.json",):
        if (raw / name).exists():
            out[name] = {k: v.get("status") for k, v in read(raw / name).get("tasks", {}).items()}
    try:
        st = status(root)
        out["status"] = {k: st.get(k) for k in ("status", "full_build_status", "run", "workbook", "next")}
    except (ValueError, KeyError, OSError) as exc:
        out["status"] = {"error": str(exc),
                         "next": ("restore the cached source documents (a checkpoint packed with --include-docs) "
                                  "or cache them again, then resume" if "missing" in str(exc) else
                                  "fix the error above, then resume")}
    out["rule"] = ("Resume the phase STATE.md names. Do not redo finished steps whose outputs exist with "
                   "matching hashes, do not re-dispatch agents whose output files exist, do not re-ask "
                   "questions in decisions.md, never rebuild values from memory.")
    return out


def status(root):
    root = Path(root)
    from execution_progress import progress_status
    execution = progress_status(root)
    state_path = root / "raw" / "pipeline_state.json"
    if not state_path.exists():
        latest = execution.get("latest_artifact")
        checkpoint_status = (latest["status"] if execution["artifact_unchanged"] else "stale_checkpoint") if latest else "not_built"
        return {"status": checkpoint_status, "full_build_status": "not_built",
                "workbook": latest["workbook"] if latest else None,
                "next": "checkpoint for ready scope; merge, assemble, build for full scope", "execution": execution}
    state = read(state_path)
    run = workspace_path(root, state["run"])
    if not run.is_dir():
        return {"status": "missing_run", "full_build_status": "missing_run", "run": str(run), "workbook": None,
                "next": "the last build's folder is not in this workspace: run build", "execution": execution}
    m = effective_manifest(run)
    unchanged = input_fingerprint(root) == state["input_fingerprint"]
    unchanged = unchanged and (run / "model.xlsx").is_file() and digest(run / "model.xlsx") == m["workbook_sha256"]
    unchanged = unchanged and (run / "model.json").is_file() and digest(run / "model.json") == m["model_sha256"]
    evidence_current = m.get("evidence_fingerprint") == evidence_fingerprint(root)
    delivery = read(run / "delivery.json") if (run / "delivery.json").exists() and unchanged else None
    if delivery and delivery.get("evidence_fingerprint") != evidence_fingerprint(root):
        delivery = {"status": "stale_reviews", "reason": "Evidence changed; refresh gates and bind current reviews without rebuilding unchanged numbers"}
    if delivery:
        for evidence in delivery.get("evidence_hashes", {}).values():
            path = Path(evidence["path"])
            if not path.is_file() or digest(path) != evidence["sha256"]:
                delivery = {"status": "stale_reviews", "reason": "Review evidence changed; numerical results do not need an automatic rebuild"}
                break
    st = (m["status"] if evidence_current else "stale_evidence") if unchanged else "stale"
    if delivery and delivery.get("status") in ("complete", "limited"):
        nxt = f"delivered ({delivery['status']}); nothing to do unless the analyst asks for changes"
    else:
        nxt = {"stale": "inputs changed since the last build: merge (if research changed), assemble, build",
               "stale_evidence": "evidence changed: build (it refreshes the evidence gates)",
               "draft_issues": f"fix the failing checks named in {run / 'RESULT.md'}, then build",
               "draft_blocked": f"finish the blocked work named in {run / 'RESULT.md'}, then build",
               "verified_draft": f"run the four reviews, then finalize {run} --mode complete",
               "draft_limited": f"run the four reviews, then finalize {run} --mode limited"}.get(st, "build")
    from result_page import NAMES, open_questions
    failing = [NAMES.get((c["script"], "note" if "note_coverage" in c.get("log", "") else "kpi"
                          if c["script"] == "coverage_check.py" else ""), c["script"])
               for c in m["checks"] if (c.get("state") or ("pass" if c["exit_code"] == 0 else "fail")) != "pass"]
    return {"status": st, "full_build_status": st, "run": str(run), "workbook": str(run / "model.xlsx"),
            "next": nxt, "checks_not_passing": failing, "open_questions": len(open_questions(root)), "inputs_and_workbook_unchanged": unchanged,
            "evidence_unchanged": evidence_current, "finalization": delivery, "execution": execution}


def grid_audit_result(run, manifest, script="grid_audit.py", output="grid_audit.json"):
    """The recorded grid audit (or disclosure inventory) for this run, cross-checked against the
    build's exit code and the saved workbook hash; anything inconsistent is 'missing'."""
    expected = {0: {"pass"}, 3: {"limited", "blocked"}, 1: {"fail"}}
    for check in manifest.get("checks", []):
        if check.get("script") == script:
            out = (Path(run) / check["log"]).parent / output
            if not out.is_file():
                break
            result = read(out)
            if (check.get("output_sha256") != digest(out)
                    or result.get("workbook_sha256") != manifest.get("workbook_sha256")
                    or result.get("status") not in expected.get(check.get("exit_code"), set())):
                return {"status": "missing", "reason": f"{script} record does not match this build"}
            return result
    return {"status": "missing"}


def finalize(root, run, reviews, mode):
    root, run = Path(root).resolve(), Path(run).resolve()
    require(run.is_relative_to(root / "outputs"), "Finalize only this workspace's existing output")
    require(not (run / "phase_manifest.json").exists(), "A checkpoint is not a final delivery; complete the master scope first")
    manifest, review = effective_manifest(run), read(reviews)
    require(manifest.get("status") in {"verified_draft", "draft_limited", "draft_blocked", "draft_issues"}, "Unknown/nonfinal build status")
    current_evidence = evidence_fingerprint(root)
    require(manifest.get("evidence_fingerprint") == current_evidence, "Evidence changed; run build to refresh evidence gates")
    require(review.get("evidence_fingerprint") == current_evidence, "Reviews must bind the current evidence_fingerprint")
    require(input_fingerprint(root) == manifest["input_fingerprint"], "Inputs changed since build")
    require(digest(run / "model.json") == manifest["model_sha256"] and digest(run / "model.xlsx") == manifest["workbook_sha256"], "Saved artifacts changed since checks")
    require(manifest["status"] != "draft_issues", "Known engineering/validation failures prevent finalization")
    require(manifest["status"] != "draft_blocked",
            "A check is blocked (unfinished work such as outstanding required documents or pending "
            "cells), not limited by inaccessible evidence; finish the work or record it as inaccessible")
    if mode == "complete":
        require(manifest["status"] == "verified_draft", "Evidence or engine limitations prevent complete status")
    require(review.get("model_sha256") == manifest["model_sha256"] and review.get("workbook_sha256") == manifest["workbook_sha256"], "Reviews must identify the saved model and workbook")
    grid = grid_audit_result(run, manifest)
    require(grid.get("status") in ({"pass"} if mode == "complete" else {"pass", "limited"}),
            f"Grid audit is {grid.get('status')!r}: {grid.get('unresolved_total', '?')} unresolved blank cells "
            f"(unexplained {grid.get('unexplained', '?')}, pending {grid.get('pending', '?')}, "
            f"likely misses without a cell-level check {grid.get('needs_cell_level_check', '?')}, "
            f"second reader missing {grid.get('needs_second_reader', '?')}, "
            f"conflicting {grid.get('conflicting_reasons', '?')}), "
            f"{len(grid.get('split_rows_unacknowledged', []))} split rows, "
            f"{len(grid.get('invalid_entries', []))} invalid reason entries; see raw/blank_worklist.json. "
            "A blank cell without a recorded reason cannot be delivered as final or limited; "
            "if it cannot be closed, ask the user.")
    inventory = grid_audit_result(run, manifest, "disclosure_inventory.py", "disclosure_inventory.json")
    require(inventory.get("status") == "pass",
            f"Disclosure inventory is {inventory.get('status')!r}: {inventory.get('unresolved', '?')} recurring "
            f"disclosed quantities have no model row and no decision, "
            f"{len(inventory.get('documents_without_text', []))} reviewed documents have no readable text, "
            f"{len(inventory.get('invalid_decisions', []))} invalid decisions; see raw/candidate_worklist.md. "
            "Add each item to the model, map it to the row that holds it, or exclude it with a reason code and "
            "evidence in raw/candidate_decisions.json; if one cannot be settled, ask the user.")
    items = grid_audit_result(run, manifest, "required_items.py", "required_items.json")
    require(items.get("status") == "pass",
            "Standard items the documents print but no row holds: "
            + "; ".join(i["name"] for i in items.get("items", []) if i["state"] == "missing")
            + " (required_items.json). Add the rows, or decide each with key REQ:<id> in raw/candidate_decisions.json.")
    listed = grid_audit_result(run, manifest, "schedules.py", "schedules.json")
    gone = [s["name"][:60] for s in listed.get("schedules", []) if s["state"] in ("missing", "undecided")]
    require(listed.get("status") == "pass",
            f"Schedules the company prints and the model does not hold: {listed.get('missing', '?')} missing, "
            f"{listed.get('undecided', '?')} without a decision, {len(listed.get('not_allowed', []))} decisions not allowed "
            f"({'; '.join((listed.get('not_allowed') or gone)[:6])}). Decide each in raw/schedule_decisions.json and add its rows (schedules.py)")
    seen = next((c for c in manifest["checks"] if c["script"] == "pictures.py"), {})
    require(seen.get("state") in ({"pass"} if mode == "complete" else {"pass", "limited"}),
            "Pictures of the documents are not all read (pictures.json; scripts/pictures.py packets, merge). A picture nobody can "
            "reach makes the delivery limited, an unread one stops it")
    kinds = next((c for c in manifest["checks"] if c["script"] == "document_types.py"), {})
    require(kinds.get("state") == "pass", "Kinds of documents are missing from the plan (document_types.json): add them, or settle each "
            "in raw/document_plan.json `not_available` (an 8-K without figures: `filings_read`) with the evidence")
    again = next((c for c in manifest["checks"] if c["script"] == "blank_recheck.py"), {})
    require(again.get("state") == "pass", "Documents print a number for cells one reader called before the first or after the last "
            "disclosure (blank_recheck.json): fill each cell, or say in raw/blank_recheck.json why the number is not this row's")
    from result_page import open_questions
    require(not open_questions(root), f"{len(open_questions(root))} open questions of the assembling agents in "
            "raw/open_questions.json; answer each (status closed, answer) before delivery")
    import row_fill
    told, clean = row_fill.summary(root)
    require(clean, told + ". Decide the open numbers in raw/row_fill/decisions-<ID>.json (row_fill.py apply) before delivery")
    evidence_hashes = {}
    for name in ("source_inventory", "presentation", "source_spotcheck", "visual"):
        check = review.get(name, {})
        require(check.get("status") in ({"pass"} if mode == "complete" else {"pass", "limited"}) and check.get("reviewed_scope") and check.get("evidence"), f"Missing actual {name} review with scope and evidence")
        evidence = Path(check["evidence"])
        if not evidence.is_absolute():
            evidence = root / evidence
        require(evidence.is_file() and evidence.stat().st_size > 0,
                f"{name}: referenced review evidence is absent or empty")
        evidence_hashes[name] = {"path": str(evidence.resolve()), "sha256": digest(evidence)}
    if mode == "limited":
        require(isinstance(review.get("limitations"), list) and review["limitations"], "Limited delivery needs explicit remaining limitations")
    values = run / "model_values.json"
    require(values.is_file(), "model_values.json is missing; rerun build")
    values_record = next((c for c in manifest.get("checks", []) if c.get("script") == "model_values.py"), {})
    require(values_record.get("output_sha256") == digest(values),
            "model_values.json changed since build; rerun build")
    write(run / "delivery.json", {"status": mode, "model_sha256": manifest["model_sha256"],
                                 "values_sha256": digest(values),
                                 "evidence_fingerprint": current_evidence,
                                 "workbook_sha256": manifest["workbook_sha256"], "reviews": review, "evidence_hashes": evidence_hashes,
                                 "note": "Limited delivery does not close outstanding full-scope work."})
    return {"status": mode, "workbook": str(run / "model.xlsx")}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="command", required=True)
    p = sub.add_parser("preflight"); p.add_argument("--soffice")
    for cmd in ("init", "merge", "status", "resume"):
        sub.add_parser(cmd).add_argument("workspace", type=Path)
    p = sub.add_parser("decide"); p.add_argument("workspace", type=Path); p.add_argument("--question", required=True); p.add_argument("--answer", required=True)
    p = sub.add_parser("cache"); p.add_argument("workspace", type=Path); p.add_argument("--doc-id", required=True); p.add_argument("--file", type=Path, required=True); p.add_argument("--parsed", type=Path)
    p = sub.add_parser("assemble"); p.add_argument("workspace", type=Path); p.add_argument("--layout", type=Path, required=True)
    p = sub.add_parser("build"); p.add_argument("workspace", type=Path); p.add_argument("--soffice")
    p = sub.add_parser("checkpoint"); p.add_argument("workspace", type=Path); p.add_argument("--layout", type=Path, required=True); p.add_argument("--phase", choices=("core", "supporting"), required=True); p.add_argument("--reason", required=True); p.add_argument("--soffice")
    p = sub.add_parser("progress"); p.add_argument("workspace", type=Path); p.add_argument("--phase", choices=("core", "supporting", "final")); p.add_argument("--blocker"); p.add_argument("--review-minutes", type=float); p.add_argument("--first-output-minutes", type=float)
    p = sub.add_parser("finalize"); p.add_argument("workspace", type=Path); p.add_argument("run", type=Path); p.add_argument("--reviews", type=Path, required=True); p.add_argument("--mode", choices=("complete", "limited"), required=True)
    args = ap.parse_args(argv)
    try:
        if args.command == "preflight": result = preflight(args.soffice)
        elif args.command == "init": result = init(args.workspace)
        elif args.command == "cache": result = cache(args.workspace, args.doc_id, args.file, args.parsed)
        elif args.command == "merge": result = merge(args.workspace)
        elif args.command == "resume": result = resume(args.workspace)
        elif args.command == "decide": result = decide(args.workspace, args.question, args.answer)
        elif args.command == "assemble": result = assemble(args.workspace, args.layout)
        elif args.command == "build": result = build(args.workspace, args.soffice)
        elif args.command == "checkpoint":
            from stage_workbook import checkpoint
            from execution_progress import record_artifact
            result = checkpoint(args.workspace, args.layout, args.phase, args.reason, args.soffice)
            record_artifact(args.workspace, result)
        elif args.command == "progress":
            from execution_progress import progress
            result = progress(args.workspace, phase=args.phase, blocker=args.blocker,
                              review_minutes=args.review_minutes, first_output_minutes=args.first_output_minutes)
        elif args.command == "status": result = status(args.workspace)
        else: result = finalize(args.workspace, args.run, args.reviews, args.mode)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        if args.command in {"build", "checkpoint"}:
            return 1 if result.get("status") in {"draft_issues", "working_issues"} else 3 if result.get("status") in {"draft_limited", "draft_blocked", "working_limited"} else 0
        return 0
    except (ValueError, KeyError, OSError, TypeError, AttributeError) as exc:
        print(json.dumps({"status": "error", "message": str(exc)}, ensure_ascii=False))
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
