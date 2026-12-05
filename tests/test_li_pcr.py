import json
from pathlib import Path
import unittest

from petrolab.formula_service import list_formula_methods, review_import_formula
from petrolab.import_preview import ImportCommandError, _qualifier, value_status
from petrolab.li_pcr import LI_PCR_DETECTION_LIMIT_METHODS, LI_PCR_METHODS, calculate_li_pcr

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


    def test_explicit_censoring_variant_for_each_model(self):
        for strict, tolerant in zip(LI_PCR_METHODS, LI_PCR_DETECTION_LIMIT_METHODS, strict=True):
            original = EXAMPLES[strict["pcr_model"]][0]["inputs"]
            def record(overrides):
                result = []
                for i, (field, value) in enumerate({**original, **overrides}.items()):
                    token = str(value) if value is not None else None
                    qualifier, limit = _qualifier(token)
                    result.append({"field": field, "unit": "wt.%", "qualifier": qualifier,
                                   "value_status": value_status(token), "detection_limit": limit,
                                   "reported_fe_form": "FeOt" if field == "FeOt" else None,
                                   "source_cell": str(i), "raw_token": token, "method": "EPMA", "measurement_set": "main"})
                return {"preview_id": "test", "measurements": result}

            with self.subTest(model=strict["pcr_model"]):
                strict_id, tolerant_id = strict["method_id"], tolerant["method_id"]
                self.assertIn(tolerant_id, {m["method_id"] for m in list_formula_methods()})
                raw = record({"Cr2O3": "B.D.L.", "Cl": "≤0,02", "F": "< LOD"})
                with self.assertRaises(ImportCommandError):
                    review_import_formula(raw, strict_id)
                result = review_import_formula(raw, tolerant_id)
                expected = review_import_formula(record({"Cr2O3": 0, "Cl": .01, "F": 0}), strict_id)
                self.assertEqual(result["preview"]["site_occupancy_apfu"], expected["preview"]["site_occupancy_apfu"])
                substitutions = {w["field"]: w for w in result["preview"]["warnings"]
                                 if w["kind"] == "below_detection_substitution"}
                self.assertEqual(set(substitutions), {"Cr2O3", "Cl", "F"})
                self.assertEqual(substitutions["Cl"], {"kind": "below_detection_substitution", "field": "Cl",
                    "raw_token": "≤0,02", "detection_limit": .02, "effective_value": .01, "rule": "half_limit"})
                self.assertNotEqual(result["confirmation_fingerprint"], expected["confirmation_fingerprint"])
                for token in ("ND", "trace", None, "<1e999", "<1e-999", "<0", "<101", ">0.02"):
                    with self.subTest(token=token), self.assertRaises(ImportCommandError):
                        review_import_formula(record({"Cl": token}), tolerant_id)
                fields = ["SiO2", "Al2O3", "MgO", "FeOt"]
                if tolerant["pcr_model"] == "amphibole_li_bearing":
                    fields.append("Li2O")
                for field in fields:
                    with self.subTest(field=field), self.assertRaises(ImportCommandError):
                        review_import_formula(record({field: "bdl"}), tolerant_id)

                mixed = record({"Cl": "bdl"})
                next(r for r in mixed["measurements"] if r["field"] == "Cl")["measurement_set"] = "other"
                with self.assertRaises(ImportCommandError) as caught:
                    review_import_formula(mixed, tolerant_id)
                self.assertEqual(caught.exception.code, "FORMULA_MIXED_INPUT")
