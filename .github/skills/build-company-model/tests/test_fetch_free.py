"""fetch_free.filings reads SEC's older submissions pages (stubbed network; no internet needed)."""
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import fetch_free as ff  # noqa: E402


class FilingsPagingTests(unittest.TestCase):
    def test_older_pages_are_read_and_duplicates_dropped(self):
        recent = {"form": ["10-Q", "8-K"], "filingDate": ["2026-07-30", "2026-07-29"], "reportDate": ["2026-06-30", ""],
                  "accessionNumber": ["0001-26-000002", "0001-26-000001"], "primaryDocument": ["q.htm", "k.htm"],
                  "items": ["", "2.02"]}
        older = {"form": ["10-K", "10-K", "8-K"], "filingDate": ["2016-02-20", "2014-02-20", "2026-07-29"],
                 "reportDate": ["2015-12-31", "2013-12-31", ""],
                 "accessionNumber": ["0001-16-000001", "0001-14-000001", "0001-26-000001"],
                 "primaryDocument": ["a.htm", "b.htm", "k.htm"]}
        skipped = {"form": ["10-K"], "filingDate": ["2008-02-20"], "reportDate": ["2007-12-31"],
                   "accessionNumber": ["0001-08-000001"], "primaryDocument": ["c.htm"]}
        pages = {"https://data.sec.gov/submissions/CIK0000000001.json":
                 {"name": "X", "fiscalYearEnd": "1231", "filings": {"recent": recent, "files": [
                     {"name": "CIK0000000001-submissions-001.json", "filingTo": "2016-12-31"},
                     {"name": "CIK0000000001-submissions-002.json", "filingTo": "2009-12-31"}]}},
                 "https://data.sec.gov/submissions/CIK0000000001-submissions-001.json": older,
                 "https://data.sec.gov/submissions/CIK0000000001-submissions-002.json": skipped}
        fetched = []

        def get(url, **_):
            fetched.append(url)
            return json.dumps(pages[url]).encode()

        real_get, real_sleep = ff.get, ff.time.sleep
        ff.get, ff.time.sleep = get, (lambda s: None)
        try:
            with tempfile.TemporaryDirectory() as d:
                out = Path(d) / "f.json"
                ff.filings("1", "2015-01-01", str(out))
                rows = json.loads(out.read_text())["filings"]
        finally:
            ff.get, ff.time.sleep = real_get, real_sleep
        self.assertEqual([r["form"] for r in rows], ["10-Q", "8-K", "10-K"])
        self.assertEqual(rows[1]["items"], "2.02")
        self.assertTrue(rows[2]["url"].endswith("/1/000116000001/a.htm"))
        self.assertNotIn("https://data.sec.gov/submissions/CIK0000000001-submissions-002.json", fetched)



class HonestUserAgentTests(unittest.TestCase):
    def test_no_browser_user_agent_anywhere(self):
        src = (Path(__file__).resolve().parents[1] / "scripts" / "fetch_free.py").read_text()
        self.assertNotIn("Mozilla", src)
        self.assertIn("fetch_free.py", ff.TOOL_UA)

    def test_page_sends_the_tool_name(self):
        seen = []
        orig = ff.get
        ff.get = lambda url, ua=None, **kw: (seen.append(ua), b"<html></html>")[1]
        try:
            with tempfile.TemporaryDirectory() as t:
                ff.page("https://example.com/ir", str(Path(t) / "p.html"))
        finally:
            ff.get = orig
        self.assertEqual(seen, [ff.TOOL_UA])

if __name__ == "__main__":
    unittest.main()
