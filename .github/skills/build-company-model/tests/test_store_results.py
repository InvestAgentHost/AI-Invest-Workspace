import shutil
import sys
import tempfile
import unittest
from pathlib import Path

from openpyxl import Workbook, load_workbook

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import store_results as sr  # noqa: E402


@unittest.skipUnless(shutil.which("soffice"), "needs LibreOffice")
class StoreResults(unittest.TestCase):
    def test_results_stand_beside_unchanged_formulas(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "m.xlsx"
            wb = Workbook()
            ws = wb.active
            ws["A1"], ws["A2"], ws["B1"], ws["B2"] = 2, 3, "=A1+A2", '=IF(A1>1,"all & more","")'
            ws["C1"], ws["B1"].number_format = '=IF(A1>9,1,"")', "0.00"
            other = wb.create_sheet("Second & last")
            other["A1"] = "=Sheet!B1*2"
            wb.save(p)
            self.assertEqual(sr.main([str(p)]), 0)
            f, v = load_workbook(p), load_workbook(p, data_only=True)
            self.assertEqual(f["Sheet"]["B1"].value, "=A1+A2")
            self.assertEqual(f["Sheet"]["B1"].number_format, "0.00")
            self.assertEqual(v["Sheet"]["B1"].value, 5)
            self.assertEqual(v["Sheet"]["B2"].value, "all & more")
            self.assertIn(v["Sheet"]["C1"].value, (None, ""))
            self.assertEqual(v["Second & last"]["A1"].value, 10)


if __name__ == "__main__":
    unittest.main()
