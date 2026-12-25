"""Grid audit: every blank input cell on the saved workbook's period grid needs a
recorded reason; likely misses need a cell-level check. Synthetic fixtures only."""
import collections
import copy
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
import document_types  # noqa: E402
import grid_audit as ga  # noqa: E402
import model_pipeline as pipeline  # noqa: E402

A = ["FY2022", "FY2023", "FY2024", "FY2025"]
Q = ["1Q24", "2Q24", "3Q24", "4Q24", "1Q25", "2Q25", "3Q25", "4Q25"]


def model():
    vals = lambda labels, v=10: {p: v for p in labels}
    rows = [
        # all annual + 1Q-3Q, 4Q blank -> Q4_GAP at 4Q24 and 4Q25
        {"id": "rev", "label": "Revenue", "type": "input", "values": vals(A + ["1Q24", "2Q24", "3Q24", "1Q25", "2Q25", "3Q25"])},
        # annual only from FY2023 -> EDGE_PRIOR_YEAR at FY2022, quarters CADENCE (block mostly both)
        {"id": "emp", "label": "Employees", "type": "input", "metric_id": "co.employees.count.actual.v1",
         "values": vals(["FY2023", "FY2024", "FY2025"])},
        # FY2023 missing between filled years -> INTERIOR_GAP; full quarters
        {"id": "orders", "label": "Orders", "type": "input", "values": vals(["FY2022", "FY2024", "FY2025"] + Q)},
        # all quarters of FY2024 filled but FY2024 blank -> FY_GAP
        {"id": "ship", "label": "Shipments", "type": "input", "values": vals(["FY2022", "FY2023", "FY2025"] + Q)},
        {"id": "total", "label": "Total", "type": "subtotal", "children": ["rev", "orders"]},
    ]
    split = [
        {"id": "units_a", "label": "Units", "type": "input", "values": vals(A)},
        {"id": "units_q", "label": "Units (quarter)", "type": "input", "values": vals(Q)},
    ]
    return {"company": {"name": "Synthetic", "ticker": "SYN", "currency": "USD", "units": "$m"},
            "periods": {"annual": [{"label": a, "end": "Dec"} for a in A], "scrap_cols": 5,
                        "quarterly": [{"label": q, "end": "Q"} for q in Q]},
            "sheets": [{"name": "Segment", "short": "S1", "kind": "statement",
                        "blocks": [{"title": "FINANCIAL VIEW", "rows": rows},
                                   {"title": "UNITS", "rows": split}]}]}


PERIODS = {"ar22": ["FY2022"], "ar23": ["FY2023"], "ar24": ["FY2024"], "ar25": ["FY2025"],
           "q4r24": ["4Q24"], "q4r25": ["4Q25"], "10q125": ["1Q25"], "10q225": ["2Q25"]}
PLAN = {"documents": [{"id": d, "status": "reviewed", "category": "filing", "periods": per} for d, per in PERIODS.items()]
        + [{"id": "deck-lost", "status": "inaccessible", "reason": "404", "category": "deck", "periods": ["FY2023"]}]}


def full_reasons():
    """Reasons that resolve every blank in model(), each with the evidence the rules require."""
    return {"entries": [
        {"sheet": "Segment", "row_id": "rev", "periods": ["4Q24", "4Q25"], "reason": "not_disclosed",
         "docs": ["q4r24", "q4r25", "ar24", "ar25"], "reviewers": ["sweep_4q", "check_b"],
         "note": "no Q4 table; FY-9M not compatible"},
        {"sheet": "Segment", "row_id": "emp", "scope": "quarterly", "reason": "cadence_not_disclosed",
         "docs": ["10q125", "10q225"], "reviewers": ["sweep_q"], "note": "headcount only in the annual report"},
        {"sheet": "Segment", "row_id": "emp", "scope": "annual", "to": "FY2022", "reason": "before_first_disclosure",
         "boundary": "FY2023", "comparative_checked": "ar23", "docs": ["ar23", "ar22"], "reviewers": ["sweep_fy23"]},
        {"sheet": "Segment", "row_id": "orders", "periods": ["FY2023"], "reason": "not_disclosed",
         "docs": ["ar23", "ar24"], "reviewers": ["sweep_fy23", "check_b"]},
        {"sheet": "Segment", "row_id": "ship", "periods": ["FY2024"], "reason": "not_disclosed",
         "docs": ["ar24", "q4r24"], "reviewers": ["sweep_fy24", "check_b"]},
        {"sheet": "Segment", "row_id": "units_q", "distinct_from": "units_a", "docs": ["ar24", "q4r24"],
         "note": "deck counts shipments; the annual table counts recognised sales"},
        {"sheet": "Segment", "row_id": "units_a", "scope": "quarterly", "reason": "cadence_not_disclosed",
         "docs": ["10q125", "10q225"], "reviewers": ["sweep_q"]},
        {"sheet": "Segment", "row_id": "units_q", "scope": "annual", "reason": "cadence_not_disclosed",
         "docs": ["ar24", "ar25"], "reviewers": ["sweep_fy"]},
        {"sheet": "Segment", "row_id": "units_q", "periods": ["FY2024", "FY2025"], "reason": "not_disclosed",
         "docs": ["ar24", "ar25"], "reviewers": ["sweep_fy", "check_b"], "note": "shipment count not in annual"},
    ]}


class GridAuditTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.d = Path(self.tmp.name)
        self.model = model()

    def run_audit(self, reasons=None, plan=PLAN, mdl=None, extra=(), as_agents=True):
        """as_agents: move each not_disclosed entry into one file per named reviewer, the way
        sweep agents write them, so reviewer independence is proven by files."""
        if reasons is not None and as_agents and "--reasons-dir" not in extra:
            host, agents = [], collections.defaultdict(list)
            for e in reasons["entries"]:
                if e.get("reason") == "not_disclosed" and isinstance(e.get("reviewers"), list) and len(e["reviewers"]) >= 2:
                    for rv in e["reviewers"]:
                        agents[rv].append(e)
                else:
                    host.append(e)
            if agents:
                adir = self.d / "agents_auto"
                adir.mkdir(exist_ok=True)
                for f in adir.glob("*.json"):
                    f.unlink()
                for rv, entries in agents.items():
                    (adir / f"{rv}.json").write_text(json.dumps({"entries": entries}))
                reasons = {"entries": host}
                extra = (*extra, "--reasons-dir", str(adir))
        m = self.d / "model.json"
        m.write_text(json.dumps(mdl or self.model))
        x = self.d / "model.xlsx"
        b = subprocess.run([sys.executable, str(SCRIPTS / "build_workbook.py"), str(m), str(x)],
                           capture_output=True, text=True)
        self.assertEqual(b.returncode, 0, b.stdout + b.stderr)
        args = [sys.executable, str(SCRIPTS / "grid_audit.py"), str(x), "--model", str(m),
                "--out", str(self.d / "out.json"), "--worklist", str(self.d / "work.json"),
                "--emit-sheet", str(self.d / "sheet.json"), *extra]
        if reasons is not None:
            (self.d / "reasons.json").write_text(json.dumps(reasons))
            args += ["--reasons", str(self.d / "reasons.json")]
        if plan is not None:
            (self.d / "plan.json").write_text(json.dumps(plan))
            args += ["--plan", str(self.d / "plan.json")]
        r = subprocess.run(args, capture_output=True, text=True)
        out = json.loads((self.d / "out.json").read_text()) if (self.d / "out.json").exists() else {}
        return r.returncode, out

    def test_no_reasons_blocks_and_flags_the_typical_misses(self):
        code, out = self.run_audit()
        self.assertEqual(code, 3)
        self.assertEqual(out["status"], "blocked")
        self.assertEqual(out["unexplained"], out["blank"])
        flags = out["likely_miss_flags"]
        for f in ("Q4_GAP", "EDGE_PRIOR_YEAR", "INTERIOR_GAP", "FY_GAP", "CADENCE"):
            self.assertIn(f, flags)
        self.assertEqual(len(out["split_rows_unacknowledged"]), 1)
        work = json.loads((self.d / "work.json").read_text())
        self.assertIn("4Q24", work["periods"])
        self.assertTrue(any(i["row_id"] == "rev" and "Q4_GAP" in i["flags"] for i in work["periods"]["4Q24"]))

    def test_complete_reasons_pass_and_grid_counts_the_whole_window(self):
        code, out = self.run_audit(full_reasons())
        self.assertEqual((code, out["status"]), (0, "pass"), out)
        self.assertEqual(out["grid_cells"], 6 * (len(A) + len(Q)))
        self.assertEqual(out["explained"], out["blank"])
        sheet = json.loads((self.d / "sheet.json").read_text())
        self.assertEqual(sheet["name"], "Blank Cell Audit")
        self.assertTrue(any(isinstance(c, dict) and c.get("text") == ga.WHY["cadence_not_disclosed"] for r in sheet["table"] for c in r))

    def test_audit_sheet_uses_plain_words_and_links_each_row(self):
        """Rows sharing a caption stay distinct (section and link); no ids or reason codes on the sheet."""
        m = copy.deepcopy(self.model)
        m["sheets"][0]["blocks"][1]["rows"][1]["label"] = "Units"     # same caption as units_a
        code, out = self.run_audit(full_reasons(), mdl=m)
        self.assertEqual(code, 0, out)
        sheet = json.loads((self.d / "sheet.json").read_text())
        table = sheet["table"]
        text = lambda c: c["text"] if isinstance(c, dict) else c
        at = sheet["filter_row"] - 4                               # the table starts in worksheet row 4
        head = [text(c) for c in table[at]]
        self.assertEqual(head, ga.AUDIT_COLS)
        body = table[at + 1:]
        units = [r for r in body if text(r[1]) == "Units"]
        self.assertEqual(len({r[1]["url"] for r in units}), 2)
        self.assertTrue(all(text(r[4]) == "Units" for r in units))
        self.assertTrue(all(r[1]["url"].startswith("#'") for r in body))
        # the summary at the top adds up, and the Cover takes its counts from it
        by_sheet = [r for r in table[2:at] if r and str(r[0].get("url", "")).startswith("#'")]
        for r in by_sheet:
            self.assertEqual(r[1]["value"], sum(c["value"] for c in r[2:]))
        self.assertEqual(sheet["stats"]["empty"], sum(r[1]["value"] for r in by_sheet))
        self.assertEqual(sheet["stats"]["least_certain"], sum(r[2]["value"] for r in by_sheet))
        lines = [json.dumps(r) for r in body]
        self.assertEqual(len(lines), len(set(lines)), "no two lines read the same")
        self.assertEqual(len(sheet["col_widths"]), len(head))
        self.assertFalse(any(c.get("wrap") for r in body for c in r))          # every line stays one row high
        for r in body:
            for c in r:
                self.assertNotRegex(str(text(c)), r"\b[a-z]+_[a-z_]+\b")

    def test_row_level_reason_cannot_cover_a_likely_miss(self):
        r = full_reasons()
        r["entries"][0] = {"sheet": "Segment", "row_id": "rev", "scope": "quarterly", "reason": "cadence_not_disclosed",
                           "docs": ["10q125", "10q225"], "reviewers": ["sweep_q"]}
        code, out = self.run_audit(r)
        self.assertEqual((code, out["needs_cell_level_check"]), (3, 2))

    def test_edge_flag_needs_comparative_or_cell_level(self):
        r = full_reasons()
        del r["entries"][2]["comparative_checked"]
        code, out = self.run_audit(r)
        # comparative_checked is required for before/after reasons (shared-rules §7)
        self.assertEqual(code, 1)
        self.assertTrue(any("comparative_checked" in m for m in out["invalid_entries"]))

    def test_cadence_flag_needs_cadence_evidence(self):
        r = full_reasons()
        r["entries"][1] = {"sheet": "Segment", "row_id": "emp", "scope": "quarterly", "reason": "no_item_this_period",
                           "docs": ["10q125"], "reviewers": ["x"]}
        code, out = self.run_audit(r)
        self.assertEqual((code, out["needs_cadence_evidence"]), (3, len(Q)))

    def test_weak_reasons_cannot_clear_flags(self):
        for reason, extra in (("user_excluded", {"note": "analyst"}), ("not_applicable", {"docs": ["q4r24", "q4r25"], "reviewers": ["x"]}),
                              ("no_item_this_period", {"docs": ["q4r24", "q4r25"], "reviewers": ["x"]})):
            with self.subTest(reason=reason):
                r = full_reasons()
                r["entries"][0] = {"sheet": "Segment", "row_id": "rev", "periods": ["4Q24", "4Q25"], "reason": reason, **extra}
                code, out = self.run_audit(r)
                self.assertEqual((code, out["needs_cell_level_check"]), (3, 2), out.get("invalid_entries"))

    def test_invalid_entries_fail(self):
        nd = {"sheet": "Segment", "row_id": "orders", "periods": ["FY2023"], "reason": "not_disclosed"}
        cases = {
            "not_disclosed at row level": {**nd, "periods": None, "scope": "annual", "docs": ["ar23", "ar24"], "reviewers": ["a", "b"]},
            "reviewers as a string": {**nd, "docs": ["ar23", "ar24"], "reviewers": "a"},
            "doc not in plan": {**nd, "docs": ["ar23", "nowhere"], "reviewers": ["a", "b"]},
            "docs do not cover the period": {**nd, "docs": ["ar25", "q4r25"], "reviewers": ["a", "b"]},
            "boundary of the other cadence": {"sheet": "Segment", "row_id": "emp", "scope": "annual", "reason": "before_first_disclosure",
                                              "boundary": "1Q24", "docs": ["ar23"], "reviewers": ["a"]},
            "periods not before boundary": {"sheet": "Segment", "row_id": "emp", "scope": "annual", "reason": "before_first_disclosure",
                                            "boundary": "FY2022", "docs": ["ar22"], "reviewers": ["a"]},
            "comparative not among docs": {"sheet": "Segment", "row_id": "emp", "scope": "annual", "to": "FY2022",
                                           "reason": "before_first_disclosure", "boundary": "FY2023",
                                           "comparative_checked": "ar24", "docs": ["ar23"], "reviewers": ["a"]},
            "unknown row": {"sheet": "Segment", "row_id": "nope", "periods": ["FY2023"], "reason": "pending", "note": "x"},
            "other row is a different metric": {"sheet": "Segment", "row_id": "rev", "periods": ["4Q24"], "reason": "in_other_row",
                                                "other_row": "orders", "docs": ["q4r24"]},
            "other row blank too": {"sheet": "Segment", "row_id": "rev", "periods": ["4Q24"], "reason": "in_other_row",
                                    "other_row": "emp", "relation": "derived", "docs": ["q4r24"]},
            "from after to": {"sheet": "Segment", "row_id": "emp", "scope": "quarterly", "from": "3Q25", "to": "1Q24",
                              "reason": "cadence_not_disclosed", "docs": ["10q125", "10q225"], "reviewers": ["a"]},
            "cadence docs of the wrong cadence": {"sheet": "Segment", "row_id": "emp", "scope": "quarterly",
                                                  "reason": "cadence_not_disclosed", "docs": ["ar24", "ar25"], "reviewers": ["a"]},
            "any-period reason on a populated row": {"sheet": "Segment", "row_id": "orders", "scope": "all",
                                                     "reason": "not_disclosed_any_period", "docs": ["ar23", "ar24"], "reviewers": ["a", "b"]},
            "distinct_from without documents": {"sheet": "Segment", "row_id": "units_q", "distinct_from": "units_a", "note": "x"},
            "unknown reason": {"sheet": "Segment", "row_id": "rev", "periods": ["4Q24"], "reason": "made_up"},
        }
        for name, bad in cases.items():
            with self.subTest(case=name):
                bad = {k: v for k, v in bad.items() if v is not None}
                r = full_reasons()
                r["entries"].append(bad)
                code, out = self.run_audit(r)
                self.assertEqual((code, out["status"]), (1, "fail"), out.get("invalid_entries"))

    def test_conflicting_cell_reasons_block(self):
        r = full_reasons()
        r["entries"].append({"sheet": "Segment", "row_id": "orders", "periods": ["FY2023"], "reason": "no_item_this_period",
                             "docs": ["ar23"], "reviewers": ["c"]})
        code, out = self.run_audit(r)
        self.assertEqual((code, out["conflicting_reasons"]), (3, 1))

    def test_inaccessible_is_limited_and_pending_blocks(self):
        r = full_reasons()
        r["entries"][3] = {"sheet": "Segment", "row_id": "orders", "periods": ["FY2023"], "reason": "inaccessible",
                           "docs": ["deck-lost"]}
        code, out = self.run_audit(r)
        self.assertEqual((code, out["status"]), (3, "limited"), out)
        r["entries"][3] = {"sheet": "Segment", "row_id": "orders", "periods": ["FY2023"], "reason": "pending",
                           "note": "second reader not yet run"}
        code, out = self.run_audit(r)
        self.assertEqual((code, out["status"], out["pending"], out["explained"] + 1), (3, "blocked", 1, out["blank"]))
        work = json.loads((self.d / "work.json").read_text())
        self.assertTrue(any(i["status"] == "pending" for i in work["periods"]["FY2023"]))

    def test_reviewer_names_typed_in_the_host_file_give_a_limited_result(self):
        code, out = self.run_audit(full_reasons(), as_agents=False)
        self.assertEqual((code, out["status"]), (3, "limited"))
        self.assertEqual(out["not_disclosed_declared_reviewers"], 6)

    def test_agent_files_prove_reviewer_independence(self):
        agents = self.d / "agents"
        agents.mkdir()
        cell = {"sheet": "Segment", "row_id": "orders", "periods": ["FY2023"], "reason": "not_disclosed", "docs": ["ar23"]}
        (agents / "sweep_fy23.json").write_text(json.dumps({"entries": [cell]}))
        r = full_reasons()
        del r["entries"][3]  # the host file no longer claims two reviewers for orders FY2023
        code, out = self.run_audit(r, extra=("--reasons-dir", str(agents)))
        # orders FY2023 has one agent reader; the five other not_disclosed cells name reviewers
        # in the host file only, which no longer counts once agent files exist
        self.assertEqual((code, out["needs_second_reader"]), (3, 6))
        (agents / "check_b.json").write_text(json.dumps({"entries": [{**cell, "docs": ["ar24"], "reviewers": ["ignored"]}]}))
        # the other not_disclosed cells in the host file now need agent files too
        for name, entry in (("sweep_4q", r["entries"][0]), ("sweep_fy24", r["entries"][3]), ("sweep_fy", r["entries"][-1])):
            (agents / f"{name}.json").write_text(json.dumps({"entries": [entry]}))
        existing = json.loads((agents / "check_b.json").read_text())["entries"]
        (agents / "check_b.json").write_text(json.dumps({"entries": existing + [r["entries"][0], r["entries"][3], r["entries"][-1]]}))
        code, out = self.run_audit(r, extra=("--reasons-dir", str(agents)))
        self.assertEqual((code, out["status"]), (0, "pass"), out)

    def test_whole_row_not_disclosed_from_two_agent_files(self):
        """ASML v1.4.1 run, defect 1.1: a row-level not_disclosed_any_period needed two reviewers in ONE
        entry, so two readers writing their own files could never clear an empty row."""
        mdl = copy.deepcopy(self.model)
        mdl["sheets"][0]["blocks"][0]["rows"].append(
            {"id": "adj_eps", "label": "Adjusted EPS", "type": "input", "metric_id": "co.adj_eps.v1", "values": {}})
        agents = self.d / "agents_row"
        agents.mkdir()
        row = {"sheet": "Segment", "row_id": "adj_eps", "scope": "all", "reason": "not_disclosed_any_period"}
        (agents / "R1.json").write_text(json.dumps({"entries": [{**row, "docs": ["ar24"]}]}))
        code, one = self.run_audit(full_reasons(), mdl=mdl, extra=("--reasons-dir", str(agents)))
        self.assertEqual(one["explained_by_reason"].get("not_disclosed_any_period", 0), 0, one)  # one reader: not enough
        self.assertEqual(one["invalid_entries"], [])           # an agent file's single reader is a valid entry
        (agents / "X1.json").write_text(json.dumps({"entries": [{**row, "docs": ["ar25"]}]}))
        code, two = self.run_audit(full_reasons(), mdl=mdl, extra=("--reasons-dir", str(agents)))
        n = two["explained_by_reason"].get("not_disclosed_any_period", 0)
        self.assertGreater(n, 0, two)                           # the whole empty row is explained
        # the only change between the runs is the adj_eps row moving from needs_second_reader to explained
        self.assertEqual(one["needs_second_reader"], two["needs_second_reader"] + n)

    def test_stale_reason_for_a_now_populated_cell_is_reported_not_counted(self):
        r = full_reasons()
        mdl = copy.deepcopy(self.model)
        mdl["sheets"][0]["blocks"][0]["rows"][2]["values"]["FY2023"] = 7
        code, out = self.run_audit(r, mdl=mdl)
        self.assertEqual(code, 0)
        self.assertTrue(any("populated" in s for s in out["stale_entries"]))

    def test_formula_row_must_compute_a_value_to_hold_a_blank(self):
        r = full_reasons()
        r["entries"].append({"sheet": "Segment", "row_id": "rev", "periods": ["4Q24"], "reason": "in_other_row",
                             "other_row": "total", "relation": "derived", "docs": ["q4r24"]})
        code, out = self.run_audit(r)  # 'total' = rev + orders, and rev is blank at 4Q24
        self.assertEqual((code, out["status"]), (1, "fail"), out.get("invalid_entries"))

    def test_no_item_cannot_clear_a_gap_inside_a_kpi_series(self):
        r = full_reasons()
        r["entries"][3] = {"sheet": "Segment", "row_id": "orders", "periods": ["FY2023"], "reason": "no_item_this_period",
                           "docs": ["ar23"], "reviewers": ["x"]}
        code, out = self.run_audit(r)
        self.assertEqual((code, out["needs_cell_level_check"]), (3, 1))

    def test_annual_only_rate_row_gets_no_year_end_4q_check(self):
        reg = self.d / "register.json"
        reg.write_text(json.dumps({"metrics": [{"metric_id": "co.employees.count.actual.v1", "measurement_type": "rate"}]}))
        code, out = self.run_audit(full_reasons(), extra=("--register", str(reg)))
        work = json.loads((self.d / "work.json").read_text())
        self.assertFalse(any(i["row_id"] == "emp" for items in work["periods"].values() for i in items))

    def test_host_entry_cannot_silently_override_an_agent_file(self):
        agents = self.d / "agents"
        agents.mkdir()
        cell = {"sheet": "Segment", "row_id": "orders", "periods": ["FY2023"]}
        (agents / "a.json").write_text(json.dumps({"entries": [{**cell, "reason": "inaccessible", "docs": ["deck-lost"]}]}))
        r = full_reasons()
        code, out = self.run_audit(r, extra=("--reasons-dir", str(agents)), as_agents=False)
        self.assertGreaterEqual(out["conflicting_reasons"], 1)
        r["entries"][3]["override_note"] = "deck reopened; both annual reports read"
        code, out = self.run_audit(r, extra=("--reasons-dir", str(agents)), as_agents=False)
        self.assertEqual(out["conflicting_reasons"], 0)

    def test_stock_row_year_end_must_also_fill_4q(self):
        reg = self.d / "register.json"
        reg.write_text(json.dumps({"metrics": [{"metric_id": "co.employees.count.actual.v1", "measurement_type": "stock"}]}))
        code, out = self.run_audit(full_reasons(), extra=("--register", str(reg)))
        # 4Q24 and 4Q25 of the stock row, and of units_a, which has no register entry and so is treated like a stock
        self.assertEqual((code, out["needs_cell_level_check"]), (3, 4))
        work = json.loads((self.d / "work.json").read_text())
        flagged = {i["row_id"] for i in work["periods"]["4Q25"] if "Q4_GAP" in i["flags"]}
        self.assertEqual(flagged, {"emp", "units_a"})

    def test_workbook_only_mode_reads_any_saved_workbook(self):
        m = self.d / "model.json"
        m.write_text(json.dumps(self.model))
        x = self.d / "model.xlsx"
        subprocess.run([sys.executable, str(SCRIPTS / "build_workbook.py"), str(m), str(x)], check=True,
                       capture_output=True)
        r = subprocess.run([sys.executable, str(SCRIPTS / "grid_audit.py"), str(x)], capture_output=True, text=True)
        self.assertEqual(r.returncode, 3)
        summary = json.loads(r.stdout)
        self.assertEqual(summary["mode"], "workbook_only")
        self.assertEqual(summary["split_rows_unacknowledged"], 1)


class StructureTests(unittest.TestCase):
    """Era spans, note schedules, monthly blocks, semiannual labels and venue-split rows."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.d = Path(self.tmp.name)

    def audit(self, mdl, *extra):
        m, x = self.d / "m.json", self.d / "m.xlsx"
        m.write_text(json.dumps(mdl))
        b = subprocess.run([sys.executable, str(SCRIPTS / "build_workbook.py"), str(m), str(x)], capture_output=True, text=True)
        self.assertEqual(b.returncode, 0, b.stdout + b.stderr)
        r = subprocess.run([sys.executable, str(SCRIPTS / "grid_audit.py"), str(x), "--model", str(m),
                            "--out", str(self.d / "o.json"), "--worklist", str(self.d / "w.json"), *extra],
                           capture_output=True, text=True)
        self.assertIn(r.returncode, (0, 1, 3), r.stdout + r.stderr)
        return json.loads((self.d / "o.json").read_text()), json.loads((self.d / "w.json").read_text())

    @staticmethod
    def base(sheets, annual=A, quarterly=Q, n=4):
        return {"company": {"name": "S", "ticker": "S", "currency": "USD", "units": "$m"},
                "periods": {"annual": [{"label": a, "end": a} for a in annual], "scrap_cols": 5,
                            "interim_per_year": n, "quarterly": [{"label": q, "end": q} for q in quarterly]},
                "sheets": sheets}

    def test_era_owns_its_span_and_face_owns_the_rest(self):
        face = {"title": "FACE", "periods": {"min_label": "FY2024", "min_q": "1Q24"}, "rows": [
            {"id": "rev", "label": "Revenue", "type": "input", "values": {p: 1 for p in ["FY2024", "FY2025"] + Q}}]}
        era = {"title": "OLD", "periods": {"max_label": "FY2023"}, "rows": [
            {"id": "rev_old", "label": "Net sales (old)", "type": "input", "values": {"FY2022": 1, "FY2023": 1}}]}
        out, _ = self.audit(self.base([{"name": "IS", "short": "IS", "kind": "statement", "blocks": [face, era]}]))
        self.assertEqual((out["status"], out["grid_cells"], out["blank"]), ("pass", 12, 0), out)

    def test_note_schedules_with_spans_stay_on_the_full_grid(self):
        blocks = [{"title": t, "periods": {"max_label": "FY2025"}, "rows": [
            {"id": rid, "label": rid, "type": "input", "max_label": "FY2025", "values": {a: 1 for a in A}}]}
            for t, rid in (("GOODWILL", "gw"), ("INTANGIBLES", "intang"))]
        out, _ = self.audit(self.base([{"name": "BS Detail", "short": "BSD", "kind": "statement", "notes": True, "blocks": blocks}]))
        self.assertEqual((out["status"], out["grid_cells"], out["blank"]), ("blocked", 24, 16), out)

    def test_monthly_block_cells_are_audited(self):
        months = ["2025-01M", "2025-02M", "2025-03M"]
        blocks = [{"title": "FACE", "rows": [{"id": "rev", "label": "Revenue", "type": "input", "values": {p: 1 for p in A + Q}}]},
                  {"title": "MONTHLY DELIVERIES", "role": "analysis", "months": months, "rows": [
                      {"id": "deliv", "label": "Deliveries", "type": "input", "values": {"2025-01M": 5, "2025-03M": 7}}]}]
        out, work = self.audit(self.base([{"name": "Ops", "short": "OPS", "kind": "statement", "blocks": blocks}]))
        self.assertEqual((out["monthly_cells"], out["unexplained"]), (3, 1), out)
        self.assertEqual(work["periods"]["2025-02M"][0]["flags"], ["INTERIOR_GAP"])

    def test_semiannual_labels_get_the_year_end_check(self):
        halves = ["H1-24", "H2-24", "H1-25", "H2-25"]
        rows = [{"id": "rev", "label": "Revenue", "type": "input", "values": {"FY2024": 1, "FY2025": 1, "H1-24": 1, "H1-25": 1}}]
        out, work = self.audit(self.base([{"name": "IS", "short": "IS", "kind": "statement", "blocks": [{"title": "IS", "rows": rows}]}],
                                         annual=["FY2024", "FY2025"], quarterly=halves, n=2))
        self.assertEqual(out["likely_miss_flags"].get("Q4_GAP"), 2, out)
        self.assertIn("H2-25", work["periods"])

    def test_venue_split_rows_are_detected(self):
        rows = [{"id": "headcount", "label": "Employees", "type": "input", "values": {a: 1 for a in A}},
                {"id": "headcount_deck", "label": "Employees (deck)", "type": "input", "values": {q: 1 for q in Q}}]
        out, _ = self.audit(self.base([{"name": "Ops", "short": "OPS", "kind": "statement", "blocks": [{"title": "OPS", "rows": rows}]}]))
        self.assertEqual(len(out["split_rows_unacknowledged"]), 1, out)

    def test_q4_derived_from_ytd_as_filed_row_is_accepted(self):
        qs = ["1Q24", "2Q24", "3Q24", "4Q24"]
        rows = [{"id": "rev", "label": "Revenue", "type": "input", "values": {"FY2024": 400, "1Q24": 90, "2Q24": 100, "3Q24": 100}},
                {"id": "rev_ytd", "label": "Revenue — YTD as filed", "type": "input", "min_q": "1Q24",
                 "values": {"1Q24": 90, "2Q24": 190, "3Q24": 290, "4Q24": 400}, "max_label": "FY2024", "min_label": "FY2024"},
                {"id": "rev_q4", "label": "Revenue — 4Q derived (FY − 9M)", "type": "calc", "missing_policy": "strict",
                 "applicable_periods": ["4Q24"], "period_expr": {"4Q24": "{rev_ytd}-{rev_ytd@-1}"}}]
        mdl = self.base([{"name": "IS", "short": "IS", "kind": "statement", "blocks": [{"title": "IS", "rows": rows}]}],
                        annual=["FY2024"], quarterly=qs)
        plan = self.d / "plan.json"
        plan.write_text(json.dumps({"documents": [{"id": "ar24", "status": "reviewed", "periods": ["FY2024"]}]}))
        reasons = self.d / "r.json"
        reasons.write_text(json.dumps({"entries": [
            {"sheet": "IS", "row_id": "rev", "periods": ["4Q24"], "reason": "in_other_row", "other_row": "rev_q4",
             "relation": "derived", "docs": ["ar24"]},
            {"sheet": "IS", "row_id": "rev_ytd", "scope": "annual", "reason": "in_other_row", "other_row": "rev",
             "relation": "ytd_as_filed", "docs": ["ar24"]}]}))
        out, _ = self.audit(mdl, "--reasons", str(reasons), "--plan", str(plan))
        self.assertEqual(out["status"], "pass", out)

    def test_quarter_start_cannot_bound_annual_cells(self):
        rows = [{"id": "rev", "label": "Revenue", "type": "input", "values": {p: 1 for p in A + Q}},
                {"id": "book", "label": "Bookings", "type": "input", "values": {q: 1 for q in Q}}]
        mdl = self.base([{"name": "Ops", "short": "OPS", "kind": "statement", "blocks": [{"title": "OPS", "rows": rows}]}])
        plan = self.d / "plan.json"
        plan.write_text(json.dumps(PLAN))
        reasons = self.d / "r.json"
        reasons.write_text(json.dumps({"entries": [
            {"sheet": "Ops", "row_id": "book", "scope": "annual", "reason": "before_first_disclosure",
             "boundary": "1Q24", "docs": ["10q125"], "reviewers": ["a"]}]}))
        out, _ = self.audit(mdl, "--reasons", str(reasons), "--plan", str(plan))
        self.assertEqual(out["status"], "fail", out)


class PipelineGridTests(unittest.TestCase):
    """build() shows the reasons on a Blank Cell Audit sheet; finalize() refuses
    a workbook with an unexplained blank in either mode."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        pipeline.init(self.root)
        raw = self.root / "raw"
        self.metric = {"metric_id": "co.revenue.actual.v1", "name": "Revenue", "scope": "statement",
                       "segment": "company-level", "kind": "actual", "measurement_type": "flow", "unit": "USD millions",
                       "basis_id": "co-v1", "definition": "Revenue", "scope_basis": "annual filings",
                       "applicable_periods": ["FY2024", "FY2025"]}
        no_text = "synthetic test document without a text layer"
        # one parsed document so the disclosure inventory has text to read
        # (an inventory that read nothing is blocked, never passed)
        parsed = raw / "parsed_filing.txt"
        parsed.write_text("Revenue for the year is shown in the statements.\n", encoding="utf-8")
        none = [{"type": k, "periods": "all", "reason": "none_published", "evidence": "a test company that publishes one filing"}
                for k in document_types.KINDS]
        pipeline.write(raw / "document_plan.json", {"not_available": none, "documents": [{"id": "filing", "status": "reviewed", "category": "filing", "url": "https://x.example/f",
                                                                   "parsed_path": "raw/parsed_filing.txt", "parsed_sha256": pipeline.digest(parsed),
                                                                   "no_table_reason": "synthetic filing: one sentence, no table"},
                                                                  {"id": "filing2", "status": "reviewed", "category": "filing", "url": "https://x.example/g", "no_text_reason": no_text}]})
        pipeline.write(raw / "metric_register.json", {"metrics": [self.metric],
            "kpi_na": {"basis": "none", "evidence": [{"doc_id": "filing", "locator": "all"}]},
            "note_detail_na": {"basis": "none", "evidence": [{"doc_id": "filing", "locator": "all"}]}})
        rec = lambda p, v: {"observation_id": "f-" + p, "metric_id": self.metric["metric_id"], "period": p, "status": "sourced",
                            "value": v, "basis_id": "co-v1", "kind": "actual", "measurement_type": "flow",
                            "unit": "USD millions", "source": {"doc_id": "filing", "locator": "IS"}}
        (raw / "observations" / "b.jsonl").write_text(json.dumps(rec("FY2025", 120)) + "\n")
        self.metric["applicable_periods"] = ["FY2025"]
        pipeline.write(raw / "metric_register.json", {"metrics": [self.metric],
            "kpi_na": {"basis": "none", "evidence": [{"doc_id": "filing", "locator": "all"}]},
            "note_detail_na": {"basis": "none", "evidence": [{"doc_id": "filing", "locator": "all"}]}})
        layout = {"company": {"name": "Co", "ticker": "CO", "currency": "USD", "units": "$m", "requested_annual_years": 2},
                  "periods": {"annual": [{"label": "FY2024", "end": "Dec-24"}, {"label": "FY2025", "end": "Dec-25"}], "quarterly": [], "scrap_cols": 5},
                  "sheets": [{"name": "Income Statement", "short": "IS", "kind": "statement", "blocks": [{"title": "IS", "rows": [
                      {"id": "revenue", "label": "Revenue", "type": "input", "metric_id": self.metric["metric_id"]},
                      {"id": "tie", "label": "Check", "type": "check", "expr": "{revenue}-{revenue}"}]}]},
                             {"name": "Sources", "kind": "table", "table": [["Sources"]]}]}
        pipeline.write(self.root / "layout.json", layout)
        pipeline.merge(self.root)
        pipeline.assemble(self.root, self.root / "layout.json")

    def reviews(self, result):
        ev = self.root / "review.md"
        ev.write_text("reviewed")
        block = {"status": "pass", "reviewed_scope": "all", "evidence": str(ev)}
        manifest = pipeline.effective_manifest(Path(result["run"]))
        path = self.root / "reviews.json"
        pipeline.write(path, {"model_sha256": manifest["model_sha256"], "workbook_sha256": manifest["workbook_sha256"],
                              "evidence_fingerprint": manifest["evidence_fingerprint"], "source_inventory": block,
                              "presentation": block, "source_spotcheck": block, "visual": block,
                              "limitations": ["synthetic"]})
        return path

    def test_unexplained_blank_blocks_finalize(self):
        result = pipeline.build(self.root)
        grid = [c for c in result["checks"] if c["script"] == "grid_audit.py"]
        self.assertEqual(grid[0]["exit_code"], 3)
        self.assertTrue((self.root / "raw" / "blank_worklist.json").is_file())
        self.assertEqual(result["status"], "draft_blocked")
        with self.assertRaisesRegex(ValueError, "blocked"):
            pipeline.finalize(self.root, result["run"], self.reviews(result), "limited")

    def test_explained_blank_is_shown_on_audit_sheet_and_passes_grid_gate(self):
        pipeline.write(self.root / "raw" / "blank_cells.json", {"entries": [
            {"sheet": "Income Statement", "row_id": "revenue", "scope": "annual", "to": "FY2024",
             "reason": "before_first_disclosure", "boundary": "FY2025", "comparative_checked": "filing",
             "docs": ["filing"], "reviewers": ["sweep"]}]})
        result = pipeline.build(self.root)
        grid = [c for c in result["checks"] if c["script"] == "grid_audit.py"]
        self.assertEqual(grid[0]["exit_code"], 0, (Path(result["run"]) / grid[0]["log"]).read_text())
        from openpyxl import load_workbook
        wb = load_workbook(Path(result["run"]) / "model.xlsx")
        self.assertIn("Blank Cell Audit", wb.sheetnames)
        self.assertLess(wb.sheetnames.index("Blank Cell Audit"), wb.sheetnames.index("Sources"))
        done = pipeline.finalize(self.root, result["run"], self.reviews(result), "limited")
        self.assertEqual(done["status"], "limited")
        run = Path(result["run"])
        delivery = json.loads((run / "delivery.json").read_text())
        values = json.loads((run / "model_values.json").read_text())
        self.assertEqual(delivery["values_sha256"], pipeline.digest(run / "model_values.json"))
        self.assertEqual(values["model_sha256"], delivery["model_sha256"])
        self.assertEqual(values["workbook_sha256"], delivery["workbook_sha256"])

    def test_edited_values_export_cannot_finalize(self):
        pipeline.write(self.root / "raw" / "blank_cells.json", {"entries": [
            {"sheet": "Income Statement", "row_id": "revenue", "scope": "annual", "to": "FY2024",
             "reason": "before_first_disclosure", "boundary": "FY2025", "comparative_checked": "filing",
             "docs": ["filing"], "reviewers": ["sweep"]}]})
        result = pipeline.build(self.root)
        run = Path(result["run"])
        data = json.loads((run / "model_values.json").read_text())
        data["rows"] = []
        (run / "model_values.json").write_text(json.dumps(data))
        with self.assertRaisesRegex(ValueError, "model_values.json changed since build"):
            pipeline.finalize(self.root, result["run"], self.reviews(result), "limited")


    def test_tampered_audit_record_cannot_finalize(self):
        pipeline.write(self.root / "raw" / "blank_cells.json", {"entries": [
            {"sheet": "Income Statement", "row_id": "revenue", "scope": "annual", "to": "FY2024",
             "reason": "before_first_disclosure", "boundary": "FY2025", "comparative_checked": "filing",
             "docs": ["filing"], "reviewers": ["sweep"]}]})
        result = pipeline.build(self.root)
        out = Path(result["run"]) / "grid_audit.json"
        data = json.loads(out.read_text())
        data["status"] = "pass"
        data["note"] = "edited"
        out.write_text(json.dumps(data))
        with self.assertRaisesRegex(ValueError, "Grid audit is 'missing'"):
            pipeline.finalize(self.root, result["run"], self.reviews(result), "limited")


if __name__ == "__main__":
    unittest.main()
