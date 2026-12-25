"""v1.5: tables read once by script and compared with the model by value; exclusions need a home;
standard items; script-proved blank reasons; the result page; saves with proof. Synthetic data only."""
import argparse
import contextlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SKILL = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SKILL / "scripts"))
sys.path.insert(0, str(SKILL / "tools"))
import auto_blanks  # noqa: E402
import disclosure_inventory as inv  # noqa: E402
import fetch_free  # noqa: E402
import required_items  # noqa: E402
import table_store  # noqa: E402
import workbook_check  # noqa: E402

A, Q = ["FY2023", "FY2024", "FY2025"], ["1Q25", "2Q25", "3Q25", "4Q25"]


def html(tables, text=""):
    """tables: [(title, [header cells], [[label, v, v...]])]; numbers sit in <div> inside <td>, as in real filings."""
    out = ["<html><body>"]
    for title, head, rows in tables:
        out.append("<p>%s</p><table>" % title)
        out.append("<tr><td></td>" + "".join("<td><div>%s</div></td>" % h for h in head) + "</tr>")
        for r in rows:
            out.append("<tr>\n" + "\n".join("<td><div><p>%s</p></div></td>" % c for c in r) + "\n</tr>")
        out.append("</table>")
    out.append("".join("<p>%s</p>" % t for t in ([text] if isinstance(text, str) else text)) + "</body></html>")
    return "".join(out)


def workspace(root, docs):
    """docs: {id: (periods, html, extra plan fields)}"""
    root = Path(root)
    (root / "raw" / "cache").mkdir(parents=True)
    plan = []
    for i, (periods, page, extra) in docs.items():
        f = root / "raw" / "cache" / (i + ".htm")
        f.write_text(page, encoding="utf-8")
        plan.append({"id": i, "status": "reviewed", "category": "10-K" if periods[0].startswith("FY") else "10-Q",
                     "periods": periods, "url": "https://x.example/" + i, "cached_path": "raw/cache/%s.htm" % i, **extra})
    (root / "raw" / "document_plan.json").write_text(json.dumps({"documents": plan}))
    return root


def values(rows, annual=A, quarterly=Q):
    return {"periods": {"annual": annual, "quarterly": quarterly}, "spec": {}, "workbook_sha256": "w",
            "rows": [{"token": "%s:%s" % (short, rid), "sheet": sheet, "id": rid, "label": label, "type": "input", "fmt": None,
                      "values": {**dict.fromkeys(annual + quarterly), **vals}} for sheet, short, rid, label, vals in rows]}


def inventory(root, vals, decisions=None, admission=None):
    root = Path(root)
    (root / "v.json").write_text(json.dumps(vals))
    if decisions is not None:
        (root / "raw" / "candidate_decisions.json").write_text(json.dumps({"decisions": decisions}))
    if admission is not None:
        (root / "raw" / "kpi_admission.json").write_text(json.dumps(admission))
    from openpyxl import Workbook
    wb = Workbook()
    wb.remove(wb.active)
    rowmap = wb.create_sheet("_Model Row Map")
    rowmap.append(["sheet", "row_id", "row", "block", "type"])
    for r in vals["rows"]:
        ws = wb[r["sheet"]] if r["sheet"] in wb.sheetnames else wb.create_sheet(r["sheet"])
        n = max(ws.max_row, 4) + 1
        ws.cell(row=n, column=1, value=r["label"])
        rowmap.append([r["sheet"], r["id"], n, 1, "input"])
    wb.save(root / "m.xlsx")
    a = argparse.Namespace(workspace=root, workbook=root / "m.xlsx", model=None, values=root / "v.json", keywords="",
                           decisions=None, out=root / "inv.json", worklist=root / "wl.md", min_periods=2)
    _, code = inv.run(a)
    return json.loads((root / "inv.json").read_text()), code


SEG = ("Segment results (dollars in millions)", ["2025", "2024", "2023"])
K = lambda extra="", rows=(): html([(SEG[0], SEG[1], [["Aggregates revenue", "812.4", "790.1", "744.9"], *rows])], extra)


class Converter(unittest.TestCase):
    def text(self, page):
        with tempfile.TemporaryDirectory() as t:
            src, out = Path(t) / "a.htm", Path(t) / "a.txt"
            src.write_text(page, encoding="utf-8")
            with contextlib.redirect_stdout(io.StringIO()):
                fetch_free.text(str(src), str(out))
            return out.read_text(encoding="utf-8")

    def test_a_table_row_stays_on_one_line(self):
        page = K()
        rows = [ln for ln in self.text(page).splitlines() if "Aggregates revenue" in ln]
        self.assertEqual(len(rows), 1)
        self.assertEqual([c.strip() for c in rows[0].split("\t") if c.strip()], ["Aggregates revenue", "812.4", "790.1", "744.9"])
        self.assertTrue(any(kind == "table_row" for _, kind, _ in inv.units_of(self.text(page))))
        self.assertTrue(any(kind == "table_row" for _, kind, _ in inv.units_of(inv.html_to_text(page))))

    def test_blocks_outside_tables_still_break_lines(self):
        self.assertEqual([x for x in self.text("<div>One</div><div>Two</div>").splitlines() if x], ["One", "Two"])

    def test_wrapped_sentence_is_joined_and_pre_is_kept(self):
        self.assertIn("a long sentence", self.text("<p>a long\nsentence</p>"))
        self.assertIn("col1\ncol2", self.text("<pre>col1\ncol2</pre>"))


class Store(unittest.TestCase):
    def rows(self, page, periods=("FY2025",)):
        with tempfile.TemporaryDirectory() as t:
            root = workspace(t, {"d": (list(periods), page, {})})
            table_store.build(root)
            return [json.loads(x) for x in (root / "raw" / "tables" / "d.jsonl").read_text().splitlines()]

    def test_periods_come_from_the_headers(self):
        r = next(r for r in self.rows(K()) if r["label"] == "Aggregates revenue")
        self.assertEqual([(c["p"], c["v"]) for c in r["cells"]], [("FY2025", 812.4), ("FY2024", 790.1), ("FY2023", 744.9)])

    def test_change_from_last_year_is_not_dated_last_year(self):
        page = html([("Reserves by state (tons in thousands)", ["2025 total", "Change in Tonnage from 2024"], [["Alabama", "174,754", "(3,382)"]])])
        r = self.rows(page)[-1]
        self.assertEqual([c["p"] for c in r["cells"]], ["FY2025", None])

    def test_running_page_head_is_not_a_table_title(self):
        page = html([("Proven and probable reserves by state", ["2025"], [["Alabama", "174,754"]])]).replace(
            "<table>", "<p>Table of Contents</p><p>Part I</p><table>")
        self.assertEqual(self.rows(page)[-1]["title"], "Proven and probable reserves by state")

    def test_document_without_tables_blocks_until_the_plan_says_why(self):
        with tempfile.TemporaryDirectory() as t:
            root = workspace(t, {"pic": (["FY2025"], "<html><body><p>Slides are pictures.</p></body></html>", {})})
            self.assertEqual(table_store.build(root)["unreadable"], ["pic"])
            plan = json.loads((root / "raw" / "document_plan.json").read_text())
            plan["documents"][0]["image_pages"] = [2, 3]
            (root / "raw" / "document_plan.json").write_text(json.dumps(plan))
            self.assertEqual(table_store.build(root)["unreadable"], [])


class ByValue(unittest.TestCase):
    TEN_K = {"k25": (["FY2025"], K(rows=[["Interest paid, net", "95.1", "88.2", "71.3"], ["Zeta widgets", "417", "402", "388"]]), {})}

    def test_same_name_other_values_is_open_and_equal_values_match(self):
        with tempfile.TemporaryDirectory() as t:
            root = workspace(t, self.TEN_K)
            held = {"FY2025": 812.4, "FY2024": 790.1, "FY2023": 744.9}
            wrong = {"FY2025": 6512.0, "FY2024": 6310.0, "FY2023": 5987.0}
            r, _ = inventory(root, values([("Segments", "SEG", "agg", "Aggregates revenue", held)]))
            names = {x["phrase"] for x in r["candidates"] if x["status"] == "unresolved"}
            self.assertNotIn("Aggregates revenue", names)
            self.assertIn("Zeta widgets", names)                      # no driver word: listed all the same
            self.assertIn("Interest paid, net", names)
            r, code = inventory(root, values([("Income Statement", "IS", "rev", "Aggregates revenue", wrong)]))
            self.assertIn("Aggregates revenue", {x["phrase"] for x in r["candidates"] if x["status"] == "unresolved"})
            self.assertEqual((r["status"], code), ("blocked", 3))

    def test_held_elsewhere_needs_an_existing_home(self):
        with tempfile.TemporaryDirectory() as t:
            root = workspace(t, self.TEN_K)
            vals = values([("Segments", "SEG", "agg", "Aggregates revenue", {"FY2025": 812.4, "FY2024": 790.1, "FY2023": 744.9}),
                           ("Cash Flow", "CF", "int", "Interest cash", {"FY2025": 1.0})])
            r, _ = inventory(root, vals)
            key = next(x["key"] for x in r["candidates"] if x["phrase"] == "Interest paid, net")
            d = {"key": key, "decision": "excluded", "reason_code": "other_schedule", "note": "held by the cash flow supplement", "by": "x"}
            status = lambda res: next(x["status"] for x in res["candidates"] if x["key"] == key)
            r, _ = inventory(root, vals, [d])
            self.assertEqual((status(r), r["exclusions_without_home"]), ("unresolved", 1))
            r, _ = inventory(root, vals, [{**d, "home": ["Cash Flow:nowhere"]}])
            self.assertEqual(status(r), "unresolved")
            r, _ = inventory(root, vals, [{**d, "home": ["Cash Flow:int"]}])
            self.assertEqual(status(r), "excluded")

    def test_admission_exclusion_without_a_home_is_open(self):
        with tempfile.TemporaryDirectory() as t:
            root = workspace(t, self.TEN_K)
            vals = values([("Cash Flow", "CF", "int", "Interest cash", {"FY2025": 95.1})])
            adm = {"excluded": [{"caption": "Dividends per share", "reason_code": "financial_schedule", "source_keys": ["dps"]}]}
            r, _ = inventory(root, vals, [], adm)
            self.assertEqual(len(r["admission_without_home"]), 1)
            adm["excluded"][0]["homes"] = {"dps": "Cash Flow:int"}
            r, _ = inventory(root, vals, [], adm)
            self.assertEqual(r["admission_without_home"], [])

    def test_blank_cell_with_a_printed_number_is_listed(self):
        with tempfile.TemporaryDirectory() as t:
            root = workspace(t, self.TEN_K)
            r, _ = inventory(root, values([("Segments", "SEG", "z", "Zeta widgets", {"FY2025": 417, "FY2023": 388})]))
            self.assertEqual([(x["row"], x["period"]) for x in r["fillable_blanks"]], [("SEG:z", "FY2024")])

    def test_trailing_ratio_needs_its_own_row(self):
        docs = {}
        for i, (q, own, ttm) in enumerate((("1Q25", "10.63", "10.99"), ("2Q25", "11.88", "11.25"), ("3Q25", "11.70", "11.51"))):
            m = ("March 31", "June 30", "September 30")[i]
            docs["r" + q] = ([q], html([("Cash gross profit", ["Three Months Ended %s, 2025" % m, "Trailing-Twelve Months Ended %s, 2025" % m],
                                        [["Cash gross profit per ton", own, ttm]])]), {})
        with tempfile.TemporaryDirectory() as t:
            root = workspace(t, docs)
            row = ("Aggregates", "AGG", "cgp", "Cash gross profit per ton", {"1Q25": 10.63, "2Q25": 11.88, "3Q25": 11.70})
            r, _ = inventory(root, values([row]))
            self.assertEqual([x["partly"] for x in r["candidates"] if x["key"].startswith("P")], ["AGG:cgp holds the row; trailing not held"])
            own = ("Aggregates", "AGG", "cgp_ttm", "Cash gross profit per ton, trailing twelve months", {"1Q25": 10.99, "2Q25": 11.25, "3Q25": 11.51})
            r, _ = inventory(root, values([row, own]))
            self.assertEqual([x for x in r["candidates"] if x["key"].startswith("P")], [])

    def test_repeated_sentence_without_a_driver_word_is_found(self):
        docs = {"k%d" % (y % 100): (["FY%d" % y], K("At year-end the Company had %d hourly staff who belong to a union in its plants." % n), {})
                for y, n in ((2023, 361), (2024, 344), (2025, 329))}
        with tempfile.TemporaryDirectory() as t:
            root = workspace(t, docs)
            base = ("Segments", "SEG", "agg", "Aggregates revenue", {"FY2025": 812.4, "FY2024": 790.1, "FY2023": 744.9})
            r, _ = inventory(root, values([base]))
            found = [x for x in r["candidates"] if x["kind"] == "sentence"]
            self.assertEqual([(x["status"], x["periods"]) for x in found], [("unresolved", A)])
            r, _ = inventory(root, values([base, ("Segments", "SEG", "union", "Hourly staff in a union", {"FY2023": 361, "FY2024": 344, "FY2025": 329})]))
            self.assertEqual([x["status"] for x in r["candidates"] if x["kind"] == "sentence"], ["matched"])

    def test_one_table_key_decides_all_its_rows(self):
        with tempfile.TemporaryDirectory() as t:
            root = workspace(t, self.TEN_K)
            vals = values([("Segments", "SEG", "agg", "Aggregates revenue", {"FY2025": 812.4, "FY2024": 790.1, "FY2023": 744.9})])
            r, _ = inventory(root, vals)
            table = {x["table_key"] for x in r["candidates"] if x["status"] == "unresolved"}
            self.assertEqual(len(table), 1)
            key = table.pop()
            entry = {"key": key, "decision": "excluded", "reason_code": "not_core", "note": "a table of units the company sells once"}
            r, code = inventory(root, vals, [{**entry, "by": "x"}])          # an agent may not say "not core"
            self.assertEqual((r["unresolved"] > 0, r["status"], code), (True, "blocked", 3))
            r, code = inventory(root, vals, [{**entry, "by": "analyst", "answer": "Leave out the widget table"}])
            self.assertEqual(r["status"], "blocked")                         # and may not answer for the analyst
            (root / "raw" / "decisions.md").write_text("- Question: widgets?\n- Answer (verbatim): Leave out the widget table\n")
            r, code = inventory(root, vals, [{**entry, "by": "analyst", "answer": "Leave out the widget table"}])
            self.assertEqual((r["unresolved"], r["status"], code), (0, "pass", 0))
            self.assertIn("Zeta widgets", (root / "raw" / "exclusions_for_analyst.md").read_text())

    def test_worklist_shows_open_items_only(self):
        with tempfile.TemporaryDirectory() as t:
            root = workspace(t, self.TEN_K)
            inventory(root, values([("Segments", "SEG", "agg", "Aggregates revenue", {"FY2025": 812.4, "FY2024": 790.1, "FY2023": 744.9})]))
            text = (root / "wl.md").read_text()
            self.assertIn("Zeta widgets", text)
            self.assertNotIn("Aggregates revenue", text)


class Standard(unittest.TestCase):
    ITEMS = [i for i in json.loads(required_items.ITEMS.read_text())["items"] if i["id"] in ("interest_paid", "dividends_per_share", "backlog")]

    def run_items(self, vals, decisions=None):
        with tempfile.TemporaryDirectory() as t:
            page = lambda: K(rows=[["Cash paid for interest", "95.1", "88.2", "71.3"]])
            root = workspace(t, {"k25": (["FY2025"], page(), {}), "k24": (["FY2024"], page(), {})})
            if decisions:
                (root / "raw" / "candidate_decisions.json").write_text(json.dumps({"decisions": decisions}))
            table_store.build(root)
            r = required_items.run(root, vals, self.ITEMS)
            return r["status"], {i["id"]: i["state"] for i in r["items"]}

    def test_printed_and_absent_blocks_and_not_printed_does_not(self):
        other = values([("Income Statement", "IS", "rev", "Revenue", {"FY2025": 1.0})])
        self.assertEqual(self.run_items(other), ("blocked", {"interest_paid": "missing", "dividends_per_share": "not_printed", "backlog": "not_printed"}))
        held = values([("Cash Flow", "CF", "ip", "Cash paid for interest", {"FY2025": 95.1, "FY2024": 88.2, "FY2023": 71.3})])
        self.assertEqual(self.run_items(held)[1]["interest_paid"], "in_model")
        some = values([("Cash Flow", "CF", "ip", "Cash paid for interest", {"FY2025": 95.1})])
        self.assertEqual(self.run_items(some)[1]["interest_paid"], "partly")

    def test_decision_closes_an_item(self):
        other = values([("Income Statement", "IS", "x", "Net outflow to lenders", {"FY2025": 95.1})])
        ok = self.run_items(other, [{"key": "REQ:interest_paid", "decision": "in_model", "row": "Income Statement:x", "by": "h"}])
        self.assertEqual(ok[0], "pass")
        self.assertEqual(self.run_items(other, [{"key": "REQ:interest_paid", "decision": "excluded", "note": "short", "by": "h"}])[0], "blocked")

    def test_every_pattern_compiles(self):
        for i in json.loads(required_items.ITEMS.read_text())["items"]:
            for f in ("label", "printed", "sentence", "titles", "context"):
                required_items.rx(i.get(f))


class Blanks(unittest.TestCase):
    def build(self, t, rows, docs):
        root = workspace(t, docs)
        run = root / "outputs" / "R"
        run.mkdir(parents=True)
        model = {"company": {"name": "S", "ticker": "S", "currency": "USD", "units": "$m"},
                 "periods": {"annual": [{"label": a, "end": a} for a in A], "quarterly": [{"label": q, "end": q} for q in Q], "scrap_cols": 5},
                 "sheets": [{"name": "Segments", "short": "SEG", "kind": "statement", "blocks": [{"title": "SEGMENTS", "rows": rows}]}]}
        (run / "model.json").write_text(json.dumps(model))
        for script, args in (("build_workbook.py", ["model.json", "model.xlsx"]),
                             ("model_values.py", ["model.json", "model_values.json", "--workbook", "model.xlsx"])):
            r = subprocess.run([sys.executable, str(SKILL / "scripts" / script), *args], cwd=run, capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return auto_blanks.run(root, run)

    def test_year_to_date_cells_and_one_cadence(self):
        yearly = {"k%d" % (y % 100): (["FY%d" % y], html([("Workforce", [str(y), str(y - 1)], [["Hourly employees", str(n), str(n + 9)]])]), {})
                  for y, n in ((2024, 6100), (2025, 6150))}
        quarterly = {"q%d" % i: (["%dQ25" % i], html([("Segment results", ["Three Months Ended %s, 2025" % m], [["Aggregates revenue", "20%d.5" % i]])]), {})
                     for i, m in ((1, "March 31"), (2, "June 30"), (3, "September 30"))}
        rows = [{"id": "rev", "label": "Aggregates revenue", "type": "input", "values": {"FY2024": 800.5, "FY2025": 812.4, "1Q25": 201.5, "2Q25": 202.5, "3Q25": 203.5, "4Q25": 204.9}},
                {"id": "rev_ytd", "label": "Aggregates revenue, YTD as filed", "type": "input", "values": {"2Q25": 404.0, "3Q25": 607.5, "4Q25": 812.4}},
                {"id": "emp", "label": "Hourly employees", "type": "input", "values": {"FY2023": 6109, "FY2024": 6100, "FY2025": 6150}}]
        with tempfile.TemporaryDirectory() as t:
            reasons, pointers, counts, _ = self.build(t, rows, {**yearly, **quarterly})
            got = {(e["row_id"], e["reason"], tuple(e.get("periods") or [e.get("scope")])) for e in reasons["entries"]}
            self.assertIn(("rev_ytd", "in_other_row", ("1Q25",)), got)
            self.assertIn(("rev_ytd", "in_other_row", ("FY2025",)), got)
            self.assertIn(("emp", "cadence_not_disclosed", ("quarterly",)), got)
            self.assertNotIn("not_disclosed", counts)
        # one quarterly report names the measure: no reason, a place to read instead
        quarterly["q2"] = (["2Q25"], html([("Workforce", ["June 30, 2025"], [["Hourly employees", "6,133"]])]), {})
        with tempfile.TemporaryDirectory() as t:
            reasons, pointers, counts, _ = self.build(t, rows, {**yearly, **quarterly})
            self.assertFalse([e for e in reasons["entries"] if e["row_id"] == "emp"])
            self.assertIn(("emp", "2Q25"), {(p["row_id"], p["period"]) for p in pointers["places"]})


class Results(unittest.TestCase):
    def test_float_that_changed_in_its_last_bit_is_the_same_cell(self):
        self.assertTrue(workbook_check.same_content(0.056, 5.6 / 100))
        self.assertTrue(workbook_check.same_content(0.056000000000000001, 0.05600000000000001))
        self.assertFalse(workbook_check.same_content(0.0561, 0.056))
        self.assertFalse(workbook_check.same_content("5", 5))

    def test_result_page_names_every_check(self):
        import result_page
        with tempfile.TemporaryDirectory() as t:
            root, run = Path(t), Path(t) / "outputs" / "R"
            run.mkdir(parents=True)
            (root / "raw").mkdir()
            (root / "raw" / "open_questions.json").write_text(json.dumps({"questions": [{"by": "asm-1", "question": "Which row?", "status": "open"}]}))
            (run / "note_coverage.log").write_text("cells pending: 14\n")
            (run / "x.log").write_text("fine\n")
            checks = [{"script": "verify_model.py", "exit_code": 0, "state": "pass", "log": "x.log"},
                      {"script": "coverage_check.py", "exit_code": 3, "state": "blocked", "log": "note_coverage.log"}]
            got = result_page.write_result(root, run, {"status": "draft_blocked", "checks": checks})
            text = (run / "RESULT.md").read_text()
            self.assertEqual(got["checks_not_passing"], ["Every planned note line has a result"])
            self.assertIn("NOT passing: Every planned note line has a result", text)
            self.assertIn("cells pending: 14", text)
            self.assertIn("Which row?", text)

    def tool(self, *args):
        r = subprocess.run([sys.executable, str(SKILL / "tools" / "session_status.py"), *map(str, args)], capture_output=True, text=True)
        return r.returncode, r.stdout + r.stderr

    def test_save_needs_proof(self):
        with tempfile.TemporaryDirectory() as t:
            ws, out = Path(t) / "ws", Path(t) / "out"
            (ws / "raw").mkdir(parents=True)
            (ws / "raw" / "big.bin").write_bytes(os.urandom(300_000))
            code, msg = self.tool("saved", ws, "--zip", out / "none.zip", "--where", "/company")
            self.assertEqual(code, 1, msg)
            code, msg = self.tool("pack", ws, "--ticker", "T", "--wave", "--out", out, "--split-mb", "0.1")
            self.assertEqual(code, 0, msg)
            self.assertIn("Do NOT write the whole zip", msg)
            z = out / "T_checkpoint_latest.zip"
            files = sorted(out.glob("T_checkpoint_latest.zip.part*"))
            code, msg = self.tool("saved", ws, "--zip", z, "--where", "/company", "--written", "%s %d" % (files[0].name, files[0].stat().st_size))
            self.assertEqual(code, 1, msg)
            self.assertIn("SAVE NOT RECORDED", msg)
            proof = ", ".join("%s %d" % (f.name, f.stat().st_size) for f in files)
            code, msg = self.tool("saved", ws, "--zip", z, "--where", "/company", "--written", proof)
            self.assertEqual(code, 0, msg)

    def test_join_replaces_an_older_whole_zip(self):
        import shutil
        import zipfile
        with tempfile.TemporaryDirectory() as t:
            ws, out, d = Path(t) / "ws", Path(t) / "out", Path(t) / "company"
            (ws / "raw").mkdir(parents=True)
            (ws / "raw" / "big.bin").write_bytes(os.urandom(300_000))
            self.tool("pack", ws, "--ticker", "T", "--wave", "--out", out, "--split-mb", "0.1")
            d.mkdir()
            for f in out.glob("T_checkpoint_latest.zip.part*"):
                shutil.copy(f, d)
            with zipfile.ZipFile(d / "T_checkpoint_latest.zip", "w") as z:
                z.writestr("MANIFEST.json", json.dumps({"created_utc": "2020-01-01T00:00:00Z"}))
            code, msg = self.tool("join", d, "T_checkpoint_latest.zip")
            self.assertEqual(code, 0, msg)
            with zipfile.ZipFile(d / "T_checkpoint_latest.zip", "w") as z:
                z.writestr("MANIFEST.json", json.dumps({"created_utc": "2099-01-01T00:00:00Z"}))
            code, msg = self.tool("join", d, "T_checkpoint_latest.zip")
            self.assertEqual(code, 1, msg)


class Audit(unittest.TestCase):
    def test_sample_decides_the_full_audit(self):
        import audit_sample
        with tempfile.TemporaryDirectory() as t:
            d = Path(t)
            blanks = [{"key": "b%d" % i} for i in range(120)]
            vals = [{"key": "v%d" % i} for i in range(25)]
            (d / "sample_blanks.json").write_text(json.dumps({"population": 3000, "items": blanks}))
            (d / "sample_values.json").write_text(json.dumps({"population": 5000, "items": vals}))
            say = lambda found, wrong, n=120: (d / "verdicts_a.json").write_text(json.dumps({"verdicts": [
                {"key": "b%d" % i, "verdict": "value_found" if i < found else "blank_is_right"} for i in range(n)]
                + [{"key": "v%d" % i, "verdict": "wrong" if i < wrong else "right"} for i in range(25)]}))
            with contextlib.redirect_stdout(io.StringIO()):
                say(2, 0); self.assertEqual(audit_sample.result(d), 0)
                say(3, 0); self.assertEqual(audit_sample.result(d), 1)
                say(0, 1); self.assertEqual(audit_sample.result(d), 1)
                say(0, 0, 100); self.assertEqual(audit_sample.result(d), 3)

    def test_brief_names_the_tier_and_warns_on_whole_documents(self):
        import make_brief
        self.assertEqual(make_brief.job_of(argparse.Namespace(job=None, reference="research-and-verify.md"), "1E. Assembler"), "judgement")
        self.assertEqual(make_brief.job_of(argparse.Namespace(job="mechanical", reference="x"), "1E. Assembler"), "mechanical")
        many = "Read " + ", ".join("10k-fy20%d" % y for y in range(15, 24))
        self.assertIn("WARN", make_brief.slice_warning(many))
        self.assertEqual(make_brief.slice_warning(many + " tables t41 to t48"), "")


if __name__ == "__main__":
    unittest.main()
