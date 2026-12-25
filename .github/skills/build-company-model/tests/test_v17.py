"""v1.7: whole schedules are listed and decided before the sheets are designed (in is the default, "not core" is the
analyst's word); every chart picture is read twice and becomes a table; every kind of document is in the plan."""
import json
import struct
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_v15 import A, Q, SKILL, html, inventory, values, workspace  # noqa: E402
import document_types  # noqa: E402
import pictures  # noqa: E402
import row_fill  # noqa: E402
import schedules  # noqa: E402
import table_store  # noqa: E402

STATES = [("Alabama", 91.4, 88.2, 85.9), ("Georgia", 412.7, 405.3, 399.8), ("Texas", 731.6, 728.4, 700.2), ("Virginia", 266.1, 261.9, 258.3)]
SEG = ["East Group", "West Group", "Specialties"]
WIN = lambda p: p in A + Q  # noqa: E731


def ten_k(k, title="Form 10-K Page 3%d"):
    """The 10-K of year 2025-k: reserves by state under a running head, revenue and assets by segment."""
    years = ["2025", "2024", "2023"][k:k + 1]
    head = ["December 31, " + y for y in years]
    return html([(title % k if "%" in title else title, head, [[s, str(v[k])] for s, *v in STATES]),
                 ("The following table shows revenues by segment", head, [[s, "%d.%d" % (1100 + 37 * i - 11 * k, i + 1)] for i, s in enumerate(SEG)]),
                 ("Assets employed by segment are as follows", head, [[s, "%d.%d" % (5200 + 91 * i - 23 * k, i + 2)] for i, s in enumerate(SEG)])])


def docs(**extra):
    return {"k%d" % (25 - k): (["FY20%d" % (25 - k)], ten_k(k), {"filed": "20%d-02-10" % (26 - k), **extra}) for k in range(3)}


def listed(root):
    table_store.build(root)
    found = schedules.build(root, WIN)
    schedules.save(root, found, {})
    return {s["name"][:60]: s for s in found}


def decide(root, *decisions):
    (Path(root) / "raw" / "schedule_decisions.json").write_text(json.dumps({"decisions": list(decisions)}))


def model(root, rows):
    """A run folder with the values and a workbook that names the rows."""
    inventory(root, values(rows))
    v = Path(root) / "v.json"
    return str(v)


RESERVES = [("Reserves", "RES", s.lower(), s + " reserves", dict(zip(reversed(A), v))) for s, *v in STATES]
REVENUE = [("Segments", "SEG", "r%d" % i, s + " revenues", {"FY20%d" % (25 - k): float("%d.%d" % (1100 + 37 * i - 11 * k, i + 1)) for k in range(3)})
           for i, s in enumerate(SEG)]
ASSETS = [("Segments", "SEG", "a%d" % i, s + " assets", {"FY20%d" % (25 - k): float("%d.%d" % (5200 + 91 * i - 23 * k, i + 2)) for k in range(3)})
          for i, s in enumerate(SEG)]


class Schedules(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.TemporaryDirectory()
        self.addCleanup(self.t.cleanup)
        self.root = workspace(self.t.name, docs())
        self.s = listed(self.root)

    def test_tables_of_three_years_are_one_schedule_and_same_rows_under_other_titles_are_not(self):
        self.assertEqual(len(self.s), 3)
        reserves = next(s for n, s in self.s.items() if n.startswith("Rows: Alabama"))    # a page line is no title
        self.assertEqual((reserves["rows"], reserves["periods"], reserves["documents"]), (4, A, ["k25", "k24", "k23"]))
        self.assertEqual(sum("segment" in n.lower() for n in self.s), 2)
        text = (self.root / "raw" / "schedule_list.md").read_text()
        self.assertIn("3 schedules in two or more periods; 3 still need a decision", text)

    def test_every_schedule_needs_a_decision_and_a_sheet(self):
        r, code = schedules.check(self.root, "plan")
        self.assertEqual((code, r["undecided"]), (3, 3))
        keys = [s["key"] for s in self.s.values()]
        decide(self.root, {"schedules": keys, "decision": "in", "tier": "main", "by": "x"})
        self.assertEqual(schedules.check(self.root, "plan")[1], 1)                         # no sheet named
        decide(self.root, {"schedules": keys, "decision": "in", "sheet": "Segments", "tier": "main", "by": "x"})
        self.assertEqual(schedules.check(self.root, "plan")[1], 0)

    def test_an_agent_may_not_call_a_schedule_not_core_or_one_event(self):
        k = self.s["Rows: Alabama; Georgia; Texas; Virginia"]["key"]
        for code in ("not_core", "one_off"):
            decide(self.root, {"schedules": [k], "decision": "out", "reason_code": code, "note": "a long table nobody needs", "by": "agent"})
            r, _ = schedules.check(self.root, "plan")
            self.assertEqual((r["status"], len(r["not_allowed"])), ("fail", 1), code)
        word = {"schedules": [k], "decision": "out", "reason_code": "not_core", "by": "analyst", "answer": "No reserves by state please"}
        decide(self.root, word)
        self.assertEqual(schedules.check(self.root, "plan")[0]["status"], "fail")          # nobody asked him
        (self.root / "raw" / "decisions.md").write_text("- Answer (verbatim): No reserves by state please\n")
        r, _ = schedules.check(self.root, "plan")
        self.assertEqual((r["not_allowed"], r["left_out"], r["undecided"]), ([], 1, 2))

    def test_the_model_is_measured_against_what_the_documents_print(self):
        keys = [s["key"] for s in self.s.values()]
        decide(self.root, {"schedules": keys, "decision": "in", "sheet": "Segments", "tier": "main", "by": "x"})
        r, code = schedules.check(self.root, None, model(self.root, REVENUE + ASSETS))
        self.assertEqual((code, r["in_model"], r["missing"]), (3, 2, 1))
        self.assertIn("3. In the model: 2 complete, 0 partly, 1 missing", schedules.headline(r).replace("periods: ", ""))
        r, code = schedules.check(self.root, None, model(self.root, REVENUE + ASSETS + RESERVES))
        self.assertEqual((code, r["in_model"], r["missing"]), (0, 3, 0))

    def test_held_is_checked_by_value(self):
        k = self.s["Rows: Alabama; Georgia; Texas; Virginia"]["key"]
        rest = [s["key"] for s in self.s.values() if s["key"] != k]
        decide(self.root, {"schedules": rest, "decision": "in", "sheet": "Segments", "tier": "main", "by": "x"},
               {"schedules": [k], "decision": "out", "reason_code": "held", "home": ["Segments:r0"], "note": "it is on the segment sheet", "by": "x"})
        r, _ = schedules.check(self.root, None, model(self.root, REVENUE + ASSETS))
        self.assertEqual(r["status"], "fail")
        self.assertIn("the model holds 0 of its 4 rows", r["not_allowed"][0])

    def test_a_schedule_left_out_covers_its_rows_and_close_calls_are_listed(self):
        by = {("res" if "Alabama" in n else "rev" if "revenues" in n else "assets"): s["key"] for n, s in self.s.items()}
        (self.root / "raw" / "decisions.md").write_text("- Answer (verbatim): Skip the reserves\n")
        decide(self.root, {"schedules": [by["res"]], "decision": "out", "reason_code": "not_core", "by": "analyst", "answer": "Skip the reserves"},
               {"schedules": [by["rev"]], "decision": "in", "sheet": "Segments", "tier": "main", "by": "x"},
               {"schedules": [by["assets"]], "decision": "in", "sheet": "Other data", "tier": "supplement", "close_call": True, "by": "x"})
        r, code = inventory(self.root, values(REVENUE + ASSETS))
        self.assertEqual((r["status"], r["unresolved"]), ("pass", 0))
        text = (self.root / "raw" / "exclusions_for_analyst.md").read_text()
        self.assertIn("not_core: Skip the reserves", text)
        self.assertIn("Other data", text.split("Close calls")[1])

    def test_a_series_is_not_one_event(self):
        r, _ = inventory(self.root, values(REVENUE + ASSETS))
        keys = [c["key"] for c in r["candidates"] if c["status"] == "unresolved"]
        self.assertEqual(len(keys), 4)
        r, _ = inventory(self.root, values(REVENUE + ASSETS), [{"keys": keys, "decision": "excluded", "reason_code": "one_off", "by": "x",
                                                               "note": "reserves bought in one acquisition"}])
        self.assertEqual(r["unresolved"], 4)

    def test_choose_takes_a_whole_schedule(self):
        k = self.s["Rows: Alabama; Georgia; Texas; Virginia"]["key"]
        self.assertEqual(row_fill.main(["choose", str(self.root), "--id", "res", "--schedule", k]), 0)
        got = json.loads((self.root / "raw" / "row_choices" / "res.json").read_text())["lines"]
        self.assertEqual([x["caption"] for x in got], [s for s, *_ in STATES])

    def test_a_release_that_repeats_the_filing_needs_no_second_decision(self):
        page = html([("Appendix", ["December 31, 2025", "December 31, 2024", "December 31, 2023"],
                      [["Sales of the %s" % s] + ["%d.%d" % (1100 + 37 * i - 11 * k, i + 1) for k in range(3)] for i, s in enumerate(SEG)])])
        with tempfile.TemporaryDirectory() as t:
            big = html([("The following table shows revenues by segment", ["December 31, 2025", "December 31, 2024", "December 31, 2023"],
                         [[s] + ["%d.%d" % (1100 + 37 * i - 11 * k, i + 1) for k in range(3)] for i, s in enumerate(SEG)] +
                         [["Total segment revenues", "3,411.6", "3,378.6", "3,345.6"], ["Freight", "210.4", "209.1", "208.8"]])])
            root = workspace(t, {"k25": (["FY2025"], big, {}), "rel": (["FY2025"], page, {"category": "release"})})
            s = listed(root)
            twin = [x for x in s.values() if x["same_as"]]
            self.assertEqual(len(twin), 1)


def png(w, h, tail=b""):
    return b"\x89PNG\r\n\x1a\n" + b"\0\0\0\rIHDR" + struct.pack(">II", w, h) + tail


class Pictures(unittest.TestCase):
    PAGE = ("<html><body><img src='logo.png'><p>Text</p><img src='logo.png'><img src='logo.png'><p>2025 COST OF REVENUES BY COMPONENT</p>"
            "<img src='g1.jpg' width='400' height='300'><p>Our people</p><img src='g2.jpg' style='width:500px;height:300px'>"
            "<img src='dot.gif' width='10' height='10'><img src='late.png'></body></html>")
    LINE = {"picture": "k25#g1.jpg", "result": "numbers", "title": "2025 Cost of revenues by component", "scale": "",
            "rows": [{"label": "Labor", "cells": [{"period": "FY2025", "text": "26%"}]}, {"label": "Energy", "cells": [{"period": "FY2025", "text": "<1%"}]}]}

    def setUp(self):
        self.t = tempfile.TemporaryDirectory()
        self.addCleanup(self.t.cleanup)
        self.root = workspace(self.t.name, {"k25": (["FY2025"], self.PAGE, {"url": "https://www.sec.gov/x/k25.htm"})})
        pictures.write_list(self.root, pictures.find(self.root))
        self.asked = []

    def get(self, url, ua=None):
        self.asked.append(url)
        return png(60, 60) if url.endswith("late.png") else png(400, 300, url.encode())

    def states(self):
        return {p["name"]: p["state"] for p in pictures.read_list(self.root)["pictures"]}

    def say(self, reader, *lines):
        d = self.root / "raw" / "pictures" / "read"
        d.mkdir(parents=True, exist_ok=True)
        (d / (reader + "-01.jsonl")).write_text("".join(json.dumps(x) + "\n" for x in lines))

    def test_logos_and_icons_are_decoration_and_a_chart_in_a_filing_blocks_until_it_is_read(self):
        self.assertEqual(self.states(), {"logo.png": "decoration", "g1.jpg": "open", "g2.jpg": "open", "dot.gif": "decoration", "late.png": "open"})
        n, refused = pictures.fetch(self.root, self.get, 0)
        self.assertEqual((n, refused, self.states()["late.png"]), (3, {}, "decoration"))   # its real size is known only now
        self.assertEqual(self.asked[0], "https://www.sec.gov/x/g1.jpg")
        r = pictures.check(self.root)
        self.assertEqual((r["status"], r["open"]), ("blocked", 2))

    def test_two_readers_then_the_chart_is_a_table_the_model_must_hold(self):
        pictures.fetch(self.root, self.get, 0)
        photo = {"picture": "k25#g2.jpg", "result": "no_numbers", "shows": "people"}
        self.say("A", self.LINE, photo)
        self.assertIn("second reader", pictures.settled(self.root)[1]["k25#g1.jpg"])
        names, n = pictures.packets(self.root, "B")
        text = (self.root / "raw" / "pictures" / names[0]).read_text()
        self.assertEqual((n, "26" in text), (2, False))                                    # B never sees A's numbers
        self.say("B", self.LINE, photo)
        self.assertEqual(pictures.merge(self.root)[:2], (2, 1))
        self.assertEqual(pictures.check(self.root)["status"], "pass")
        rows = table_store.load(self.root, "k25")
        self.assertEqual([(r["label"], r["cells"][0]["v"], r["cells"][0].get("approx")) for r in rows], [("Labor", 26.0, None), ("Energy", 1.0, 1)])
        r, _ = inventory(self.root, values([("Segments", "SEG", "x", "Revenue", {"FY2025": 9.0})]))
        self.assertIn("Labor", [c["phrase"] for c in r["candidates"]])

    def test_a_difference_goes_to_a_third_reader_whose_line_is_final(self):
        pictures.fetch(self.root, self.get, 0)
        other = json.loads(json.dumps(self.LINE))
        other["rows"][0]["cells"][0]["text"] = "28%"
        self.say("S", {"picture": "k25#g2.jpg", "result": "no_numbers"})
        self.say("A", self.LINE)
        self.say("B", other)
        self.assertEqual(pictures.differing(self.root), {"k25#g1.jpg"})
        names, n = pictures.packets(self.root, "C")
        self.assertIn("28%", (self.root / "raw" / "pictures" / names[0]).read_text())
        self.say("C", other)
        pictures.merge(self.root)
        self.assertEqual(table_store.load(self.root, "k25")[0]["cells"][0]["s"], "28%")

    def test_a_site_that_refuses_is_recorded_and_not_asked_again(self):
        def no(url, ua=None):
            self.asked.append(url)
            raise RuntimeError("SITE REFUSED: www.sec.gov answered HTTP 403")
        _, refused = pictures.fetch(self.root, no, 0)
        self.assertEqual((len(self.asked), list(refused)), (1, ["www.sec.gov"]))
        self.assertEqual(pictures.check(self.root)["status"], "limited")

    def test_slides_kept_as_text_need_a_reason(self):
        f = self.root / "raw" / "cache" / "deck.txt"
        f.write_text("Revenue 12")
        p = self.root / "raw" / "document_plan.json"
        plan = json.loads(p.read_text())
        plan["documents"].append({"id": "deck-3q25", "category": "earnings presentation deck", "status": "reviewed", "periods": ["3Q25"],
                                  "url": "https://x.example/d", "parsed_path": "raw/cache/deck.txt"})
        p.write_text(json.dumps(plan))
        self.assertEqual(pictures.find(self.root)["blind"], ["deck-3q25"])
        plan["documents"][-1]["no_picture_reason"] = "every slide was read page by page in the browser"
        p.write_text(json.dumps(plan))
        self.assertEqual(pictures.find(self.root)["blind"], [])

    def test_numbers_as_charts_print_them(self):
        self.assertEqual([pictures.number(x)[:2] for x in ("26%", "<1%", "$1,205", "~400", "3.4M", "(2.5)", "35+")],
                         [(26.0, 0), (1.0, 0), (1205.0, 0), (400.0, 0), (3.4, 1), (-2.5, 1), (35.0, 0)])
        self.assertIsNone(pictures.number("n/a"))

    def test_a_number_two_readers_read_needs_no_feed(self):
        self.say("S", {"picture": "k25#g2.jpg", "result": "no_numbers"}, {"picture": "k25#late.png", "result": "no_numbers"})
        self.say("A", self.LINE); self.say("B", self.LINE)
        pictures.merge(self.root)
        t = table_store.load(self.root, "k25")[0]["t"]
        row_fill.main(["choose", str(self.root), "--id", "cost", "--doc", "k25", "--table", str(t)])
        row_fill.main(["run", str(self.root), "--annual-from", "2023", "--quarters-from", "2025"])
        got = [json.loads(x) for x in (self.root / "raw" / "candidates" / "rowfill-cost.jsonl").read_text().splitlines()]
        self.assertEqual([(r["value"], r["value_kind"], r["check"]["read_by"]) for r in got],
                         [(26.0, "exact", "two readers of the picture"), (1.0, "approximate", "two readers of the picture")])
        self.assertEqual(row_fill.verify(self.root), [])


class DocumentTypes(unittest.TestCase):
    def plan(self, *docs, **more):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        (Path(t.name) / "raw").mkdir()
        (Path(t.name) / "raw" / "filings.json").write_text(json.dumps({"filings": []}))
        (Path(t.name) / "raw" / "document_plan.json").write_text(json.dumps({"documents": [
            {"id": i, "category": c, "periods": p, "status": s, **x} for i, c, p, s, x in docs], **more}))
        return t.name

    FULL = [("k", "10-K annual report", ["FY2025", "FY2024", "4Q25"], "reviewed", {}), ("rel", "earnings release (8-K exhibit 99.1)", ["4Q25", "FY2025"], "reviewed", {}),
            ("c", "Earnings call transcript", ["4Q25"], "reviewed", {}), ("day", "Investor day presentation", ["1Q25"], "reviewed", {}),
            ("conf", "Presentation at the Example Industrials Conference", ["1Q25"], "reviewed", {}),
            ("std", "standing investor presentation", ["3Q25"], "reviewed", {})]
    DECK = ("d", "earnings presentation deck", ["4Q25"], "reviewed", {})

    def test_a_missing_deck_blocks_until_it_is_there_or_settled(self):
        r = document_types.check(self.plan(*self.FULL), ["FY2025"], ["4Q25"])
        self.assertEqual((r["status"], r["missing"]), ("blocked", {"deck": ["4Q25"]}))
        self.assertEqual(document_types.check(self.plan(*self.FULL, self.DECK), ["FY2025"], ["4Q25"])["status"], "pass")
        settled = {"type": "deck", "periods": ["FY2025"], "reason": "site_refused", "evidence": "company site refuses scripts; no SEC exhibit"}
        r = document_types.check(self.plan(*self.FULL, not_available=[settled]), ["FY2025"], ["4Q25"])
        self.assertEqual((r["status"], r["not_obtained"]), ("pass", {"deck, site_refused": ["4Q25"]}))
        r = document_types.check(self.plan(*self.FULL, not_available=[{**settled, "evidence": "no"}]), ["FY2025"], ["4Q25"])
        self.assertEqual(r["status"], "fail")

    def test_a_document_that_was_tried_is_told_not_missing(self):
        tried = ("d", "earnings presentation deck", ["4Q25"], "inaccessible", {"reason": "company site and SEC exhibits searched on 21 Dec"})
        r = document_types.check(self.plan(*self.FULL, tried), ["FY2025"], ["4Q25"])
        self.assertEqual((r["status"], r["not_obtained"]), ("pass", {"deck, not_found": ["4Q25"]}))

    def test_kinds(self):
        for text, want in (("Investor day: transcript", {"investor day"}), ("Earnings call transcript", {"call"}), ("8-K exhibit 99.1 release", {"release"}),
                           ("10-Q quarterly report", {"quarterly report"}), ("standing investor presentation", {"standing presentation"})):
            self.assertEqual(document_types.kinds_of({"id": "x", "category": text}), want, text)


if __name__ == "__main__":
    unittest.main()
