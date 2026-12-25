#!/usr/bin/env python3
"""model_values.py export and the analysis_spec interface fields (v1.2)."""
import copy
import json
import math
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
SCRIPTS = HERE.parent / "scripts"
sys.path.insert(0, str(SCRIPTS))

import analysis_sheets as an  # noqa: E402
import model_values as mv  # noqa: E402

MODEL = json.loads((HERE / "fixtures" / "analysis_model.json").read_text())
SPEC = json.loads((HERE / "fixtures" / "analysis_spec.json").read_text())


class ModelValues(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        model, _ = an.apply(copy.deepcopy(MODEL), copy.deepcopy(SPEC))
        self.model_path = self.tmp / "model.json"
        self.model_path.write_text(json.dumps(model))
        self.spec_path = self.tmp / "analysis_spec.json"
        self.spec_path.write_text(json.dumps(SPEC))

    def run_cli(self):
        out = self.tmp / "model_values.json"
        r = subprocess.run([sys.executable, str(SCRIPTS / "model_values.py"), str(self.model_path), str(out),
                            "--spec", str(self.spec_path)], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return json.loads(out.read_text())

    def test_export_has_numbers_for_inputs_formulas_and_analysis_rows(self):
        d = self.run_cli()
        self.assertEqual(d["format"], mv.FORMAT)
        self.assertEqual(d["errors"], [])
        self.assertEqual(d["spec"], SPEC)
        rows = {r["token"]: r for r in d["rows"]}
        self.assertAlmostEqual(rows["IS:rev"]["values"]["FY2025"], 7700)
        self.assertAlmostEqual(rows["UE:ue_rev"]["values"]["FY2025"], 7700e6 / 2650e3)
        self.assertAlmostEqual(rows["ALG:alg_c_vol"]["values"]["FY2025"], math.log(2650 / 2300))
        self.assertEqual(rows["UE:ue_rev"].get("block_role"), "analysis")

    def test_not_meaningful_is_null_and_definition_change_is_carried(self):
        d = self.run_cli()
        rows = {r["token"]: r for r in d["rows"]}
        # cost growth across the FY2022 -> FY2023 definition change has no number
        self.assertIsNone(rows["CS:cs_is_cogs_product_g"]["values"]["FY2023"])
        self.assertTrue(rows["IS:cogs_product"].get("definition_changes"))
        self.assertTrue(rows["RM:rm_is_cogs_product"].get("definition_changes"),
                        "analysis rows inherit the definition change of the row they divide")

    def test_hashes_bind_the_files(self):
        d = self.run_cli()
        self.assertEqual(d["model_sha256"], mv.sha(self.model_path))
        self.assertEqual(d["spec_sha256"], mv.sha(self.spec_path))


class InterfaceFields(unittest.TestCase):
    def spec(self, **kw):
        s = copy.deepcopy(SPEC)
        s.update(kw)
        return s

    def test_valid_interface_fields_pass(self):
        an.validate(MODEL, self.spec(currency="USD", fiscal_year_end="12-31", sbc="IS:rnd",
                                     segments=[{"key": "all", "name": "Company", "revenue": "IS:rev",
                                                "operating_profit": "IS:ebit"}]))

    def test_wrong_interface_fields_are_refused(self):
        for kw, words in ((dict(currency="usd"), "currency"),
                          (dict(fiscal_year_end="13-01"), "fiscal_year_end"),
                          (dict(da="IS:not_a_row"), "da"),
                          (dict(buybacks=["CF:nope"]), "buybacks[0]"),
                          (dict(segments=[{"key": "a", "name": "A", "revenue": "IS:rev"},
                                          {"key": "a", "name": "B", "revenue": "IS:rev"}]), "twice")):
            with self.assertRaises(an.SpecError) as cm:
                an.validate(MODEL, self.spec(**kw))
            self.assertIn(words, str(cm.exception))


if __name__ == "__main__":
    unittest.main()
