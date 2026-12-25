#!/usr/bin/env python3
"""Regression tests for the build-company-model validators.

Covers the 2026-09-11 repair brief: the false-PASS reproductions of
findings F1–F6 (each must now FAIL or come back BLOCKED), positive
controls, saved-XLSX mutation tests, and the count-helper baseline
behaviors. Synthetic fixtures only — semantic work (caption
transcription, the core-metric inclusion test, whether a source truly
supports a number, reviewer independence) is agent work on real
documents and is NOT tested here. This is not a real-company audit.

Run: python3 tests/run_tests.py
Exit 0 = all tests pass.
"""
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
PY = sys.executable
sys.path.insert(0, str(SCRIPTS))

results = []


def run(script, *args):
    p = subprocess.run([PY, str(SCRIPTS / script), *args],
                       capture_output=True, text=True)
    return p.returncode, p.stdout + p.stderr


def check(name, got, want_code, *want_strings):
    code, out = got
    ok = code == want_code and all(s in out for s in want_strings)
    results.append((name, ok))
    print(("PASS " if ok else "FAIL ") + name)
    if not ok:
        print(f"  exit {code} (wanted {want_code}); output:\n{out}")


def wj(d, name, obj):
    p = Path(d) / name
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(obj), encoding="utf-8")
    return str(p)


# ===================== presentation fixtures ==========================
IFRS_BLOCKS = [
    {"name": "nca", "type": "non_current_assets",
     "captions": ["Property, plant and equipment", "Goodwill",
                  "Total non-current assets"]},
    {"name": "ca", "type": "current_assets",
     "captions": ["Inventories", "Trade receivables",
                  "Cash and cash equivalents", "Total current assets"]},
    {"name": "ta", "type": "total_assets", "captions": ["Total assets"]},
    {"name": "eq", "type": "equity",
     "captions": ["Share capital", "Retained earnings", "Total equity"]},
    {"name": "ncl", "type": "non_current_liabilities",
     "captions": ["Long-term borrowings", "Deferred tax liabilities",
                  "Total non-current liabilities"]},
    {"name": "cl", "type": "current_liabilities",
     "captions": ["Trade payables", "Short-term borrowings",
                  "Total current liabilities"]},
    {"name": "teq", "type": "total_equity_and_liabilities",
     "captions": ["Total equity and liabilities"]},
]
POLICY_NAMES = ["ca", "nca", "ta", "cl", "ncl", "eq", "teq"]
US_IS_BLOCKS = [
    {"name": "rev", "type": "current_assets",  # types unused in filed mode
     "captions": ["Product revenue", "Service revenue", "Total revenues"]},
    {"name": "exp", "type": "current_liabilities",
     "captions": ["Cost of sales", "Operating expenses", "Total expenses"]},
]


def seq(blocks, order=None):
    by = {b["name"]: b for b in blocks}
    return [c for n in (order or [b["name"] for b in blocks])
            for c in by[n]["captions"]]


def pres(d, tag, blocks, rows, mode, auth=None, unclassified=False):
    e = {"statement": "BS", "period": "FY2025", "mode": mode,
         "blocks": blocks}
    if auth is not None:
        e["authorized_block_order"] = auth
    if unclassified:
        e["unclassified"] = True
    ef = wj(d, f"e_{tag}.json", e)
    af = wj(d, f"a_{tag}.json", {"rows": rows})
    return run("presentation_check.py", "--actual", af, "--expected", ef)


def presentation_tests(d):
    F, U = "filed_order_required", "us_bs_order_required"
    # PA1 filed-order preservation (positive control)
    check("PA1 filed order pass (filed mode)",
          pres(d, "pa1", US_IS_BLOCKS, seq(US_IS_BLOCKS), F), 0,
          "matches filed order")
    # PA2 classified IFRS correctly reordered, every row retained
    check("PA2 IFRS US order pass, all rows retained",
          pres(d, "pa2", IFRS_BLOCKS, seq(IFRS_BLOCKS, POLICY_NAMES), U),
          0, "required US block order")
    # PA3 F2 core regression: filed IFRS order NOT reordered must FAIL
    check("PA3 unreordered filed IFRS order fails in us-bs mode",
          pres(d, "pa3", IFRS_BLOCKS, seq(IFRS_BLOCKS), U), 1,
          "kept the filed IFRS block order")
    # PA4 within-block swap
    rows = seq(IFRS_BLOCKS, POLICY_NAMES)
    i, j = rows.index("Inventories"), rows.index("Trade receivables")
    rows[i], rows[j] = rows[j], rows[i]
    check("PA4 within-block swap fails",
          pres(d, "pa4", IFRS_BLOCKS, rows, U), 1, "order mismatch")
    # PA5 F2: authorized list omits equity AND actual omits equity rows
    auth = [n for n in POLICY_NAMES if n != "eq"]
    rows = seq(IFRS_BLOCKS, auth)
    check("PA5 auth list omitting equity fails despite matching output",
          pres(d, "pa5", IFRS_BLOCKS, rows, U, auth=auth), 1,
          "missing")
    # PA6 F2: duplicated block in auth list + duplicated rows in actual
    auth = ["ca", "ca", "nca", "ta", "cl", "ncl", "eq", "teq"]
    rows = seq(IFRS_BLOCKS, ["ca"]) + seq(IFRS_BLOCKS, POLICY_NAMES)
    check("PA6 duplicated block fails despite matching output",
          pres(d, "pa6", IFRS_BLOCKS, rows, U, auth=auth), 1,
          "duplicat")
    # PA7 F2: equity first is not a US order
    auth = ["eq", "ca", "nca", "ta", "cl", "ncl", "teq"]
    check("PA7 equity-first authorized list fails",
          pres(d, "pa7", IFRS_BLOCKS, seq(IFRS_BLOCKS, auth), U,
               auth=auth), 1, "required US sequence")
    # PA8 F2: total assets misplaced (at the very end)
    auth = ["ca", "nca", "cl", "ncl", "eq", "teq", "ta"]
    check("PA8 misplaced Total assets fails",
          pres(d, "pa8", IFRS_BLOCKS, seq(IFRS_BLOCKS, auth), U,
               auth=auth), 1, "required US sequence")
    # PA9 duplicated single row
    rows = seq(IFRS_BLOCKS, POLICY_NAMES)
    rows.insert(rows.index("Goodwill") + 1, "Goodwill")
    check("PA9 duplicated row fails",
          pres(d, "pa9", IFRS_BLOCKS, rows, U), 1, "duplicated rows")
    # PA10 empty required statement
    check("PA10 empty statement is an input failure",
          pres(d, "pa10", [], ["x"], U), 2, "empty required statement")
    # PA11 duplicate block ids
    dup = IFRS_BLOCKS[:2] + [dict(IFRS_BLOCKS[1], type="total_assets")]
    check("PA11 duplicate block names are an input failure",
          pres(d, "pa11", dup, seq(IFRS_BLOCKS[:2]), U), 2,
          "duplicate block names")
    # PA12 empty actual rows
    check("PA12 empty output rows fail, not trivially pass",
          pres(d, "pa12", US_IS_BLOCKS, [], F), 2, "actual rows are empty")
    # PA13 classification genuinely undisclosed → blocked, never pass
    check("PA13 undisclosed classification comes back BLOCKED",
          pres(d, "pa13", IFRS_BLOCKS, seq(IFRS_BLOCKS), U,
               unclassified=True), 3, '"presentation": "blocked"',
          "UNRESOLVED")
    # PA14 undisclosed classification + reordered output → fail
    check("PA14 guessing a classification fails",
          pres(d, "pa14", IFRS_BLOCKS, seq(IFRS_BLOCKS, POLICY_NAMES), U,
               unclassified=True), 1, "reordered")
    # PA15 era isolation: era-2 caption inside era-1 column
    rows = seq(US_IS_BLOCKS) + ["MRE Contract revenue"]
    check("PA15 cross-era row fails",
          pres(d, "pa15", US_IS_BLOCKS, rows, F), 1, "extra")
    # PA16 unauthorized reorder in filed mode
    check("PA16 unauthorized reorder fails in filed mode",
          pres(d, "pa16", US_IS_BLOCKS,
               seq(US_IS_BLOCKS, ["exp", "rev"]), F), 1,
          "does not match the filed order")


# ======================= coverage fixtures ============================
def base_plan(extra=()):
    docs = [{"id": "10-K FY2025", "category": "filings",
             "periods": "FY2023-FY2025", "url": "u", "status": "reviewed"},
            {"id": "4Q25 release", "category": "releases",
             "periods": "4Q25", "url": "u", "status": "reviewed"}]
    docs.extend(extra)
    return docs


def m(mid, kind="actual", periods=None, name="Metric", unit="count",
      segment="Aero", aliases=(), candidate=False):
    r = {"metric_id": mid, "name": name, "aliases": list(aliases),
         "segment": segment, "unit": unit, "kind": kind,
         "definition": "d", "definition_version": 1,
         "inclusion_basis": "release KPI table",
         "scope_basis": "window ∩ disclosed range"}
    if kind == "actual":
        r["applicable_periods"] = periods or []
    if candidate:
        r["candidate"] = True
    return r


def cell(mid, period, status="sourced", value=60,
         doc="10-K FY2025", **kw):
    c = {"metric_id": mid, "period": period, "status": status}
    if status == "sourced":
        c["value"] = value
        c["source"] = {"doc_id": doc, "locator": "p. 45"}
    if status == "ndisclosed":
        c["checks"] = [{"doc_id": "10-K FY2025", "by": "value-agent-A"},
                       {"doc_id": "4Q25 release", "by": "second-check-B"}]
    c.update(kw)
    return c


def cov(d, tag, plan, metrics, cells):
    root = Path(d) / tag
    root.mkdir(parents=True, exist_ok=True)
    wj(root, "document_plan.json", {"documents": plan})
    wj(root, "kpi_register.json", {"metrics": metrics})
    wj(root, "kpi_coverage.json", {"cells": cells})
    return run("coverage_check.py", str(root))


def coverage_tests(d):
    Y3 = ["FY2023", "FY2024", "FY2025"]
    # CB1/CB12 positive control: 19 sourced / 20 expected = 95.0% with a
    # confirmed in-scope gap kept in the denominator → numeric gate passes
    mets = [m("a.m1.count.actual.v1", periods=[f"P{i}" for i in range(10)],
              aliases=["Old Name"]),
            m("a.m2.usd.actual.v1", periods=[f"Q{i}" for i in range(10)],
              unit="$M")]
    cells = [cell("a.m1.count.actual.v1", f"P{i}") for i in range(10)]
    cells += [cell("a.m2.usd.actual.v1", f"Q{i}") for i in range(9)]
    cells += [cell("a.m2.usd.actual.v1", "Q9", status="ndisclosed")]
    check("CB1 95.0% with confirmed gap in denominator passes",
          cov(d, "cb1", base_plan(), mets, cells), 0,
          "sourced 19 / expected 20", "95.0%", '"overall": "pass"')
    # CB2 F1: deleting the FY2025 gap record cannot yield 100%
    mets = [m("a.rev.usd.actual.v1", periods=Y3, unit="$M")]
    cells = [cell("a.rev.usd.actual.v1", "FY2023"),
             cell("a.rev.usd.actual.v1", "FY2024")]
    check("CB2 missing expected record detected, denominator stays 3",
          cov(d, "cb2", base_plan(), mets, cells), 3,
          "sourced 2 / expected 3", "missing 1",
          '"numeric_coverage": "blocked"')
    # CB3 F1: duplicating a sourced record 19x never inflates coverage
    cells = [cell("a.rev.usd.actual.v1", "FY2023")] * 19
    cells += [cell("a.rev.usd.actual.v1", "FY2024", status="ndisclosed")]
    check("CB3 duplicate (metric_id, period) records fail",
          cov(d, "cb3", base_plan(), mets, cells), 1, "duplicate")
    # CB4 F3: guidance cannot fill an actual of the same name/segment
    mets = [m("a.ebitda.usd.actual.v1", periods=["FY2025"], unit="$M",
              name="Adjusted EBITDA"),
            m("a.ebitda.usd.guidance.v1", kind="guidance", unit="$M",
              name="Adjusted EBITDA")]
    cells = [cell("a.ebitda.usd.guidance.v1", "FY2026")]
    check("CB4 guidance record leaves the actual missing",
          cov(d, "cb4", base_plan(), mets, cells), 3,
          "sourced 0 / expected 1", "missing 1")
    # CB5 F3: same name, different units = distinct identities
    mets = [m("a.backlog.usd.actual.v1", periods=["FY2025"], unit="$M",
              name="Backlog"),
            m("a.backlog.units.actual.v1", periods=["FY2025"],
              unit="count", name="Backlog")]
    cells = [cell("a.backlog.usd.actual.v1", "FY2025")]
    check("CB5 one unit's record cannot cover the other identity",
          cov(d, "cb5", base_plan(), mets, cells), 3,
          "sourced 1 / expected 2", "missing 1")
    # CB6 pure rename: one identity, aliases preserved, no double count
    mets = [m("a.mods.count.actual.v1", periods=["FY2024", "FY2025"],
              aliases=["CFM56 Modules Sold"], name="Modules produced")]
    cells = [cell("a.mods.count.actual.v1", "FY2024"),
             cell("a.mods.count.actual.v1", "FY2025")]
    check("CB6 rename keeps one identity and passes",
          cov(d, "cb6", base_plan(), mets, cells), 0,
          "sourced 2 / expected 2", '"overall": "pass"')
    # CB7 F4: entirely empty inputs are never a PASS
    check("CB7 empty inputs fail", cov(d, "cb7", [], [], []), 1,
          "empty")
    # CB8 F4: sourced without value / source / period
    mets = [m("a.rev.usd.actual.v1", periods=["FY2025"], unit="$M")]
    bad = {"metric_id": "a.rev.usd.actual.v1", "period": "FY2025",
           "status": "sourced", "source": {"doc_id": "10-K FY2025",
                                           "locator": "p. 1"}}
    check("CB8a sourced without numeric value fails",
          cov(d, "cb8a", base_plan(), mets, [bad]), 1, "no numeric value")
    bad = {"metric_id": "a.rev.usd.actual.v1", "period": "FY2025",
           "status": "sourced", "value": 5}
    check("CB8b sourced without source locator fails",
          cov(d, "cb8b", base_plan(), mets, [bad]), 1, "lacks a source")
    bad = {"metric_id": "a.rev.usd.actual.v1", "status": "sourced",
           "value": 5, "source": {"doc_id": "10-K FY2025",
                                  "locator": "p. 1"}}
    check("CB8c sourced without period fails",
          cov(d, "cb8c", base_plan(), mets, [bad]), 1, "no period")
    # CB9 F4: inaccessible without plan doc; ndisclosed without checks
    cells = [cell("a.rev.usd.actual.v1", "FY2025", status="inaccessible")]
    check("CB9a inaccessible without an inaccessible plan doc fails",
          cov(d, "cb9a", base_plan(), mets, cells), 1,
          "not\n     reference a plan document" if False else "inaccessible")
    bad = {"metric_id": "a.rev.usd.actual.v1", "period": "FY2025",
           "status": "ndisclosed", "checks": [{"doc_id": "10-K FY2025",
                                               "by": "agent-A"}]}
    check("CB9b ndisclosed without two recorded checks fails",
          cov(d, "cb9b", base_plan(), mets, [bad]), 1,
          "two recorded independent checks")
    # CB10 F4: outstanding required sources block normal completion
    plan = base_plan([{"id": "3Q25 supplement", "category": "supp",
                       "periods": "3Q25", "url": "u",
                       "status": "outstanding"}])
    cells = [cell("a.rev.usd.actual.v1", "FY2025")]
    check("CB10 outstanding docs block despite a 100% fill",
          cov(d, "cb10", plan, mets, cells), 3,
          '"source_review": "blocked"')
    # CB11 annual-only + event-only sets; out-of-range record fails
    mets2 = [m("a.hc.count.actual.v1", periods=["FY2024", "FY2025"],
               name="Headcount"),
             m("a.cmd.usd.actual.v1", periods=["EV:CMD2024"],
               name="CMD target base", unit="$M")]
    cells = [cell("a.hc.count.actual.v1", "FY2024"),
             cell("a.hc.count.actual.v1", "FY2025"),
             cell("a.cmd.usd.actual.v1", "EV:CMD2024")]
    check("CB11a justified applicable sets pass without a full grid",
          cov(d, "cb11a", base_plan(), mets2, cells), 0,
          "sourced 3 / expected 3")
    cells.append(cell("a.hc.count.actual.v1", "1Q24"))
    check("CB11b out-of-range period record fails",
          cov(d, "cb11b", base_plan(), mets2, cells), 1, "outside")
    # CB13 legacy register without metric_id refuses (no silent merge)
    root = Path(d) / "cb13"
    root.mkdir()
    wj(root, "document_plan.json", {"documents": base_plan()})
    wj(root, "kpi_register.json",
       {"metrics": [{"name": "Backlog", "segment": "Aero",
                     "unit": "$M", "kind": "actual"}]})
    wj(root, "kpi_coverage.json", {"cells": []})
    check("CB13 legacy register without metric_id is refused",
          run("coverage_check.py", str(root)), 2, "legacy")
    # CB14 explicit register N/A is not a normal pass
    root = Path(d) / "cb14"
    root.mkdir()
    wj(root, "document_plan.json", {"documents": base_plan()})
    wj(root, "kpi_register.json",
       {"metrics": [], "register_na":
        {"basis": "single-metric shell company, user-approved scope"}})
    wj(root, "kpi_coverage.json", {"cells": []})
    check("CB14 explicit N/A comes back blocked, never a 100% pass",
          run("coverage_check.py", str(root)), 3, "not_applicable")
    # CB15 pending guidance output stays visible
    mets = [m("a.rev.usd.actual.v1", periods=["FY2025"], unit="$M"),
            m("a.g.usd.guidance.v1", kind="guidance", unit="$M")]
    cells = [cell("a.rev.usd.actual.v1", "FY2025"),
             {"metric_id": "a.g.usd.guidance.v1", "period": "FY2026",
              "status": "pending"}]
    check("CB15 pending guidance blocks despite 100% actual coverage",
          cov(d, "cb15", base_plan(), mets, cells), 3,
          '"guidance_output": "blocked"')
    # CBI repair area 2A: inaccessible required evidence
    mets = [m("a.rev.usd.actual.v1", periods=["FY2025"], unit="$M")]
    cells = [cell("a.rev.usd.actual.v1", "FY2025")]
    plan_inac = base_plan([{"id": "FY2024 investor day deck",
                            "category": "investor_days",
                            "periods": "FY2024", "url": "u",
                            "status": "inaccessible",
                            "reason": "IR page removed"}])
    check("CBI1 unresolved required inaccessible evidence blocks",
          cov(d, "cbi1", plan_inac, mets, cells), 3,
          '"source_review": "blocked"', "unresolved")
    plan_res = base_plan([{"id": "FY2024 investor day deck",
                           "category": "investor_days",
                           "periods": "FY2024", "url": "u",
                           "status": "inaccessible",
                           "reason": "IR page removed",
                           "resolution": {"by": "10-K FY2025",
                                          "note": "same KPIs restated in "
                                                  "the 10-K"}}])
    check("CBI2 documented alternative resolves the gap",
          cov(d, "cbi2", plan_res, mets, cells), 0,
          "resolved by documented alternative", '"overall": "pass"')
    plan_nr = base_plan([{"id": "superseded 2016 fact sheet",
                          "category": "investor_decks",
                          "periods": "FY2016", "url": "u",
                          "status": "inaccessible",
                          "reason": "superseded by later disclosures",
                          "required": False}])
    check("CBI3 a not-required inaccessible URL does not block",
          cov(d, "cbi3", plan_nr, mets, cells), 0,
          "inaccessible but not required")
    # CB16 below threshold with everything confirmed → fail + stop rule
    mets = [m("a.rev.usd.actual.v1", periods=[f"P{i}" for i in range(10)],
              unit="$M")]
    cells = [cell("a.rev.usd.actual.v1", f"P{i}") for i in range(8)]
    cells += [cell("a.rev.usd.actual.v1", "P8", status="ndisclosed"),
              cell("a.rev.usd.actual.v1", "P9", status="ndisclosed")]
    check("CB16 confirmed 80% fails with the stopping rule",
          cov(d, "cb16", base_plan(), mets, cells), 1, "80.0%",
          "STOPPING RULE")
    # repair-6 B: only REQUIRED outstanding documents block (CB10 is
    # the required-outstanding control; CB1 the complete baseline)
    mets = [m("a.rev.usd.actual.v1", periods=["FY2025"], unit="$M")]
    cells = [cell("a.rev.usd.actual.v1", "FY2025")]
    plan_opt = base_plan([{"id": "2016 fact sheet", "category": "decks",
                           "periods": "FY2016", "url": "u",
                           "status": "outstanding", "required": False,
                           "reason": "superseded by later disclosures"}])
    check("CB17 non-required outstanding doc reports but does not block",
          cov(d, "cb17", plan_opt, mets, cells), 0,
          "outstanding, not required", '"overall": "pass"')
    plan_nr2 = base_plan([{"id": "2016 fact sheet", "category": "decks",
                           "periods": "FY2016", "url": "u",
                           "status": "outstanding", "required": False}])
    check("CB18 required:false without a recorded reason fails",
          cov(d, "cb18", plan_nr2, mets, cells), 1, "no recorded reason")


# ================== workbook build + mutation tests ===================
def make_model():
    return {
        "company": {"name": "TestCo", "ticker": "TST", "currency": "USD",
                    "units": "$ in millions", "model_date": "2026-09-11",
                    "requested_annual_years": 3},
        "periods": {"annual": [{"label": "FY2023", "end": "Dec-23"},
                               {"label": "FY2024", "end": "Dec-24"},
                               {"label": "FY2025", "end": "Dec-25"}],
                    "scrap_cols": 2,
                    "quarterly": [{"label": "1Q26", "end": "Mar-26"},
                                  {"label": "2Q26", "end": "Jun-26"}]},
        "sheets": [
            {"name": "Income Statement", "short": "IS",
             "kind": "statement", "contents": True, "blocks": [
                 {"title": "INCOME STATEMENT — AS REPORTED",
                  "role": "filed", "periods": {"min_label": "FY2024"},
                  "rows": [
                     {"id": "rev_prod", "label": "Product revenue",
                      "type": "input", "indent": 1, "min_label": "FY2024",
                      "values": {"FY2024": 60, "FY2025": 70, "1Q26": 18,
                                 "2Q26": 19}},
                     {"id": "rev_svc", "label": "Service revenue",
                      "type": "input", "indent": 1, "min_label": "FY2024",
                      "values": {"FY2024": 40, "FY2025": 45, "1Q26": 11,
                                 "2Q26": 12}, "note": "10-K p. 40"},
                     {"id": "total_rev", "label": "Total revenues",
                      "type": "subtotal",
                      "children": ["rev_prod", "rev_svc"], "bold": True,
                      "min_label": "FY2024"},
                     {"id": "rev_yoy", "label": "% growth y/y",
                      "type": "growth_yoy", "of": "total_rev",
                      "fmt": "pct", "memo": True, "indent": 2,
                      "min_label": "FY2024"},
                     {"id": "chk_rev", "label": "check: components",
                      "type": "check", "min_label": "FY2024",
                      "expr": "({rev_prod}+{rev_svc})-{total_rev}"},
                     {"type": "spacer"}]},
                 {"title": "EARLIER PRESENTATION — FY2023, AS FILED",
                  "role": "filed", "periods": {"max_label": "FY2023"},
                  "rows": [
                      {"id": "legacy_rev", "label": "Combined revenue",
                       "type": "input", "max_label": "FY2023",
                       "values": {"FY2023": 90}}]},
                 {"title": "MARGINS — SUPPLEMENTARY ANALYSIS",
                  "role": "analysis", "rows": [
                      {"id": "prod_mix", "label": "Product % of revenue",
                       "type": "calc", "fmt": "pct",
                       "min_label": "FY2024",
                       "expr": "{rev_prod}/{total_rev}"}]}]},
            {"name": "Cover", "kind": "table",
             "table": [["Ticker", "TST"], ["Model date", "2026-09-11"]]},
        ],
    }


def workbook_tests(d):
    import build_workbook as bw
    from openpyxl import load_workbook

    wdir = Path(d) / "wb"
    wdir.mkdir()
    mj = wj(wdir, "model.json", make_model())
    xlsx = str(wdir / "TST.xlsx")
    code, out = run("build_workbook.py", mj, xlsx)
    check("WB0 builder runs", (code, out), 0, "wrote")

    # WB1 clean workbook passes fidelity + record binding (positive)
    rec = str(wdir / "record.json")
    check("WB1 clean workbook passes cell-by-cell fidelity",
          run("workbook_check.py", mj, xlsx, "--record", rec), 0,
          "0 mismatch")
    record = json.loads(Path(rec).read_text())
    ok = (len(record["xlsx_sha256"]) == 64 and record["result"] == "pass"
          and record["cells_checked"] > 0)
    results.append(("WB1b record binds hashes", ok))
    print(("PASS " if ok else "FAIL ") + "WB1b record binds hashes")

    # locate cells for mutations via the builder's own registry
    model = make_model()
    builder = bw.Builder(model)
    L = builder.layout
    r_prod = builder.registry["IS"]["rev_prod"]
    r_sub = builder.registry["IS"]["total_rev"]
    c_fy24 = L.col_of["FY2024"]
    c_q1 = L.col_of["1Q26"]

    def mutate(tag, fn):
        p = str(wdir / f"TST_{tag}.xlsx")
        shutil.copy(xlsx, p)
        wbk = load_workbook(p)
        fn(wbk["Income Statement"])
        wbk.save(p)
        return p

    # WB2 F5: hardcoded input changed 60 -> 999999, JSON untouched
    p = mutate("val", lambda ws: ws.cell(row=r_prod, column=c_fy24,
                                         value=999999))
    check("WB2 mutated input value fails fidelity",
          run("workbook_check.py", mj, p), 1, "999999")
    # WB3 F5: subtotal formula replaced by =123456
    p = mutate("frm", lambda ws: ws.cell(row=r_sub, column=c_fy24,
                                         value="=123456"))
    check("WB3 mutated subtotal formula fails fidelity",
          run("workbook_check.py", mj, p), 1, "=123456")
    # WB4 F5: quarterly input deleted after generation
    p = mutate("del", lambda ws: setattr(
        ws.cell(row=r_prod, column=c_q1), "value", None))
    check("WB4 deleted quarterly value fails fidelity",
          run("workbook_check.py", mj, p), 1, "!= spec")
    # WB5 F5/eras: value written into an out-of-span era column
    p = mutate("era", lambda ws: ws.cell(
        row=r_prod, column=L.col_of["FY2023"], value=55))
    check("WB5 value in an out-of-span era column fails",
          run("workbook_check.py", mj, p), 1, "out-of-span")
    # WB6 F6: row heights 15/15/10 verified from the saved file
    wbk = load_workbook(xlsx)
    ws = wbk["Income Statement"]
    drh = ws.sheet_format.defaultRowHeight
    cover_drh = wbk["Cover"].sheet_format.defaultRowHeight
    ok = drh == 15 and cover_drh == 15
    results.append(("WB6 saved row heights are 15 pt (incl. table sheet)",
                    ok))
    print(("PASS " if ok else
           f"FAIL (stmt {drh}, table {cover_drh}) ")
          + "WB6 saved row heights are 15 pt (incl. table sheet)")
    p = mutate("hgt", lambda ws: ws.row_dimensions.__setitem__)  # no-op
    wbk = load_workbook(xlsx)
    tgt = str(wdir / "TST_hgt.xlsx")
    ws = wbk["Income Statement"]
    # find a section-bar row: the analysis block's numbered bar (the
    # face block is the continuous statement and has no bar)
    title_row = builder.block_rows["IS"][2]
    ws.row_dimensions[title_row].height = 18
    wbk.save(tgt)
    check("WB6b mutated section-bar height fails",
          run("workbook_check.py", mj, tgt), 1, "height")
    # WB7 dump-rows from the SAVED workbook feeds the presentation gate
    # (the PERIOD selects the filed block; no block index needed)
    rows_json = str(wdir / "rows.json")
    check("WB7a dump-rows maps the period to the face block",
          run("workbook_check.py", mj, xlsx, "--dump-rows",
              "Income Statement", "FY2025",
              "--out", rows_json), 0, "populated rows")
    got = json.loads(Path(rows_json).read_text())["rows"]
    ok = got == ["Product revenue", "Service revenue", "Total revenues"]
    results.append(("WB7b dumped rows match the filed face", ok))
    print(("PASS " if ok else f"FAIL {got} ")
          + "WB7b dumped rows match the filed face")
    exp = wj(wdir, "exp_face.json",
             {"statement": "IS", "period": "FY2025",
              "mode": "filed_order_required",
              "blocks": [{"name": "face", "type": "current_assets",
                          "captions": ["Product revenue",
                                       "Service revenue",
                                       "Total revenues"]}]})
    check("WB7c saved-workbook rows pass the presentation gate",
          run("presentation_check.py", "--actual", rows_json,
              "--expected", exp), 0, "matches filed order")
    # WBE1 era period maps to the era block, independently of the face
    # (with the analysis block present — repair area 1 positive control)
    era_json = str(wdir / "rows_era.json")
    check("WBE1a era-period dump selects the era block",
          run("workbook_check.py", mj, xlsx, "--dump-rows",
              "Income Statement", "FY2023", "--out", era_json), 0,
          "populated rows")
    got = json.loads(Path(era_json).read_text())["rows"]
    ok = got == ["Combined revenue"]
    results.append(("WBE1b era dump holds only the era's filed rows", ok))
    print(("PASS " if ok else f"FAIL {got} ")
          + "WBE1b era dump holds only the era's filed rows")
    exp_era = wj(wdir, "exp_era.json",
                 {"statement": "IS", "period": "FY2023",
                  "mode": "filed_order_required",
                  "blocks": [{"name": "era", "type": "current_assets",
                              "captions": ["Combined revenue"]}]})
    check("WBE1c era column passes its own filing independently",
          run("presentation_check.py", "--actual", era_json,
              "--expected", exp_era), 0, "matches filed order")
    # WBE2 two filed blocks without periods spans → explicit input error
    m2 = make_model()
    for b in m2["sheets"][0]["blocks"]:
        b.pop("periods", None)
    mj2 = wj(wdir, "model_nospans.json", m2)
    check("WBE2 ambiguous filed blocks demand explicit spans",
          run("workbook_check.py", mj2, xlsx, "--dump-rows",
              "Income Statement", "FY2025", "--out",
              str(wdir / "x.json")), 2, "filed blocks cover")
    # WB8 era columns: FY2023 face rows are empty, era block populated
    check("WB8 verify_model still passes on the clean build",
          run("verify_model.py", mj, xlsx), 0,
          "All verification checks passed")
    # WB10 (HWM reference hierarchy): every block is ONE numbered
    # section — the COMPLETE face statement is section 1 (not split
    # into stage sections), the era and the supporting schedule are
    # their own numbered sections, contents index sits at the top,
    # era rows stay collapsible
    wbk = load_workbook(xlsx)
    ws = wbk["Income Statement"]
    face_a, era_a, sched_a = builder.block_rows["IS"]
    a_face = ws.cell(row=face_a, column=1)
    a_era = ws.cell(row=era_a, column=1)
    a_sched = ws.cell(row=sched_a, column=1)
    ok = (str(a_face.value).startswith("1. Income statement")
          and ws.cell(row=face_a + 1, column=1).value == "Product revenue"
          and str(a_era.value).startswith("2. Earlier presentation")
          and str(a_sched.value).startswith("3. Margins"))
    results.append(("WB10 one numbered section per block; face is one "
                    "complete statement", ok))
    print(("PASS " if ok else
           f"FAIL ({a_face.value!r}/{a_era.value!r}/{a_sched.value!r}) ")
          + "WB10 one numbered section per block; face is one "
            "complete statement")
    ok = (a_face.fill.patternType == "solid"
          and a_era.fill.patternType == "solid"
          and a_sched.fill.patternType == "solid"
          and ws.cell(row=face_a + 1, column=1).fill.patternType is None)
    results.append(("WB10b every section has its band; statement rows "
                    "unbanded", ok))
    print(("PASS " if ok else "FAIL ")
          + "WB10b every section has its band; statement rows unbanded")
    c_sub = ws.cell(row=r_sub, column=c_fy24)
    ok = bool(c_sub.font.bold) and c_sub.border.top.style == "thin"
    results.append(("WB10c subtotal numbers carry bold + accounting "
                    "rule", ok))
    print(("PASS " if ok else "FAIL ")
          + "WB10c subtotal numbers carry bold + accounting rule")
    r_leg = builder.registry["IS"]["legacy_rev"]
    ok = (ws.row_dimensions[r_leg].outlineLevel == 1
          and face_a == 6 + 1 + 1 + 1  # gap, one line of three links, gap
          and all(str(ws.cell(row=7, column=c).value).startswith("=HYPERLINK(") for c in (1, 3, 8)))
    results.append(("WB10d era rows collapsible; contents index at the "
                    "top", ok))
    print(("PASS " if ok else "FAIL ")
          + "WB10d era rows collapsible; contents index at the top")
    # WB11 a supporting schedule placed BEFORE the face fails the
    # assembly-order check — the primary statement stays uninterrupted
    m3 = make_model()
    blks = m3["sheets"][0]["blocks"]
    blks.insert(0, blks.pop(2))
    mj3 = wj(wdir, "model_order.json", m3)
    check("WB11 schedule before the face fails assembly order",
          run("verify_model.py", mj3, xlsx), 2, "assembly order")
    # WB9 real formula engine (LibreOffice), if available
    if shutil.which("soffice"):
        conv = subprocess.run(
            ["soffice", "--headless", "--convert-to", "xlsx",
             "--outdir", str(wdir / "recalc"), xlsx],
            capture_output=True, text=True)
        rp = wdir / "recalc" / "TST.xlsx"
        if conv.returncode == 0 and rp.exists():
            wbk = load_workbook(str(rp), data_only=True)
            ws = wbk["Income Statement"]
            chk_row = builder.registry["IS"]["chk_rev"]
            vals = [ws.cell(row=chk_row, column=L.col_of[lb]).value
                    for lb in ["FY2024", "FY2025", "1Q26", "2Q26"]]
            ok = all(v is None or abs(v) < 0.5 for v in vals)
            results.append(("WB9 LibreOffice recalc: check rows tie", ok))
            print(("PASS " if ok else f"FAIL {vals} ")
                  + "WB9 LibreOffice recalc: check rows tie")
        else:
            print("SKIP WB9 LibreOffice conversion failed")
    else:
        print("SKIP WB9 no LibreOffice — recalculation limitation applies")


# ======================= count_check tests ============================
def count_tests(d):
    cdir = Path(d) / "cc"
    cdir.mkdir()

    def w(name, text):
        p = cdir / name
        p.write_text(text, encoding="utf-8")
        return str(p)

    p = w("fail_docs.md", "| m | v |\n|---|---|\n| a | 1 |\n\n"
          "file: x | rows: 1 | opened: A, B | failed: 10-Q 2Q24 | "
          "caveats: none\n")
    check("CC1 failed-documents output fails and is reported",
          run("count_check.py", p), 1, "FAILED DOCUMENTS", "10-Q 2Q24")
    p = w("headings.md", "# Title\n\n## Section\n\nSome prose only.\n")
    check("CC2 heading-only output fails",
          run("count_check.py", p), 1, "zero data rows")
    p = w("empty.json", "[]")
    check("CC3 empty JSON fails", run("count_check.py", p), 1, "rows: 0")
    p = w("two.json", json.dumps([{"a": 1}, {"a": 2}]))
    check("CC4 two-record JSON counts 2", run("count_check.py", p), 0,
          "rows: 2")
    p = w("vals.jsonl", '{"metric_id": "m", "period": "FY25"}\n'
          '{"metric_id": "m", "period": "FY24"}\n'
          '{"metric_id": "m", "period": "FY23"}\n')
    check("CC5 jsonl counts records", run("count_check.py", p), 0,
          "rows: 3")
    p = w("ok.md", "| m | v |\n|---|---|\n| a | 1 |\n\n"
          "file: x | rows: 1 | opened: A | failed: none | caveats: -\n")
    check("CC6 'failed: none' passes", run("count_check.py", p), 0, "OK")
    p = w("list.md", "# Comparability\n\n- 2022: spin-off, recast\n"
          "- 2019: ASC 842 adoption\n")
    check("CC7 dated-list output counts list items",
          run("count_check.py", p), 0, "list_items: 2")
    # repair area 2B: markdown failed-documents section with blank line
    p = w("fail_section.md", "| m | v |\n|---|---|\n| a | 1 |\n\n"
          "## Failed documents\n\n"
          "- FY2024 investor day deck could not be retrieved.\n")
    check("CC8 failed-documents section after a blank line is caught",
          run("count_check.py", p), 1, "FAILED DOCUMENTS",
          "FY2024 investor day deck")
    # repair area 2C: supported no-disclosure is a completed result
    p = w("nodisc.md", "# Non-GAAP bridge — <COMPANY>\n\n"
          "completed_no_disclosure\n\n"
          "reviewed: FY2025 10-K; 4Q25 release; 2Q26 release; "
          "2Q26 deck\n\n"
          "- Conclusion: the company discloses no non-GAAP measures in "
          "any reviewed document.\n")
    check("CC9 supported no-disclosure is accepted",
          run("count_check.py", p), 0, "completed_no_disclosure")
    p = w("nodisc_bad.md", "completed_no_disclosure\n")
    check("CC10 no-disclosure without reviewed sources still fails",
          run("count_check.py", p), 1, "REJECTED")
    # repair-3 area 2: an empty template must never pass as completed
    # research — marker plus a bare "reviewed:" label with no sources
    p = w("nodisc_tmpl.md", "completed_no_disclosure\n\nreviewed:\n")
    check("CC11 empty no-disclosure template (bare 'reviewed:') fails",
          run("count_check.py", p), 1, "REJECTED")
    p = w("nodisc_nocncl.md", "completed_no_disclosure\n\n"
          "reviewed: FY2025 10-K; 2Q26 release\n")
    check("CC12 no-disclosure with sources but no conclusion fails",
          run("count_check.py", p), 1, "Conclusion")
    # repair-5: an empty field must not consume the newline and swallow
    # the NEXT line as its content (reviewer's reproduction, and the
    # reverse direction)
    p = w("nodisc_eat.md", "completed_no_disclosure\nreviewed:\n\n"
          "Conclusion: No non-GAAP measures were disclosed.\n")
    check("CC13 empty 'reviewed:' cannot swallow the Conclusion line",
          run("count_check.py", p), 1, "REJECTED", "reviewed")
    p = w("nodisc_eat2.md", "completed_no_disclosure\n\nConclusion:\n\n"
          "reviewed: FY2025 10-K; 2Q26 release\n")
    check("CC14 empty 'Conclusion:' cannot swallow the reviewed line",
          run("count_check.py", p), 1, "REJECTED", "Conclusion")


def offset_tests(d):
    """Review item 1 (repair-6): @-n offsets resolve WITHIN the annual
    or interim sequence. The first annual column and the first interim
    column have no predecessor, so their cells stay blank — never a
    reference into the notes column or a scratch column. Later periods
    and cross-sheet expressions stay correct, and the Python evaluator
    agrees with the saved workbook."""
    import build_workbook as bw
    import verify_model as vm
    from openpyxl import load_workbook
    from openpyxl.utils import get_column_letter

    vals_ic = {"FY2023": 100, "FY2024": 110, "FY2025": 120,
               "1Q26": 125, "2Q26": 130}
    vals_np = {"FY2023": 10, "FY2024": 11, "FY2025": 12,
               "1Q26": 3, "2Q26": 4}
    model = {
        "company": {"name": "OffCo", "ticker": "OFF", "currency": "USD",
                    "units": "$ in millions", "model_date": "2026-09-11"},
        "periods": {"annual": [{"label": "FY2023", "end": "Dec-23"},
                               {"label": "FY2024", "end": "Dec-24"},
                               {"label": "FY2025", "end": "Dec-25"}],
                    "scrap_cols": 2,
                    "quarterly": [{"label": "1Q26", "end": "Mar-26"},
                                  {"label": "2Q26", "end": "Jun-26"}]},
        "sheets": [
            {"name": "Balance Sheet", "short": "BS", "kind": "statement",
             "blocks": [{"title": "AS REPORTED", "rows": [
                 {"id": "ic", "label": "Invested capital",
                  "type": "input", "values": vals_ic},
                 {"id": "ta", "label": "Total assets", "type": "input",
                  "style": "total", "values": vals_ic}]}]},
            {"name": "Income Statement", "short": "IS",
             "kind": "statement", "blocks": [{"title": "AS REPORTED",
                                             "rows": [
                 {"id": "nopat", "label": "NOPAT", "type": "input",
                  "values": vals_np},
                 {"id": "roic", "label": "ROIC on average capital",
                  "type": "calc", "fmt": "pct",
                  "expr": "{nopat}/(({BS:ic}+{BS:ic@-1})/2)"}]}]}],
    }
    wdir = Path(d) / "off"
    wdir.mkdir()
    mj = wj(wdir, "model.json", model)
    xlsx = str(wdir / "OFF.xlsx")
    check("OF1 offset model builds", run("build_workbook.py", mj, xlsx),
          0, "wrote")
    builder = bw.Builder(model)
    L = builder.layout
    ws = load_workbook(xlsx)["Income Statement"]
    r_roic = builder.registry["IS"]["roic"]
    first_a = ws.cell(row=r_roic, column=L.col_of["FY2023"]).value
    first_q = ws.cell(row=r_roic, column=L.col_of["1Q26"]).value
    ok = first_a is None and first_q is None
    results.append(("OF2 first annual + first interim cells stay blank",
                    ok))
    print(("PASS " if ok else f"FAIL ({first_a!r}, {first_q!r}) ")
          + "OF2 first annual + first interim cells stay blank")
    f_fy24 = ws.cell(row=r_roic, column=L.col_of["FY2024"]).value
    f_2q26 = ws.cell(row=r_roic, column=L.col_of["2Q26"]).value
    prev_a = get_column_letter(L.col_of["FY2023"])
    prev_q = get_column_letter(L.col_of["1Q26"])
    scrap_letters = [get_column_letter(c) for c in L.scrap_cols]
    ok = (isinstance(f_fy24, str) and f"'Balance Sheet'!{prev_a}" in f_fy24
          and isinstance(f_2q26, str)
          and f"'Balance Sheet'!{prev_q}" in f_2q26
          and not any(f"!{s}" in f_2q26 for s in scrap_letters)
          and "!B" not in f_fy24)
    results.append(("OF3 later periods reference the in-sequence "
                    "predecessor", ok))
    print(("PASS " if ok else f"FAIL {f_fy24!r} / {f_2q26!r} ")
          + "OF3 later periods reference the in-sequence predecessor")
    check("OF4 fidelity passes (generation matches verification)",
          run("workbook_check.py", mj, xlsx), 0, "0 mismatch")
    ev = vm.Evaluator(model)
    g = {lb: ev.value("IS", "roic", lb)
         for lb in ["FY2023", "FY2024", "1Q26", "2Q26"]}
    ok = (g["FY2023"] is None and g["1Q26"] is None
          and abs(g["FY2024"] - 11 / 105) < 1e-9
          and abs(g["2Q26"] - 4 / 127.5) < 1e-9)
    results.append(("OF5 evaluator agrees: unavailable first, correct "
                    "later", ok))
    print(("PASS " if ok else f"FAIL {g} ")
          + "OF5 evaluator agrees: unavailable first, correct later")
    # display style is independent of calc type: an INPUT total still
    # looks like a total (bold blue, double bottom rule)
    wsb = load_workbook(xlsx)["Balance Sheet"]
    r_ta = builder.registry["BS"]["ta"]
    c_ta = wsb.cell(row=r_ta, column=L.col_of["FY2023"])
    ok = (bool(c_ta.font.bold) and c_ta.border.bottom.style == "double"
          and c_ta.border.top.style == "thin"
          and (c_ta.font.color.rgb or "").endswith("1D4ED8"))
    results.append(("OF6 input styled 'total' looks like a total", ok))
    print(("PASS " if ok else "FAIL ")
          + "OF6 input styled 'total' looks like a total")


def escape_tests(d):
    """Repair-9 issue 2 (+3): sheet names with apostrophes must be
    doubled in formulas and hyperlink targets, verified by a REAL
    spreadsheet engine, not the builder's own evaluator; and the
    documented FCF sign convention (CFO + signed capex outflow) gives
    80 from 100 and −20 while the source keeps its filed sign."""
    import build_workbook as bw
    from openpyxl import load_workbook

    model = {
        "company": {"name": "ApoCo", "ticker": "APO", "currency": "USD",
                    "units": "$ in millions", "model_date": "2026-09-11"},
        "periods": {"annual": [{"label": "FY2024", "end": "Dec-24"},
                               {"label": "FY2025", "end": "Dec-25"}],
                    "scrap_cols": 1, "quarterly": []},
        "sheets": [
            {"name": "Women's Health", "short": "WH",
             "kind": "statement", "contents": True, "blocks": [
                 {"title": "SEGMENT P&L", "role": "analysis", "rows": [
                     {"id": "rev", "label": "Revenue", "type": "input",
                      "values": {"FY2024": 100, "FY2025": 120}},
                     {"id": "cfo", "label": "Operating cash flow",
                      "type": "input", "values": {"FY2024": 100}},
                     {"id": "capex",
                      "label": "Purchases of PP&E (as filed)",
                      "type": "input", "values": {"FY2024": -20}},
                     {"id": "fcf", "label": "Free cash flow",
                      "type": "calc", "expr": "{cfo}+{capex}",
                      "style": "subtotal"}]}]},
            {"name": "Summary", "short": "SUM", "kind": "statement",
             "blocks": [{"title": "LINKS", "role": "analysis", "rows": [
                 {"id": "l1", "label": "Women's Health revenue",
                  "type": "link", "ref": "WH:rev"}]}]},
        ],
    }
    wdir = Path(d) / "esc"
    wdir.mkdir()
    mj = wj(wdir, "model.json", model)
    xlsx = str(wdir / "APO.xlsx")
    check("ES1 apostrophe-named sheet builds",
          run("build_workbook.py", mj, xlsx), 0, "wrote")
    b = bw.Builder(model)
    wbk = load_workbook(xlsx)
    ws_sum = wbk["Summary"]
    r_l1 = b.registry["SUM"]["l1"]
    c24 = b.layout.col_of["FY2024"]
    f = ws_sum.cell(row=r_l1, column=c24).value
    ok = (isinstance(f, str) and "'Women''s Health'!" in f
          and "'Women's Health'!" not in f)
    results.append(("ES2 stored formula doubles the apostrophe", ok))
    print(("PASS " if ok else f"FAIL {f!r} ")
          + "ES2 stored formula doubles the apostrophe")
    ws_wh = wbk["Women's Health"]
    link_cell = ws_wh.cell(row=7, column=1).value  # first contents row
    ok = isinstance(link_cell, str) and "#'Women''s Health'!A" in link_cell
    results.append(("ES3 contents hyperlink target escaped", ok))
    print(("PASS " if ok else f"FAIL {link_cell!r} ")
          + "ES3 contents hyperlink target escaped")
    check("ES4 fidelity passes", run("workbook_check.py", mj, xlsx), 0,
          "0 mismatch")
    if shutil.which("soffice"):
        conv = subprocess.run(
            ["soffice", "--headless", "--convert-to", "xlsx",
             "--outdir", str(wdir / "recalc"), xlsx],
            capture_output=True, text=True)
        rp = wdir / "recalc" / "APO.xlsx"
        if conv.returncode == 0 and rp.exists():
            wr = load_workbook(str(rp), data_only=True)
            got_100 = wr["Summary"].cell(row=r_l1, column=c24).value
            got_120 = wr["Summary"].cell(
                row=r_l1, column=b.layout.col_of["FY2025"]).value
            r_fcf = b.registry["WH"]["fcf"]
            r_cap = b.registry["WH"]["capex"]
            got_fcf = wr["Women's Health"].cell(row=r_fcf,
                                                column=c24).value
            got_cap = wr["Women's Health"].cell(row=r_cap,
                                                column=c24).value
            ok = (got_100 == 100 and got_120 == 120
                  and got_fcf == 80 and got_cap == -20)
            results.append(("ES5 REAL recalc: links 100/120, FCF 80, "
                            "capex stays −20", ok))
            print(("PASS " if ok else
                   f"FAIL ({got_100},{got_120},{got_fcf},{got_cap}) ")
                  + "ES5 REAL recalc: links 100/120, FCF 80, capex "
                    "stays −20")
        else:
            print("SKIP ES5 LibreOffice conversion failed")
    else:
        print("SKIP ES5 no LibreOffice")


def monthly_tests(d):
    """Repair-9 issue 5: monthly KPI values SURVIVE in the saved
    workbook on their own month-column grid, quarterly roll-ups are
    traceable live formulas (sum 220; eom = last month), off-grid
    keys on ordinary rows are rejected, and {token} reads of monthly
    rows are refused."""
    import build_workbook as bw
    import verify_model as vm
    from openpyxl import load_workbook
    from openpyxl.utils import get_column_letter

    months = ["2025-01M", "2025-02M", "2025-03M"]
    model = {
        "company": {"name": "MoCo", "ticker": "MOC", "currency": "USD",
                    "units": "$ in millions", "model_date": "2026-09-11"},
        "periods": {"annual": [{"label": "FY2024", "end": "Dec-24"}],
                    "scrap_cols": 1,
                    "quarterly": [{"label": "1Q25", "end": "Mar-25"}]},
        "sheets": [{"name": "Aviation", "short": "S1",
                    "kind": "statement", "blocks": [
            {"title": "MODULE ORDERS — MONTHLY (AS DISCLOSED)",
             "role": "analysis", "months": months, "rows": [
                 {"id": "m_orders", "label": "Module orders (units)",
                  "type": "input",
                  "values": {"2025-01M": 68, "2025-02M": 72,
                             "2025-03M": 80}},
                 {"id": "m_part", "label": "Deliveries (units)",
                  "type": "input",
                  "values": {"2025-01M": 10, "2025-02M": 12}}]},
            {"title": "MODULE ORDERS — QUARTERLY ROLL-UP",
             "role": "analysis", "rows": [
                 {"id": "q_orders",
                  "label": "Module orders (units, quarter sum)",
                  "type": "monthly_rollup", "of": "m_orders",
                  "agg": "sum", "map": {"1Q25": months}},
                 {"id": "e_orders",
                  "label": "Module orders (period-end month)",
                  "type": "monthly_rollup", "of": "m_orders",
                  "agg": "eom", "map": {"1Q25": months}},
                 {"id": "q_part",
                  "label": "Deliveries (units, quarter sum)",
                  "type": "monthly_rollup", "of": "m_part",
                  "agg": "sum", "map": {"1Q25": months}}]}]}],
    }
    wdir = Path(d) / "mon"
    wdir.mkdir()
    mj = wj(wdir, "model.json", model)
    xlsx = str(wdir / "MOC.xlsx")
    check("MK1 monthly model builds", run("build_workbook.py", mj, xlsx),
          0, "wrote")
    b = bw.Builder(model)
    ws = load_workbook(xlsx)["Aviation"]
    r_m = b.registry["S1"]["m_orders"]
    got_vals = [ws.cell(row=r_m, column=bw.DATA_START_COL + i).value
                for i in range(3)]
    got_hdr = [ws.cell(row=r_m - 1, column=bw.DATA_START_COL + i).value
               for i in range(3)]
    ok = got_vals == [68, 72, 80] and got_hdr == months
    results.append(("MK2 monthly values SURVIVE under month headers",
                    ok))
    print(("PASS " if ok else f"FAIL {got_hdr}/{got_vals} ")
          + "MK2 monthly values SURVIVE under month headers")
    r_q = b.registry["S1"]["q_orders"]
    r_e = b.registry["S1"]["e_orders"]
    cq = b.layout.col_of["1Q25"]
    f_sum = ws.cell(row=r_q, column=cq).value
    f_eom = ws.cell(row=r_e, column=cq).value
    cols = [get_column_letter(bw.DATA_START_COL + i) for i in range(3)]
    args = ",".join(f"{c}{r_m}" for c in cols)
    ok = (f_sum == f'=IF(COUNT({args})<3,"",SUM({args}))'
          and f_eom == f'=IF(COUNT({cols[-1]}{r_m})=0,"",'
                       f'{cols[-1]}{r_m})')
    results.append(("MK3 roll-ups are traceable formulas into the "
                    "monthly cells", ok))
    print(("PASS " if ok else f"FAIL {f_sum!r}/{f_eom!r} ")
          + "MK3 roll-ups are traceable formulas into the monthly cells")
    check("MK4 fidelity verifies every month cell",
          run("workbook_check.py", mj, xlsx), 0, "0 mismatch")
    ev = vm.Evaluator(model)
    ok = (ev.value("S1", "q_orders", "1Q25") == 220
          and ev.value("S1", "e_orders", "1Q25") == 80
          and ev.value("S1", "q_part", "1Q25") is None)
    results.append(("MK5 evaluator: sum 220, period-end 80, partial "
                    "quarter unavailable", ok))
    print(("PASS " if ok else "FAIL ")
          + "MK5 evaluator: sum 220, period-end 80, partial quarter "
            "unavailable")
    if shutil.which("soffice"):
        conv = subprocess.run(
            ["soffice", "--headless", "--convert-to", "xlsx",
             "--outdir", str(wdir / "recalc"), xlsx],
            capture_output=True, text=True)
        rp = wdir / "recalc" / "MOC.xlsx"
        if conv.returncode == 0 and rp.exists():
            wr = load_workbook(str(rp), data_only=True)
            got = wr["Aviation"].cell(row=r_q, column=cq).value
            r_p = b.registry["S1"]["q_part"]
            got_p = wr["Aviation"].cell(row=r_p, column=cq).value
            ok = got == 220 and got_p in ("", None)
            results.append(("MK6 REAL recalc: roll-up 220; partial "
                            "quarter blank, never a partial number",
                            ok))
            print(("PASS " if ok else f"FAIL {got!r}/{got_p!r} ")
                  + "MK6 REAL recalc: roll-up 220; partial quarter "
                    "blank, never a partial number")
        else:
            print("SKIP MK6 LibreOffice conversion failed")
    else:
        print("SKIP MK6 no LibreOffice")
    # repair-10 issue 2: a WRONG destination key ("1Q2025" against a
    # "1Q25" grid) is an actionable INPUT ERROR, never silently
    # ignored
    m9 = json.loads(json.dumps(model))
    m9["sheets"][0]["blocks"][1]["rows"][0]["map"] = {"1Q2025": months}
    mj9 = wj(wdir, "model_badkey.json", m9)
    check("MK9 unknown roll-up destination key is an INPUT ERROR",
          run("build_workbook.py", mj9, str(wdir / "badkey.xlsx")), 2,
          "1Q2025", "not a fiscal-period label")
    # rejection: a month key on an ORDINARY grid row is never
    # silently discarded
    m2 = json.loads(json.dumps(model))
    m2["sheets"][0]["blocks"][1]["rows"].append(
        {"id": "bad", "label": "Misfiled monthly value",
         "type": "input", "values": {"2025-01M": 68}})
    mj2 = wj(wdir, "model_offgrid.json", m2)
    check("MK7 off-grid key on an ordinary row is an INPUT ERROR",
          run("build_workbook.py", mj2, str(wdir / "bad.xlsx")), 2,
          "cannot be rendered")
    # a {token} read of a monthly row is refused (its columns are
    # months, not periods)
    m3 = json.loads(json.dumps(model))
    m3["sheets"][0]["blocks"][1]["rows"].append(
        {"id": "leak", "label": "Direct token read",
         "type": "calc", "expr": "{m_orders}*1"})
    mj3 = wj(wdir, "model_leak.json", m3)
    check("MK8 {token} read of a monthly row is refused",
          run("build_workbook.py", mj3, str(wdir / "leak.xlsx")), 2,
          "monthly-block row")


def missing_value_tests(d):
    """Repair-10 issue 3: missing values never become plausible
    numbers — no fabricated -100% growth, no blank-as-zero links, no
    all-blank subtotals showing 0 — while a GENUINE zero still
    computes (-100% growth over a valid prior). Verified in a REAL
    spreadsheet engine AND the Python evaluator. Repair-10 issue 4:
    the recalc scan passes on this clean file, flags an injected
    #DIV/0! with sheet/cell/label/period, and reports an explicit
    LIMITATION when no engine is available."""
    import verify_model as vm
    import build_workbook as bw
    from openpyxl import load_workbook

    model = {
        "company": {"name": "MissCo", "ticker": "MSS",
                    "currency": "USD", "units": "$ in millions",
                    "model_date": "2026-09-11"},
        "periods": {"annual": [{"label": "FY2023", "end": "Dec-23"},
                               {"label": "FY2024", "end": "Dec-24"},
                               {"label": "FY2025", "end": "Dec-25"}],
                    "scrap_cols": 1, "quarterly": []},
        "sheets": [{"name": "Metrics", "short": "MV",
                    "kind": "statement", "blocks": [
            {"title": "MISSING-VALUE CASES", "role": "analysis",
             "rows": [
                 {"id": "rev", "label": "Revenue (zero in FY2024)",
                  "type": "input",
                  "values": {"FY2023": 100, "FY2024": 0}},
                 {"id": "g", "label": "% growth y/y", "fmt": "pct",
                  "type": "growth_yoy", "of": "rev", "memo": True},
                 {"id": "rev2", "label": "Metric missing in FY2025",
                  "type": "input", "values": {"FY2024": 50}},
                 {"id": "g2", "label": "% growth y/y", "fmt": "pct",
                  "type": "growth_yoy", "of": "rev2", "memo": True},
                 {"id": "lnk", "label": "Link to Revenue",
                  "type": "link", "ref": "rev"},
                 {"id": "a", "label": "Component filed FY2023 only",
                  "type": "input", "values": {"FY2023": 5}},
                 {"id": "b", "label": "Component never filed",
                  "type": "input", "values": {}},
                 {"id": "st", "label": "Subtotal", "type": "subtotal",
                  "children": ["a", "b"]},
                 {"id": "chk", "label": "check: components − subtotal",
                  "type": "check", "min_label": "FY2023",
                  "max_label": "FY2023", "expr": "({a}+{b})-{st}"}]}]}],
    }
    wdir = Path(d) / "mv"
    wdir.mkdir()
    mj = wj(wdir, "model.json", model)
    xlsx = str(wdir / "MSS.xlsx")
    check("MV1 missing-value model builds + fidelity",
          (run("build_workbook.py", mj, xlsx)[0]
           or run("workbook_check.py", mj, xlsx)[0], "x"), 0, "x")
    ev = vm.Evaluator(model)
    ok = (ev.value("MV", "g", "FY2024") == -1.0
          and ev.value("MV", "g", "FY2025") is None
          and ev.value("MV", "g2", "FY2025") is None
          and ev.value("MV", "lnk", "FY2025") is None
          and ev.value("MV", "lnk", "FY2024") == 0
          and ev.value("MV", "st", "FY2023") == 5
          and ev.value("MV", "st", "FY2024") is None)
    results.append(("MV2 evaluator: genuine zero computes, missing "
                    "stays unavailable", ok))
    print(("PASS " if ok else "FAIL ")
          + "MV2 evaluator: genuine zero computes, missing stays "
            "unavailable")
    b = bw.Builder(model)
    L = b.layout
    if shutil.which("soffice"):
        conv = subprocess.run(
            ["soffice", "--headless", "--convert-to", "xlsx",
             "--outdir", str(wdir / "recalc"), xlsx],
            capture_output=True, text=True)
        rp = wdir / "recalc" / "MSS.xlsx"
        if conv.returncode == 0 and rp.exists():
            wr = load_workbook(str(rp), data_only=True)["Metrics"]

            def val(rid, lbl):
                return wr.cell(row=b.registry["MV"][rid],
                               column=L.col_of[lbl]).value

            blankish = ("", None)
            ok = (val("g", "FY2024") == -1
                  and val("g2", "FY2025") in blankish
                  and val("lnk", "FY2025") in blankish
                  and val("lnk", "FY2024") == 0
                  and val("lnk", "FY2023") == 100
                  and val("st", "FY2023") == 5
                  and val("st", "FY2024") in blankish)
            results.append(("MV3 REAL recalc: -100% only for the "
                            "genuine zero; blanks stay blank", ok))
            print(("PASS " if ok else "FAIL ")
                  + "MV3 REAL recalc: -100% only for the genuine "
                    "zero; blanks stay blank")
        else:
            print("SKIP MV3 LibreOffice conversion failed")
    else:
        print("SKIP MV3 no LibreOffice")
    # issue 4: the recalc scan — clean file passes
    check("FE1 recalc scan passes on the clean workbook",
          run("workbook_check.py", mj, xlsx, "--recalc-scan"), 0,
          "recalc scan")
    # injected error: a calc dividing by zero in-span
    m2 = json.loads(json.dumps(model))
    m2["sheets"][0]["blocks"][0]["rows"].append(
        {"id": "err", "label": "Broken ratio", "type": "calc",
         "min_label": "FY2023", "max_label": "FY2023",
         "expr": "{rev}/0"})
    mj2 = wj(wdir, "model_err.json", m2)
    x2 = str(wdir / "MSS_err.xlsx")
    run("build_workbook.py", mj2, x2)
    check("FE2 scan flags an ordinary-formula #DIV/0! with location",
          run("workbook_check.py", mj2, x2, "--recalc-scan"), 1,
          "FORMULA ERROR", "#DIV/0!", "Broken ratio", "FY2023")
    # engine unavailable: explicit limitation, never a pass
    p = subprocess.run(
        [PY, str(SCRIPTS / "workbook_check.py"), mj, xlsx,
         "--recalc-scan"],
        capture_output=True, text=True,
        env={**dict(__import__("os").environ),
             "WORKBOOK_CHECK_SOFFICE": "/nonexistent/soffice"})
    ok = p.returncode == 3 and "RECALC LIMITATION" in (p.stdout
                                                       + p.stderr)
    results.append(("FE3 missing engine reports a limitation, never "
                    "a pass", ok))
    print(("PASS " if ok else f"FAIL exit {p.returncode} ")
          + "FE3 missing engine reports a limitation, never a pass")


def bsd_tests(d):
    """Repair-8: BS Detail note schedules classify as schedules —
    never a face statement or a presentation era — whatever their
    disclosure frequency or period cutoffs (reviewer's reproduction:
    annual-only receivables note followed by an open mixed-frequency
    inventory note falsely classified era + statement and rejected by
    the assembly-order check)."""
    import build_workbook as bw
    from openpyxl import load_workbook

    def bsd_model(blocks, notes=None):
        sheet = {"name": "BS Detail", "short": "BSD",
                 "kind": "statement", "blocks": blocks}
        if notes is not None:
            sheet["notes"] = notes
        return {
            "company": {"name": "NoteCo", "ticker": "NTC",
                        "currency": "USD", "units": "$ in millions",
                        "model_date": "2026-09-11"},
            "periods": {"annual": [{"label": "FY2024", "end": "Dec-24"},
                                   {"label": "FY2025", "end": "Dec-25"}],
                        "scrap_cols": 1,
                        "quarterly": [{"label": "1Q26", "end": "Mar-26"}]},
            "sheets": [sheet],
        }

    recv = {"title": "RECEIVABLES, NET — NOTE 4",
            "periods": {"max_label": "FY2025"}, "rows": [
                {"id": "ar_gross", "label": "Gross receivables",
                 "type": "input", "max_label": "FY2025",
                 "values": {"FY2024": 100, "FY2025": 110}}]}
    inv = {"title": "INVENTORY, NET — NOTE 5", "rows": [
        {"id": "inv_raw", "label": "Raw materials", "type": "input",
         "indent": 1, "values": {"FY2024": 50, "FY2025": 60,
                                 "1Q26": 62}},
        {"id": "inv_fg", "label": "Finished goods", "type": "input",
         "indent": 1, "values": {"FY2024": 30, "FY2025": 40,
                                 "1Q26": 41}},
        {"id": "inv_total", "label": "Total inventory, net",
         "type": "input", "style": "subtotal",
         "values": {"FY2024": 80, "FY2025": 100, "1Q26": 103}},
        {"id": "chk_inv", "label": "check: components − total",
         "type": "check",
         "expr": "({inv_raw}+{inv_fg})-{inv_total}"}]}
    wdir = Path(d) / "bsd"
    wdir.mkdir()
    # (a) the exact reproduction, no notes flag: the documented BSD
    # short identifies the notes sheet on its own, so both notes
    # classify schedule + schedule, not era + statement
    m = bsd_model([json.loads(json.dumps(recv)),
                   json.loads(json.dumps(inv))])
    mj = wj(wdir, "model.json", m)
    xlsx = str(wdir / "NTC.xlsx")
    check("BD1 mixed-frequency note sheet builds",
          run("build_workbook.py", mj, xlsx), 0, "wrote")
    check("BD2 verification passes — no false assembly-order block",
          run("verify_model.py", mj, xlsx), 0,
          "All verification checks passed")
    b = bw.Builder(m)
    ws = load_workbook(xlsx)["BS Detail"]
    a1, a2 = b.block_rows["BSD"]
    ok = (str(ws.cell(row=a1, column=1).value)
          .startswith("1. Receivables")
          and str(ws.cell(row=a2, column=1).value)
          .startswith("2. Inventory")
          and ws.cell(row=b.registry["BSD"]["inv_raw"],
                      column=b.layout.col_of["1Q26"]).value == 62
          and ws.cell(row=b.registry["BSD"]["ar_gross"],
                      column=b.layout.col_of["1Q26"]).value is None)
    results.append(("BD3 both note headings kept, in order, values "
                    "intact", ok))
    print(("PASS " if ok else "FAIL ")
          + "BD3 both note headings kept, in order, values intact")
    check("BD4 fidelity passes on the note sheet",
          run("workbook_check.py", mj, xlsx), 0, "0 mismatch")
    # (b) notes:true covers orders the fallback cannot see through:
    # the OPEN note listed first still classifies as a schedule
    m2 = bsd_model([json.loads(json.dumps(inv)),
                    json.loads(json.dumps(recv))], notes=True)
    mj2 = wj(wdir, "model_flag.json", m2)
    x2 = str(wdir / "NTC2.xlsx")
    check("BD5a notes:true sheet builds (open note first)",
          run("build_workbook.py", mj2, x2), 0, "wrote")
    check("BD5b notes:true verification passes (open note first)",
          run("verify_model.py", mj2, x2), 0,
          "All verification checks passed")


def semiannual_tests(d):
    """Repair area 4: H1/H2 filers compare to the prior-year half."""
    import build_workbook as bw
    import verify_model as vm
    from openpyxl import load_workbook

    halves = ["H1-24", "H2-24", "H1-25", "H2-25", "H1-26"]
    vals = dict(zip(halves, [100, 110, 120, 130, 144]))
    model = {
        "company": {"name": "SemiCo", "ticker": "SEM", "currency": "EUR",
                    "units": "€ in millions", "model_date": "2026-09-11"},
        "periods": {"annual": [], "scrap_cols": 1,
                    "interim_per_year": 2,
                    "quarterly": [{"label": h, "end": h} for h in halves]},
        "sheets": [{"name": "Income Statement", "short": "IS",
                    "kind": "statement", "blocks": [
                        {"title": "AS REPORTED", "rows": [
                            {"id": "rev", "label": "Revenue",
                             "type": "input", "values": vals},
                            {"id": "g", "label": "% growth y/y",
                             "type": "growth_yoy", "of": "rev",
                             "fmt": "pct", "memo": True}]}]}],
    }
    wdir = Path(d) / "semi"
    wdir.mkdir()
    mj = wj(wdir, "model.json", model)
    xlsx = str(wdir / "SEM.xlsx")
    code, out = run("build_workbook.py", mj, xlsx)
    check("S1a semiannual model builds", (code, out), 0, "wrote")
    ev = vm.Evaluator(model)
    g = {h: ev.value("IS", "g", h) for h in halves}
    ok = (g["H1-24"] is None and g["H2-24"] is None
          and abs(g["H1-25"] - 0.20) < 1e-9
          and abs(g["H2-25"] - 130 / 110 + 1) < 1e-9
          and abs(g["H1-26"] - 0.20) < 1e-9)
    results.append(("S1b verifier YoY: 20% and 20%, first year blank", ok))
    print(("PASS " if ok else f"FAIL {g} ")
          + "S1b verifier YoY: 20% and 20%, first year blank")
    # the SAVED formula must reference the prior-year half (2 back),
    # not 4 back — checked against the file, not the same assumption
    builder = bw.Builder(model)
    L = builder.layout
    ws = load_workbook(xlsx)["Income Statement"]
    r_g = builder.registry["IS"]["g"]
    from openpyxl.utils import get_column_letter
    f_h126 = ws.cell(row=r_g, column=L.col_of["H1-26"]).value
    r_rev = builder.registry["IS"]["rev"]  # growth refs the OF row
    prev_ref = f"{get_column_letter(L.col_of['H1-25'])}{r_rev}"
    wrong_ref = f"{get_column_letter(L.col_of['H1-24'])}{r_rev}"
    ok = (isinstance(f_h126, str) and prev_ref in f_h126
          and wrong_ref not in f_h126
          and ws.cell(row=r_g, column=L.col_of["H1-24"]).value is None
          and ws.cell(row=r_g, column=L.col_of["H2-24"]).value is None)
    results.append(("S1c saved formula compares H1-26 to H1-25", ok))
    print(("PASS " if ok else f"FAIL {f_h126!r} ")
          + "S1c saved formula compares H1-26 to H1-25")
    check("S1d fidelity check passes on the semiannual build",
          run("workbook_check.py", mj, xlsx), 0, "0 mismatch")


def era_integration_tests(d):
    """Repair-3 area 1: historical quarters belong to the ERA that filed
    them, even though quarterly columns sit to the RIGHT of every annual
    column. Annual FY2023–FY2025 + quarterly 1Q24, 2Q24, 1Q25; the
    earlier presentation era covers FY2024 and the 2024 quarters; the
    face era covers FY2025 and 1Q25. Old quarterly values must be SAVED
    in the era block's cells, each period's dump must select its own
    era's block, and each must pass its own presentation check."""
    import build_workbook as bw
    from openpyxl import load_workbook

    model = {
        "company": {"name": "EraCo", "ticker": "ERA", "currency": "USD",
                    "units": "$ in millions", "model_date": "2026-09-11"},
        "periods": {"annual": [{"label": "FY2023", "end": "Dec-23"},
                               {"label": "FY2024", "end": "Dec-24"},
                               {"label": "FY2025", "end": "Dec-25"}],
                    "scrap_cols": 1,
                    "quarterly": [{"label": "1Q24", "end": "Mar-24"},
                                  {"label": "2Q24", "end": "Jun-24"},
                                  {"label": "1Q25", "end": "Mar-25"}]},
        "sheets": [
            {"name": "Income Statement", "short": "IS",
             "kind": "statement", "blocks": [
                 {"title": "INCOME STATEMENT — AS REPORTED",
                  "role": "filed",
                  "periods": {"min_label": "FY2025", "min_q": "1Q25"},
                  "rows": [
                      {"id": "new_prod", "label": "Product revenue",
                       "type": "input", "indent": 1,
                       "min_label": "FY2025", "min_q": "1Q25",
                       "values": {"FY2025": 84, "1Q25": 20}},
                      {"id": "new_svc", "label": "Service revenue",
                       "type": "input", "indent": 1,
                       "min_label": "FY2025", "min_q": "1Q25",
                       "values": {"FY2025": 56, "1Q25": 13}},
                      {"id": "new_total", "label": "Total revenues",
                       "type": "subtotal", "bold": True,
                       "min_label": "FY2025", "min_q": "1Q25",
                       "children": ["new_prod", "new_svc"]},
                      {"id": "chk_rev", "label": "check: components",
                       "type": "check",
                       "min_label": "FY2025", "min_q": "1Q25",
                       "expr": "({new_prod}+{new_svc})-{new_total}"},
                      {"type": "spacer"}]},
                 {"title": "EARLIER PRESENTATION — THROUGH 2Q24, AS FILED",
                  "role": "filed",
                  "periods": {"max_label": "FY2024", "max_q": "2Q24"},
                  "rows": [
                      {"id": "old_rev", "label": "Revenue, net",
                       "type": "input", "indent": 1,
                       "max_label": "FY2024", "max_q": "2Q24",
                       "values": {"FY2023": 100, "FY2024": 120,
                                  "1Q24": 28, "2Q24": 30}},
                      {"type": "spacer"}]},
                 {"title": "MARGINS — SUPPLEMENTARY ANALYSIS",
                  "role": "analysis", "rows": [
                      {"id": "mix", "label": "Product % of revenue",
                       "type": "calc", "fmt": "pct",
                       "min_label": "FY2025", "min_q": "1Q25",
                       "expr": "{new_prod}/{new_total}"}]}]}],
    }
    wdir = Path(d) / "era"
    wdir.mkdir()
    mj = wj(wdir, "model.json", model)
    xlsx = str(wdir / "ERA.xlsx")
    check("EI1 era model builds", run("build_workbook.py", mj, xlsx), 0,
          "wrote")
    builder = bw.Builder(model)
    L = builder.layout
    ws = load_workbook(xlsx)["Income Statement"]
    r_old = builder.registry["IS"]["old_rev"]
    r_new = builder.registry["IS"]["new_prod"]
    got = {lb: ws.cell(row=r_old, column=L.col_of[lb]).value
           for lb in ["FY2023", "FY2024", "1Q24", "2Q24", "1Q25", "FY2025"]}
    ok = (got["1Q24"] == 28 and got["2Q24"] == 30
          and got["FY2023"] == 100 and got["FY2024"] == 120
          and got["1Q25"] is None and got["FY2025"] is None)
    results.append(("EI2 old quarterly values SAVED in the era block", ok))
    print(("PASS " if ok else f"FAIL {got} ")
          + "EI2 old quarterly values SAVED in the era block")
    face_q24 = ws.cell(row=r_new, column=L.col_of["1Q24"]).value
    ok = face_q24 is None
    results.append(("EI3 face rows stay empty in old quarters", ok))
    print(("PASS " if ok else f"FAIL {face_q24!r} ")
          + "EI3 face rows stay empty in old quarters")
    # per-period dumps: each period must select exactly its own era's
    # block and pass its own presentation gate
    cases = [("1Q24", ["Revenue, net"], "era"),
             ("2Q24", ["Revenue, net"], "era"),
             ("FY2023", ["Revenue, net"], "era"),
             ("1Q25", ["Product revenue", "Service revenue",
                       "Total revenues"], "face"),
             ("FY2025", ["Product revenue", "Service revenue",
                         "Total revenues"], "face")]
    for period, want_rows, tag in cases:
        rows_json = str(wdir / f"rows_{period}.json")
        check(f"EI4 {period} dump selects the {tag} block",
              run("workbook_check.py", mj, xlsx, "--dump-rows",
                  "Income Statement", period, "--out", rows_json), 0,
              "populated rows")
        rows = json.loads(Path(rows_json).read_text())["rows"]
        ok = rows == want_rows
        results.append((f"EI5 {period} rows match its era", ok))
        print(("PASS " if ok else f"FAIL {rows} ")
              + f"EI5 {period} rows match its era")
        exp = wj(wdir, f"exp_{period}.json",
                 {"statement": "IS", "period": period,
                  "mode": "filed_order_required",
                  "blocks": [{"name": tag, "type": "current_assets",
                              "captions": want_rows}]})
        check(f"EI6 {period} passes its own presentation check",
              run("presentation_check.py", "--actual", rows_json,
                  "--expected", exp), 0, "matches filed order")
    # the saved old-quarter cells are inside the checked span: fidelity
    # passes clean and catches a mutated 2Q24 value
    check("EI7 fidelity passes on the era build",
          run("workbook_check.py", mj, xlsx), 0, "0 mismatch")
    p = str(wdir / "ERA_mut.xlsx")
    shutil.copy(xlsx, p)
    wbk = load_workbook(p)
    wbk["Income Statement"].cell(row=r_old, column=L.col_of["2Q24"],
                                 value=777777)
    wbk.save(p)
    check("EI8 mutated old-quarter value fails fidelity",
          run("workbook_check.py", mj, p), 1, "777777")
    check("EI9 verify_model passes on the era build",
          run("verify_model.py", mj, xlsx), 0,
          "All verification checks passed")
    # a MISSING interim boundary must surface as an error — old
    # quarters must never be silently dropped or defaulted to the
    # latest era. Same model, max_q removed from the era block and row
    # while the 1Q24/2Q24 values remain.
    m2 = json.loads(json.dumps(model))
    era_blk = m2["sheets"][0]["blocks"][1]
    era_blk["periods"].pop("max_q")
    era_blk["rows"][0].pop("max_q")
    mj2 = wj(wdir, "model_noq.json", m2)
    check("EI10 builder refuses values outside a span (missing max_q)",
          run("build_workbook.py", mj2, str(wdir / "ERA_bad.xlsx")), 2,
          "INPUT ERROR", "1Q24", "min_q/max_q")
    ok = not (wdir / "ERA_bad.xlsx").exists()
    results.append(("EI10b no workbook written on the refusal", ok))
    print(("PASS " if ok else "FAIL ")
          + "EI10b no workbook written on the refusal")
    check("EI11 verifier independently fails the same contradiction",
          run("verify_model.py", mj2, xlsx), 2, "1Q24")
    # EI12 L1 continuous face totals: a filed total the face carries
    # across ALL eras ("continuous": true) builds and saves its
    # era-year values, and the era dump stays clean of face rows
    m4 = json.loads(json.dumps(model))
    m4["sheets"][0]["blocks"][0]["rows"].insert(2, {
        "id": "grand_rev", "label": "Total revenues (all eras)",
        "type": "input", "style": "subtotal", "continuous": True,
        "values": {"FY2023": 100, "FY2024": 120, "1Q24": 28,
                   "2Q24": 30, "FY2025": 140, "1Q25": 33}})
    mj4 = wj(wdir, "model_cont.json", m4)
    x4 = str(wdir / "ERA_cont.xlsx")
    check("EI12 continuous face total builds", run(
        "build_workbook.py", mj4, x4), 0, "wrote")
    b4 = bw.Builder(json.loads(Path(mj4).read_text()))
    ws4 = load_workbook(x4)["Income Statement"]
    r_g = b4.registry["IS"]["grand_rev"]
    ok = (ws4.cell(row=r_g, column=b4.layout.col_of["FY2023"]).value == 100
          and ws4.cell(row=r_g, column=b4.layout.col_of["1Q24"]).value == 28)
    results.append(("EI12b continuous era-year values are saved", ok))
    print(("PASS " if ok else "FAIL ")
          + "EI12b continuous era-year values are saved")
    check("EI12c fidelity passes with the continuous total",
          run("workbook_check.py", mj4, x4), 0, "0 mismatch")
    # repair-9 issue 1: identity is POSITION-INDEPENDENT — a genuine
    # era swapped in front of the face keeps its era identity, so the
    # assembly-order check FAILS the misplaced arrangement (repair-8's
    # positional fallback wrongly re-labeled both as schedules and
    # passed it)
    m5 = json.loads(json.dumps(model))
    blks5 = m5["sheets"][0]["blocks"]
    blks5[0], blks5[1] = blks5[1], blks5[0]
    mj5 = wj(wdir, "model_swap.json", m5)
    check("EI13 era placed before the face fails the order check",
          run("verify_model.py", mj5, xlsx), 2, "assembly order")


def main():
    with tempfile.TemporaryDirectory() as d:
        presentation_tests(d)
        coverage_tests(d)
        workbook_tests(d)
        era_integration_tests(d)
        offset_tests(d)
        bsd_tests(d)
        escape_tests(d)
        monthly_tests(d)
        missing_value_tests(d)
        semiannual_tests(d)
        count_tests(d)
    failed = [n for n, ok in results if not ok]
    print(f"\n{len(results) - len(failed)}/{len(results)} tests passed."
          + (f" FAILED: {failed}" if failed else ""))
    print("Scope: synthetic fixtures; mechanical checks only. Caption "
          "transcription, core-metric inclusion, source truth, and "
          "reviewer independence are semantic reviews on real documents "
          "and are not covered here.")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
