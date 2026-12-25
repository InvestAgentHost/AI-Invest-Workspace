import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from openpyxl import load_workbook

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import build_workbook as bw  # noqa: E402
from doc_names import words as document_name  # noqa: E402


class ReaderWords(unittest.TestCase):
    def test_investor_day_takes_its_own_year(self):
        self.assertEqual(document_name("investor-day-2022"), "Investor Day 2022 presentation")
        self.assertEqual(document_name("investor-day-2025"), "Investor Day 2025 presentation")
        self.assertEqual(document_name("investor-day"), "Investor Day presentation")

    def test_cover_prints_the_section_title_as_on_its_sheet(self):
        change = {"old_basis_through": "FY2024", "old_basis_through_q": None, "old": "Old", "new": "New", "source": "10-K"}
        model = {"company": {"name": "Vulcan Materials Company", "currency": "USD"},
                 "periods": {"annual": [{"label": "FY2024", "end": "Dec-24"}, {"label": "FY2025", "end": "Dec-25"}],
                             "quarterly": []},
                 "sheets": [{"name": "Cover", "kind": "table", "table": [["Vulcan"]]},
                            {"name": "Income Statement", "short": "IS", "kind": "statement", "blocks": [
                                {"title": "SALES TO WALGREENS (MWI) AND ROIC", "rows": [
                                    {"id": "rev", "label": "Revenue", "type": "input",
                                     "values": {"FY2024": 1, "FY2025": 2}, "definition_changes": [change]}]}]}]}
        with tempfile.TemporaryDirectory() as d:
            Path(d, "m.json").write_text(json.dumps(model))
            r = subprocess.run([sys.executable, bw.__file__, d + "/m.json", d + "/m.xlsx"], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            wb = load_workbook(d + "/m.xlsx")
        title = "Sales to Walgreens (MWI) and ROIC"                 # names and acronyms keep their capitals
        self.assertIn("1. " + title, [c.value for c in wb["Income Statement"]["A"]])
        self.assertTrue(any(c.value and title in str(c.value) for row in wb["Cover"].iter_rows() for c in row))
        self.assertIn("Revenue", [c.value for c in wb["Definition Changes"]["B"]])


if __name__ == "__main__":
    unittest.main()
