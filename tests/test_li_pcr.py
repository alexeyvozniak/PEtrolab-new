import json
from pathlib import Path
import unittest

from petrolab.formula_service import list_formula_methods, review_import_formula
from petrolab.import_preview import ImportCommandError
from petrolab.li_pcr import LI_PCR_METHODS, calculate_li_pcr

EXAMPLES = json.loads(Path(__file__).with_name("li_pcr_workbook_examples.json").read_text(encoding="utf-8"))


class LiPCRTests(unittest.TestCase):
    def test_published_workbook_parity(self):
        for method in LI_PCR_METHODS:
            kind = method["pcr_model"]
            for case in EXAMPLES[kind]:
                with self.subTest(model=kind, row=case["row"]):
                    result = calculate_li_pcr(case["inputs"], method)
                    flat = {**result["site_occupancy_apfu"], **result["site_sum_apfu"], **result["indices"],
                            **result["iron_partition_apfu"]}
                    flat["Fe_total"] = sum(result["iron_partition_apfu"].values())
                    for key, expected in case["prediction"].items():
                        self.assertAlmostEqual(flat.get(key, 0), expected, places=8, msg=key)
                    for key, expected in zip(("Fe2O3", "FeO"), case["Fe_oxides"]):
                        self.assertAlmostEqual(result["estimated_oxides_wt_pct"][key], expected, places=8)

    def test_import_catalogue_and_provenance(self):
        methods = {m["method_id"]: m for m in list_formula_methods()}
        for method in LI_PCR_METHODS:
            inputs = EXAMPLES[method["pcr_model"]][0]["inputs"]
            def record(values):
                return {"preview_id": "test", "measurements": [
                    {"field": key, "unit": "wt.%", "qualifier": None, "value_status": "numeric",
                     "reported_fe_form": "FeOt" if key == "FeOt" else None, "source_cell": key,
                     "raw_token": str(value), "method": "EPMA", "measurement_set": "main"}
                    for key, value in values.items()
                ]}
            self.assertIn(method["method_id"], methods)
            output = review_import_formula(record(inputs), method["method_id"])
            self.assertEqual(output["method_definition"]["workbook_sha256"], method["workbook_sha256"])
            self.assertTrue(output["preview"]["estimated_anions_apfu"])
            self.assertEqual(output["preview"]["warnings"][0]["kind"], "model_estimate_not_measured")
            with self.assertRaises(ImportCommandError):
                review_import_formula(record({k: v for k, v in inputs.items() if k != "Cl"}), method["method_id"])

    def test_measured_positive_lithium_rejects_the_li_free_option(self):
        method = LI_PCR_METHODS[0]
        with self.assertRaises(ImportCommandError):
            calculate_li_pcr({**EXAMPLES[method["pcr_model"]][0]["inputs"], "Li2O": .2}, method)
