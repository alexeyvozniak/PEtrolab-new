"""Published and independently calculated benchmarks for the manual isotope age calculator."""
from copy import deepcopy
import unittest
from uuid import uuid4

from petrolab.ndjson_service import handle_request


class IsotopeAgeTests(unittest.TestCase):
    def call(self, operation, payload):
        return handle_request({"protocol_version": "1.0", "request_id": str(uuid4()),
                               "command": "isotope.age." + operation, "payload": payload})

    def params(self, system, daughter_field, daughter, parent_field, parent,
               age=375, model="iugs_iupac_2022_v1", reference=None):
        return dict(system=system, decay_model_id=model, chur_reference_id=reference,
                    age={"value": age, "unit": "Ma"}, closed_system_confirmed=True,
                    input_basis="present_day_atomic_ratios",
                    ratios={daughter_field: {"value": daughter, "unit": "ratio"},
                            parent_field: {"value": parent, "unit": "ratio"}})

    def test_published_alasino_table_4(self):
        # Alasino et al. (2017), Lithos 284–285, pp. 347–366, Table 4 row SB-10.
        # https://repositorio.usp.br/directbitstream/9b60d1be-2320-48c6-b0a7-dc41a7877432/2836061.pdf#page=8
        sr = self.params("Sr87", "87Sr/86Sr", 1.18144, "87Rb/86Sr", 86.19, 340, "legacy_1977_2017_v1")
        nd = self.params("Nd143", "143Nd/144Nd", .51250, "147Sm/144Nd", .160, 340,
                         "legacy_1977_2017_v1", "legacy_alasino_2017_v1")
        sr_result = self.call("calculate", sr)["result"]
        nd_result = self.call("calculate", nd)["result"]
        self.assertAlmostEqual(sr_result["results"]["87Sr/86Sr(i)"]["value"], .76431, places=5)
        self.assertAlmostEqual(nd_result["results"]["143Nd/144Nd(i)"]["value"], .51214, places=5)
        self.assertAlmostEqual(nd_result["results"]["εNd(t)"]["value"], -1.1, places=1)
        self.assertEqual(nd_result["input"], nd)
        self.assertEqual(nd_result["decay_model"]["lambda_per_year"], 6.54e-12)
        self.assertIn("uncertainty_not_propagated", nd_result["warnings"])

    def test_independent_decimal_benchmarks_all_five_systems(self):
        # Independent decimal evaluation of published decay constants (not the production function).
        rows = [
            ("Sr87", "87Sr/86Sr", .704000, "87Rb/86Sr", .100, .703474674981566714, "iugs_iupac_2022_v1"),
            ("Nd143", "143Nd/144Nd", .512900, "147Sm/144Nd", .150, .512532575731527518, "iugs_iupac_2022_v1"),
            ("Pb206", "206Pb/204Pb", 18.5, "238U/204Pb", 8.5, 17.9908742260318943, "iugs_iupac_2022_v1"),
            ("Pb207", "207Pb/204Pb", 15.6, "235U/204Pb", .0617, 15.5724356063620156, "legacy_1977_2017_v1"),
            ("Pb208", "208Pb/204Pb", 38.5, "232Th/204Pb", 37, 37.8071267680239814, "legacy_1977_2017_v1"),
        ]
        for model_system, df, d, pf, p, expected, model_id in rows:
            with self.subTest(system=model_system):
                reference = "bouvier_2008_v1" if model_system == "Nd143" else None
                params = self.params(model_system, df, d, pf, p, model=model_id, reference=reference)
                result = self.call("calculate", params)["result"]
                self.assertAlmostEqual(result["results"][df + "(i)"]["value"], expected, places=12)
                if reference:
                    self.assertAlmostEqual(result["chur_at_age"], .512149898955862624, places=12)
                    self.assertAlmostEqual(result["results"]["εNd(t)"]["value"], 7.47196819612911224, places=9)

    def test_when_present_day_ratio_is_reference_epsilon_zero_for_any_age(self):
        for age in (0, 375, 4567):
            params = self.params("Nd143", "143Nd/144Nd", .512630, "147Sm/144Nd", .1960, age,
                                 reference="bouvier_2008_v1")
            result = self.call("calculate", params)["result"]
            self.assertEqual(result["results"]["εNd(t)"]["value"], 0)

    def test_age_zero_parent_zero_and_explicit_models(self):
        for age, parent in ((0, 10), (375, 0)):
            params = self.params("Sr87", "87Sr/86Sr", .705, "87Rb/86Sr", parent, age)
            result = self.call("calculate", params)["result"]
            self.assertEqual(result["results"]["87Sr/86Sr(i)"]["value"], .705)
        model = self.call("methods.list", {})["result"]["decay_models"]["iugs_iupac_2022_v1"]
        self.assertNotIn("235U", model["constants_per_year"])
        self.assertNotIn("232Th", model["constants_per_year"])
        response = self.call("calculate", self.params("Pb207", "207Pb/204Pb", 15.7, "235U/204Pb", .075))
        self.assertEqual(response["error"]["code"], "INVALID_REQUEST")

    def test_rejects_missing_censored_wrong_basis_incompatible_unit_and_nonphysical_values(self):
        template = self.params("Sr87", "87Sr/86Sr", .705, "87Rb/86Sr", .15)
        cases = [
            {**template, "age": {"value": 375_000_000, "unit": "Ma"}},
            {**template, "age": {"value": 0.375, "unit": "Ga"}},
            {**template, "age": {"value": -1, "unit": "Ma"}},
            {**template, "age": {"value": float("inf"), "unit": "Ma"}},
            {**template, "age": {"value": False, "unit": "Ma"}},
            {**template, "input_basis": "initial_ratio"},
            {**template, "decay_model_id": None},
            {**template, "closed_system_confirmed": False},
            {**template, "chur_reference_id": "bouvier_2008_v1"},
        ]
        for parent in ({"value": "<0.01", "unit": "ratio"}, {"value": None, "unit": "ratio"},
                       {"value": 0.1, "unit": "ppm"}, {"value": -0.1, "unit": "ratio"},
                       {"value": float("nan"), "unit": "ratio"}, {"value": 10**400, "unit": "ratio"}):
            case = deepcopy(template)
            case["ratios"]["87Rb/86Sr"] = parent
            cases.append(case)
        wrong_parent = deepcopy(template)
        wrong_parent["ratios"]["Rb/Sr"] = wrong_parent["ratios"].pop("87Rb/86Sr")
        cases.append(wrong_parent)
        missing_parent = deepcopy(template)
        missing_parent["ratios"].pop("87Rb/86Sr")
        cases.append(missing_parent)
        for case in cases:
            self.assertEqual(self.call("calculate", case)["error"]["code"], "INVALID_REQUEST")
        impossible = self.params("Sr87", "87Sr/86Sr", .705, "87Rb/86Sr", 500)
        self.assertEqual(self.call("calculate", impossible)["error"]["code"], "ISOTOPE_OUTSIDE_MODEL")
