"""Exercise provenance and quantitative anchors for below-detection formula variants."""
import unittest

from petrolab.formula_service import list_formula_methods, review_import_formula
from petrolab.import_preview import ImportCommandError, _qualifier, value_status


def record(fields):
    measurements = []
    for field, value in fields.items():
        raw = str(value) if value is not None else None
        qualifier, limit = _qualifier(raw)
        measurements.append(dict(field=field, unit="wt.%", method="EPMA", measurement_set="main",
            raw_token=raw, source_cell=field, qualifier=qualifier, value_status=value_status(raw),
            detection_limit=limit, reported_fe_form=field if field in {"FeO", "Fe2O3", "FeOt"} else None))
    return {"preview_id": "test", "measurements": measurements}


class FormulaDetectionLimitTests(unittest.TestCase):
    def test_variant_exists_for_every_method_and_retains_basis(self):
        methods = {m["method_id"]: m for m in list_formula_methods()}
        base_methods = [m for m in methods.values() if not m.get("detection_limit_policy")]
        self.assertEqual(len(methods), 2 * len(base_methods))
        for base in base_methods:
            with self.subTest(method=base["method_id"]):
                variant = methods[base["method_id"] + ".bdl"]
                for key in ("components", "required_components", "oxygen_basis", "cation_basis", "references"):
                    self.assertEqual(base[key], variant[key])
                self.assertTrue(variant["detection_limit_policy"]["eligible_components"])

    def test_variant_uses_half_limit_and_keeps_raw_value(self):
        fixtures = {
            "formula.olivine.4o": ({"SiO2": 42, "MgO": 56, "FeO": 1}, "NiO"),
            "formula.spinel.4o": ({"MgO": 28, "Al2O3": 70}, "Cr2O3"),
            "formula.garnet.12o.droop": ({"SiO2": 38, "FeOt": 17, "Al2O3": 22, "CaO": 23}, "MnO"),
            "formula.baddeleyite.2o": ({"ZrO2": 98}, "HfO2"),
            "formula.barite.4o": ({"BaO": 65, "SO3": 34}, "SrO"),
            "formula.mica.22oeq": ({"SiO2": 39, "Al2O3": 18, "K2O": 10, "MgO": 26}, "Cl"),
            "formula.monazite.4o": ({"P2O5": 30, "Ce2O3": 55}, "La2O3"),
        }
        for method, (values, censored) in fixtures.items():
            with self.subTest(method=method):
                result = review_import_formula(record({**values, censored: "<0,04"}), method + ".bdl")
                numeric = review_import_formula(record({**values, censored: .02}), method)
                self.assertEqual(result["preview"]["apfu"], numeric["preview"]["apfu"])
                preserved = next(r for r in result["measurements"] if r["field"] == censored)
                self.assertEqual((preserved["raw_token"], preserved["detection_limit"], preserved["effective_value"]),
                                 ("<0,04", .04, .02))
                self.assertIn(preserved["calculation_assumption"], result["preview"]["warnings"])

    def test_olivine_allows_censored_iron_but_needs_measured_iron_or_magnesium(self):
        method = "formula.olivine.4o.bdl"
        accepted = review_import_formula(record({"SiO2": 42, "MgO": 57, "FeO": "bdl"}), method)
        self.assertEqual(accepted["preview"]["divalent_component_mol_percent"]["Fo"], 100)
        for iron in (None, "ND"):
            with self.assertRaises(ImportCommandError):
                review_import_formula(record({"SiO2": 42, "MgO": 57, "FeO": iron}), method)
        with self.assertRaises(ImportCommandError) as caught:
            review_import_formula(record({"SiO2": 42, "MgO": "<0.02", "FeO": "<0.02"}), method)
        self.assertEqual(caught.exception.details["quantitative_component_group"], ["MgO", "FeO"])

    def test_substitution_never_supplies_group_or_replaces_required_quantitative_input(self):
        cases = [
            ("formula.spinel.4o", {"MgO": 28, "Al2O3": "<0.05", "Cr2O3": "bdl"}),
            ("formula.feldspar.8o", {"SiO2": 50, "Al2O3": 30, "CaO": "<0.05"}),
            ("formula.barite.4o", {"BaO": "bdl", "SO3": 34, "SrO": 1}),
            ("formula.garnet.12o.grew_mco4", {"SiO2": 26, "TiO2": 17, "CaO": 31, "FeO": 3, "Fe2O3": "<0.1"}),
            ("formula.epidote.12_5oeq", {"SiO2": 38, "Al2O3": 20, "CaO": 23, "FeOt": "bdl"}),
        ]
        for method, values in cases:
            with self.subTest(method=method), self.assertRaises(ImportCommandError):
                review_import_formula(record(values), method + ".bdl")
