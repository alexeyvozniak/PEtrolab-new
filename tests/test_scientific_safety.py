"""Independent stoichiometric and input-provenance regression gates."""
from contextlib import closing
import csv
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from uuid import uuid4

from petrolab.desktop_workflow import list_project_analyses, suggest_import_recipe
from petrolab.formula_service import review_import_formula, _OXIDE_METHODS
from petrolab.import_apply import apply_import_plan, open_project
from petrolab.import_preview import ImportCommandError, value_status
from petrolab.mineral_formulae import FELDSPAR, MICA_11, MICA_22, calculate_mineral_formula
from petrolab.ndjson_service import handle_request
from petrolab.publication import prepare_publication

# Representative mica with a non-negligible Fe component, all numbers wt.%.
MICA = dict(SiO2=44, Al2O3=12.5, MgO=27, K2O=10.5, TiO2=2, F=0, Cl=0)
# 0.5 KAlSi3O8 + 0.5 BaAl2Si2O8 = K0.5Ba0.5Al1.5Si2.5O8.
# Independently computed from 0.25 K2O, 0.5 BaO, 0.75 Al2O3, 2.5 SiO2,
# using rounded molar masses 94.196, 153.326, 101.961, 60.084 g/mol.
MIX = dict(SiO2=45.950851, Al2O3=23.393223, K2O=7.203892, BaO=23.452034, CaO=0, Na2O=0)
# Independently computed BaAl2Si2O8 from 1 BaO + 1 Al2O3 + 2 SiO2.
CELSIAN = dict(SiO2=32.005966, Al2O3=27.156650, BaO=40.837384, K2O=0, CaO=0, Na2O=0)


class ScientificSafetyTests(unittest.TestCase):
    def record(self, values):
        return {"preview_id": "sample", "measurements": [
            {"field": key, "unit": "wt.%", "raw_token": str(value), "value_status": value_status(str(value)),
             "qualifier": "below_detection_limit" if str(value).startswith("<") else None,
             "method": "EPMA", "measurement_set": "main", "source_cell": f"{number}:2",
             "reported_fe_form": key if key in {"FeOt", "Fe2O3t", "FeO", "Fe2O3"} else None}
            for number, (key, value) in enumerate(values.items(), 1)
        ]}

    def test_import_never_silently_excludes_total_iron(self):
        for method in (MICA_11, MICA_22):
            for iron in ("FeOt", "Fe2O3t"):
                for value in (4, "<0.01", "nd"):
                    with self.subTest(method=method["method_id"], iron=iron, value=value):
                        with self.assertRaises(ImportCommandError) as error:
                            review_import_formula(self.record({**MICA, iron: value}), method["method_id"])
                        self.assertEqual(error.exception.code, "FORMULA_UNRESOLVED_IRON")
            for value in (0, ""):
                review_import_formula(self.record({**MICA, "FeOt": value}), method["method_id"])
            split = review_import_formula(self.record({**MICA, "FeOt": 4, "FeO": 3.1, "Fe2O3": 1}),
                                          method["method_id"])
            self.assertIn("Fe2+", split["preview"]["apfu"])
            self.assertIn("Fe3+", split["preview"]["apfu"])
            self.assertEqual(split["excluded_measurements"][0]["field"], "FeOt")
        record = self.record({**MICA, "FeOt": 4})
        record["measurements"][-1]["measurement_set"] = "other"
        self.assertIn("apfu", review_import_formula(record, MICA_11["method_id"])["preview"])
        record = self.record({**MICA, "FeO": 4})
        record["measurements"][-1]["reported_fe_form"] = "unresolved"
        with self.assertRaises(ImportCommandError) as error:
            review_import_formula(record, MICA_11["method_id"])
        self.assertEqual(error.exception.code, "FORMULA_UNRESOLVED_IRON")

    def test_split_iron_must_close_with_excluded_total_in_reported_units(self):
        for total, feo, ferric in ((4, 0, 0), (4, 4, 2), (0, 0, 3)):
            case = self.record({**MICA, "FeOt": total, "FeO": feo, "Fe2O3": ferric})
            with self.assertRaises(ImportCommandError) as error:
                review_import_formula(case, MICA_11["method_id"])
            self.assertEqual(error.exception.code, "FORMULA_UNRESOLVED_IRON")
            self.assertIn("split_as_FeO_wt_pct", error.exception.details)
        # 2 M(FeO)/M(Fe2O3) ≈ 0.8998, so total 4% Fe2O3-equivalent
        # agrees with 2.6994% FeO and 1% Fe2O3, not 4% FeO.
        valid = self.record({**MICA, "Fe2O3t": 4, "FeO": 2.6994, "Fe2O3": 1})
        review_import_formula(valid, MICA_11["method_id"])
        invalid = self.record({**MICA, "Fe2O3t": 4, "FeO": 3, "Fe2O3": 1})
        with self.assertRaises(ImportCommandError):
            review_import_formula(invalid, MICA_11["method_id"])
        for canonical, reported in (("FeO", "FeOt"), ("Fe2O3", "Fe2O3t"), ("custom", "FeOt")):
            record = self.record({**MICA, canonical: 4})
            record["measurements"][-1]["reported_fe_form"] = reported
            with self.subTest(field=canonical, reported=reported), self.assertRaises(ImportCommandError):
                review_import_formula(record, MICA_11["method_id"])

    def test_historical_wrong_iron_mapping_is_not_reused(self):
        for canonical, source_header in (("FeO", "FeO* (wt.%)"), ("FeO", "FeO(t) (wt.%)"),
                                         ("Fe2O3", "Fe2O3* (wt.%)"), ("Fe2O3", "Fe2O3(T) (wt.%)")):
            record = self.record({**MICA, canonical: 4})
            record["measurements"][-1]["source_header"] = source_header
            with self.subTest(header=source_header), self.assertRaises(ImportCommandError) as error:
                review_import_formula(record, MICA_11["method_id"])
            self.assertIn("переимпортируйте", error.exception.message)

    def test_database_rejects_legacy_iron_header_even_when_omitted(self):
        # Loaded by the pre-fix importer, which reported FeO* as canonical FeO.
        with TemporaryDirectory() as folder:
            root = Path(folder)
            database, source = root / "project.sqlite", root / "old.csv"
            fields = {**MICA, "FeO": 4}
            with source.open("w", newline="", encoding="utf-8") as file:
                writer = csv.writer(file)
                writer.writerow(["Analysis", *[f"{name} (wt.%)" for name in fields]])
                writer.writerow(["M1", *fields.values()])
            apply_import_plan(database, source, suggest_import_recipe(source)["recipe"])
            with closing(open_project(database)) as conn, conn:
                # Model the existing bad metadata without changing the source value.
                conn.execute("UPDATE measurement SET source_column_name='FeO* (wt.%)' WHERE canonical_field='FeO'")
            row, = list_project_analyses(database)["analyses"]
            for omit in (False, True):
                payload = dict(project_database_path=str(database), method_id=MICA_11["method_id"], analysis_id=row["analysis_id"],
                               measurement_ids=[m["measurement_id"] for m in row["measurement_list"] if not omit or m["field"] != "FeO"])
                result = handle_request({"request_id": str(uuid4()), "protocol_version": "1.0", "command": "formula.review", "payload": payload})
                self.assertEqual(result["error"]["code"], "FORMULA_UNRESOLVED_IRON")
                self.assertIn("переимпортируйте", result["error"]["message"])

    def test_formula_persists_consistency_context_and_blocks_conflicting_row(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            database, source = root / "project.sqlite", root / "split-iron.csv"
            fields = {**MICA, "FeOt": 4, "FeO": 3.1, "Fe2O3": 1}
            with source.open("w", newline="", encoding="utf-8") as stream:
                writer = csv.writer(stream)
                writer.writerow(["Analysis", *[f"{name} (wt.%)" for name in fields]])
                writer.writerow(["consistent", *fields.values()])
                writer.writerow(["contradictory", *{**fields, "FeO": 0, "Fe2O3": 0}.values()])
            apply_import_plan(database, source, suggest_import_recipe(source)["recipe"])
            rows = list_project_analyses(database)["analyses"]
            def call(command, **payload):
                return handle_request({"request_id": str(uuid4()), "protocol_version": "1.0", "command": command,
                                       "payload": {"project_database_path": str(database), **payload}})
            method_id = MICA_11["method_id"]
            for row in rows:
                payload = dict(method_id=method_id, analysis_id=row["analysis_id"],
                               measurement_ids=[m["measurement_id"] for m in row["measurement_list"] if m["field"] != "FeOt"])
                review = call("formula.review", **payload)
                if "result" not in review:
                    self.assertEqual(review["error"]["code"], "FORMULA_UNRESOLVED_IRON")
                    continue
                context, = review["result"]["iron_context"]
                self.assertEqual(context["decision"], "consistent_total_not_counted_twice")
                self.assertEqual(context["source_raw_token"], "4")
                self.assertEqual(context["field"], "FeOt")
                fingerprints = {key: review["result"][key] for key in ("input_fingerprint", "method_definition_fingerprint")}
                saved = call("formula.run", **payload, **fingerprints)["result"]
                self.assertEqual(saved["iron_context"], [context])
                self.assertEqual(call("formula.run.open", run_id=saved["id"])["result"]["status"], "current")
            with closing(open_project(database)) as conn:
                self.assertEqual(conn.execute("SELECT COUNT(*) FROM calculation_run").fetchone()[0], 1)

    def test_feldspar_projections_are_independently_closed(self):
        result = calculate_mineral_formula(MIX, FELDSPAR)
        self.assertAlmostEqual(result["apfu"]["K"], 0.5, delta=0.00002)
        self.assertAlmostEqual(result["apfu"]["Ba"], 0.5, delta=0.00002)
        self.assertEqual(result["end_member_mol_percent"], {"An": 0, "Ab": 0, "Or": 100})
        four = result["feldspar_quaternary_mol_percent"]
        self.assertAlmostEqual(four["Or"], 50, delta=0.001)
        self.assertAlmostEqual(four["Cn"], 50, delta=0.001)
        self.assertAlmostEqual(sum(four.values()), 100)
        pure = calculate_mineral_formula(CELSIAN, FELDSPAR)
        self.assertFalse(pure["end_member_mol_percent"])
        self.assertEqual(pure["feldspar_quaternary_mol_percent"]["Cn"], 100)
        absent = calculate_mineral_formula({k: v for k, v in MIX.items() if k != "BaO"}, FELDSPAR)
        self.assertNotIn("feldspar_quaternary_mol_percent", absent)

    def test_ndjson_save_and_export_refuse_pre_guard_run(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            database, source = root / "project.sqlite", root / "mica.csv"
            fields = {**MICA, "FeOt": 4}
            with source.open("w", newline="", encoding="utf-8") as stream:
                writer = csv.writer(stream)
                writer.writerow(["Analysis", *[f"{name} (wt.%)" for name in fields]])
                writer.writerow(["M1", *fields.values()])
            original = source.read_bytes()
            apply_import_plan(database, source, suggest_import_recipe(source)["recipe"])
            row, = list_project_analyses(database)["analyses"]
            def call(command, **payload):
                return handle_request({"request_id": str(uuid4()), "protocol_version": "1.0", "command": command,
                                       "payload": {"project_database_path": str(database), **payload}})
            method_id = MICA_11["method_id"]
            payload = dict(method_id=method_id, analysis_id=row["analysis_id"],
                           measurement_ids=[m["measurement_id"] for m in row["measurement_list"] if m["field"] != "FeOt"])
            legacy = {key: value for key, value in MICA_11.items() if key != "split_iron_guard"}
            legacy["version"] = "1.0.0"
            with patch.dict(_OXIDE_METHODS, {method_id: legacy}):
                review = call("formula.review", **payload)["result"]
                fingerprints = {key: review[key] for key in ("input_fingerprint", "method_definition_fingerprint")}
                saved = call("formula.run", **payload, **fingerprints)["result"]
                self.assertEqual(saved["status"], "current")
            rejected = call("formula.review", **payload)
            self.assertEqual(rejected["error"]["code"], "FORMULA_UNRESOLVED_IRON")
            retry = call("formula.run", **payload, **fingerprints)
            self.assertEqual(retry["error"]["code"], "FORMULA_REVIEW_STALE")
            reopened = call("formula.run.open", run_id=saved["id"])["result"]
            self.assertIn("method_changed", reopened["stale_reasons"])
            self.assertEqual(reopened["result_manifest"], saved["result_manifest"])
            # Existing publication and calculated-axis paths reject stale runs.
            with self.assertRaises(ImportCommandError) as error:
                prepare_publication(database, "Формула", [{"kind": "formula_run", "id": saved["id"], "caption": "М1"}])
            self.assertEqual(error.exception.code, "PUBLICATION_STALE_RESULT")
            with closing(open_project(database)) as conn:
                self.assertEqual(conn.execute("SELECT COUNT(*) FROM calculation_run").fetchone()[0], 1)
                self.assertEqual(conn.execute("SELECT raw_token FROM measurement WHERE canonical_field='FeOt'").fetchone()[0], "4")
            self.assertEqual(source.read_bytes(), original)
