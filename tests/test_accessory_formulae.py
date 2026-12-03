import unittest

from petrolab.formula_service import list_formula_methods, review_import_formula
from petrolab.import_preview import ImportCommandError
from petrolab.mineral_formulae import (
    ANALCIME, BADDELEYITE, BARITE, EPIDOTE, MONAZITE, XENOTIME, calculate_mineral_formula,
)


class AccessoryFormulaTests(unittest.TestCase):
    def test_published_compositions(self):
        cases = [
            # Podlesí Tables 2 and 3, first column. Published APFU rounded to 0.001.
            (MONAZITE, dict(P2O5=30.07, SiO2=.48, ThO2=15.79, UO2=3.89, Y2O3=3.47,
                            La2O3=6.41, Ce2O3=18.78, Pr2O3=2.31, Nd2O3=8.31, Sm2O3=2.78,
                            Gd2O3=2.33, Tb2O3=.38, Dy2O3=1.08, Ho2O3=.07, Er2O3=.26,
                            Yb2O3=0, CaO=3.78, PbO=.36), dict(P=.984, Ce=.266, Th=.139, Ca=.156), .001),
            (XENOTIME, dict(P2O5=34.63, SiO2=.50, ThO2=.39, UO2=4.87, Y2O3=40.66,
                            Ce2O3=.12, Pr2O3=.04, Nd2O3=.30, Sm2O3=.42, Gd2O3=3.77,
                            Tb2O3=.98, Dy2O3=6.58, Ho2O3=.80, Er2O3=2.20, Tm2O3=.31,
                            Yb2O3=1.82, Lu2O3=.33, CaO=.96, PbO=.13), dict(P=.988, Y=.729, Dy=.071), .001),
            # Jirásek et al., Table 2, first locality.
            (BARITE, dict(BaO=65.26, SO3=33.75, SrO=.04, CaO=0, ZnO=.04, FeO=.03, SiO2=.07),
             dict(Ba=1.005, S=.995), .002),
            # DiMeo, Table 3, RDS-10-26; published cations on 96 O divided by 16.
            (ANALCIME, dict(SiO2=57.89, Al2O3=23.15, FeO=.44, CaO=.20, Na2O=12.34,
                            K2O=.44, SrO=0, BaO=.01),
             dict(Si=32.782/16, Al=15.449/16, Na=13.547/16), .002),
        ]
        for method, oxides, expected, tolerance in cases:
            with self.subTest(method=method["method_id"]):
                result = calculate_mineral_formula(oxides, method)
                for key, value in expected.items():
                    self.assertAlmostEqual(result["apfu"][key], value, delta=tolerance)
                self.assertEqual(result["warnings"], [])

    def test_independent_stoichiometric_endmembers(self):
        baddeleyite = calculate_mineral_formula({"ZrO2": 100}, BADDELEYITE)
        self.assertAlmostEqual(baddeleyite["apfu"]["Zr"], 1.)
        # Ca2Al2Fe3+Si3O12(OH): hand-derived dry oxide masses, using a factor of 5.
        epidote = calculate_mineral_formula(dict(CaO=22.4308, Al2O3=20.3922,
                                                 Fe2O3=15.9687, SiO2=36.0498), EPIDOTE)
        for key, value in {"Ca": 2, "Al": 2, "Fe3+": 1, "Si": 3}.items():
            self.assertAlmostEqual(epidote["apfu"][key], value, places=4)
        self.assertNotIn("estimated_anions_apfu", epidote)

    def test_catalogue_and_iron_guard_on_both_paths(self):
        methods = {method["method_id"] for method in list_formula_methods()}
        for method in (ANALCIME, BADDELEYITE, BARITE, EPIDOTE, MONAZITE, XENOTIME):
            self.assertIn(method["method_id"], methods)
        oxides = dict(CaO=22., Al2O3=20., SiO2=36., FeOt=15.)
        with self.assertRaises(ImportCommandError) as error:
            calculate_mineral_formula(oxides, EPIDOTE)
        self.assertEqual(error.exception.code, "FORMULA_UNRESOLVED_IRON")
        record = {"measurements": [
            {"field": oxide, "unit": "wt.%", "reported_fe_form": oxide,
             "raw_token": str(value), "qualifier": None, "value_status": "numeric", "method": "EPMA", "measurement_set": "main"}
            for oxide, value in oxides.items()
        ]}
        with self.assertRaises(ImportCommandError) as error:
            review_import_formula(record, EPIDOTE["method_id"])
        self.assertEqual(error.exception.code, "FORMULA_UNRESOLVED_IRON")
