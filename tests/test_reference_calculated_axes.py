"""Independent reference calculations, using real confirmed project Formula Runs."""
from contextlib import closing
from copy import deepcopy
import csv
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from petrolab.desktop_workflow import list_project_analyses, suggest_import_recipe
from petrolab.formula_service import review_formula, run_formula
from petrolab.import_apply import apply_import_plan, open_project
from petrolab.mineral_formulae import MICA_11
from petrolab.semantic_import import apply_semantic_decision
from petrolab.reference_calculated_axes import prepare_reference_axes, reference_axis_values


def reference(values, *, kind="measured"):
    return {"source_record_id": "published-row", "source_locator": "Table 1 row 4", "observation_kind": kind,
            "domain": "mineral", "phase": "phlogopite", "phase_original": "phlogopite", "phase_group": "mica", "measurements": [
                {"field": field, "unit": "wt.%", "raw_token": str(value), "value": value,
                 "qualifier": None, "value_kind": "measured", "source_cell": str(i),
                 "source_header": field, "method": "WDS", "measurement_set": "source manuscript",
                 "reported_fe_form": field if field in {"FeOt", "Fe2O3t", "FeO", "Fe2O3"} else None}
                for i, (field, value) in enumerate(values.items(), 1)
            ]}


def axis(field, unit="wt.%"):
    return {"field": field, "unit": unit, "measurement_set": "project set", "method": "EPMA"}


def mg(iron):
    return {**axis("Mg# (FeO)" if iron == "FeO" else "Mg# (FeOt, total Fe)", "mol.%"),
            "calculation": {"operation": "mg_number", "version": 1, "operands": [axis("MgO"), axis(iron)]}}


def apfu(run, element):
    return {"field": "apfu." + element, "unit": "APFU", "measurement_set": None, "method": None,
            "formula": {**{k: run[k] for k in ("method_id", "method_version", "method_definition_fingerprint")},
                        "version": 1, "run_ids": [run["id"]]}}


class ReferenceCalculatedAxesTests(unittest.TestCase):
    def test_exact_mg_denominators_and_shared_core(self):
        # Independent moles: 20.152/40.304=0.5 Mg; 35.922/71.844=0.5 Fe total;
        # 17.961/71.844=0.25 ferrous Fe. Thus Mg# total=50, ferrous=66 2/3.
        record = reference(dict(MgO=20.152, FeOt=35.922, FeO=17.961, TiO2=1.5))
        before = deepcopy(record)
        for iron, expected in (("FeOt", 50), ("FeO", 200 / 3)):
            plans = prepare_reference_axes(None, [mg(iron), axis("TiO2")])
            calculated, raw = reference_axis_values(record, plans)
            self.assertEqual(calculated["status"], "numeric")
            self.assertEqual(calculated["unit"], "mol.%")
            self.assertEqual(calculated["value_kind"], "petrolab_calculated")
            self.assertAlmostEqual(calculated["value"], expected)
            self.assertEqual(calculated["measurements"][1]["raw_token"], str(record["measurements"][1 if iron == "FeOt" else 2]["value"]))
            self.assertEqual(calculated["calculation_provenance"]["axis_definition"], mg(iron))
            self.assertEqual(raw["value"], 1.5)
            self.assertEqual(raw["value_kind"], "measured")
        self.assertEqual(record, before)

    def test_published_pangaea_phlogopite_total_iron_magnesium_number(self):
        # (Table A6) Geochemistry of phlogopite of ODP Leg 125 peridotites.
        # DOI https://doi.org/10.1594/PANGAEA.772275 ; CC-BY-3.0.
        # Authors' Mg# ratio is a source-derived result, never an input Measurement.
        rows = [(24.30,2.45,None,.946),(24.18,2.32,None,.949),(24.54,2.21,None,.952),
                (25.03,2.36,None,.950),(24.53,2.58,.08,.944)]
        plans=prepare_reference_axes(None,[mg("FeOt"),axis("TiO2")])
        ferrous=prepare_reference_axes(None,[mg("FeO"),axis("TiO2")])
        plottable=0
        for magnesium,iron,titanium,published in rows:
            record=reference({"MgO":magnesium,"FeOt":iron,"TiO2":titanium})
            record["measurements"].append({"field":"Mg#","unit":"ratio","raw_token":str(published),
                "value":published,"qualifier":None,"value_kind":"source_derived","source_cell":"published",
                "source_header":"XMg","method":"WDS","measurement_set":"source manuscript","reported_fe_form":None})
            if titanium is None:
                record["measurements"][2].update(raw_token="<0.08",qualifier="below_detection_limit",detection_limit=.08)
            computed,ti=reference_axis_values(record,plans)
            self.assertEqual(computed["status"],"numeric")
            self.assertAlmostEqual(computed["value"],published*100,delta=.05)
            self.assertEqual(reference_axis_values(record,ferrous)[0]["status"],"iron_basis_mismatch")
            if ti["status"]=="numeric": plottable+=1
            else: self.assertEqual(ti["status"],"below_detection_limit")
        self.assertEqual(plottable,1)

    def test_excludes_wrong_form_missing_censored_mixed_context_mass_units(self):
        original = reference(dict(MgO=20.152, FeOt=35.922, TiO2=1.5))
        def status(record, iron="FeOt"):
            return reference_axis_values(record, prepare_reference_axes(None, [mg(iron), axis("TiO2")]))[0]["status"]
        self.assertEqual(status(original, "FeO"), "iron_basis_mismatch")
        wrong = deepcopy(original); wrong["measurements"][1]["reported_fe_form"] = "FeO"
        self.assertEqual(status(wrong), "incompatible_iron_form")
        wrong_header = reference(dict(MgO=20.152, FeO=35.922, TiO2=1.5))
        wrong_header["measurements"][1]["source_header"] = "FeO* (wt.%)"
        self.assertEqual(status(wrong_header, "FeO"), "incompatible_iron_source_header")
        censored = deepcopy(original); censored["measurements"][1].update(value=None, raw_token="<0.1", qualifier="below_detection_limit")
        self.assertEqual(status(censored), "below_detection_limit")
        source_derived = deepcopy(original); source_derived["measurements"][1]["value_kind"]="source_derived"
        self.assertEqual(status(source_derived), "reference_value_not_measured")
        different_unit = deepcopy(original); different_unit["measurements"][1]["unit"]="ppm"
        self.assertEqual(status(different_unit), "unit_mismatch")
        other = deepcopy(original); other["measurements"][2]["method"]="LA-ICP-MS"
        self.assertEqual(status(other), "analytical_context_mismatch")
        duplicate = deepcopy(original); duplicate["measurements"].append(deepcopy(original["measurements"][1]))
        self.assertEqual(status(duplicate), "duplicate_measurements")
        aggregate = deepcopy(original); aggregate["observation_kind"]="aggregate"
        self.assertEqual(status(aggregate), "reference_calculation_requires_individual_measurement")
        zero = reference(dict(MgO=0, FeOt=0, TiO2=1.5))
        self.assertEqual(status(zero), "zero_denominator")
        missing_method = deepcopy(original)
        for m in missing_method["measurements"]: m["method"]=None
        self.assertEqual(status(missing_method), "reference_context_unconfirmed")

    def test_pinned_project_formula_with_invalid_site_balance_cannot_authorize_reference_axis(self):
        values=dict(SiO2=50,Al2O3=2,MgO=25,K2O=10,FeO=0,Fe2O3=0,F=0,Cl=0)
        with TemporaryDirectory() as folder:
            root=Path(folder);database,source=root/"project.sqlite",root/"mica.csv"
            with source.open("w",newline="",encoding="utf-8") as file:
                writer=csv.writer(file)
                writer.writerow(["Analysis",*[f"{name} (wt.%)" for name in values]])
                writer.writerow(["M1",*values.values()])
            apply_import_plan(database,source,suggest_import_recipe(source)["recipe"])
            row,=list_project_analyses(database)["analyses"]
            ids=[m["measurement_id"] for m in row["measurement_list"]]
            reviewed=review_formula(database,MICA_11["method_id"],row["analysis_id"],ids)
            run=run_formula(database,MICA_11["method_id"],row["analysis_id"],ids,reviewed["input_fingerprint"],
                            reviewed["method_definition_fingerprint"])
            self.assertTrue(any(w["field"]!="oxide_sum_wt_pct" and w["kind"]=="outside_model_check"
                                for w in run["result_manifest"]["warnings"]))
            with closing(open_project(database)) as conn:
                plans=prepare_reference_axes(conn,[apfu(run,"Mg")])
                self.assertEqual(reference_axis_values(reference(values),plans)[0]["status"],"project_formula_outside_model")

    def test_apfu_requires_pinned_matching_current_project_formula_and_scope(self):
        # Independent stoichiometric dry oxides of K Mg3 Al Si3 O10(OH)2
        # on 11 oxygen equivalents. Include small analytical rounding.
        values = dict(SiO2=43.1988668773, Al2O3=12.220, MgO=28.9780325653, K2O=11.2874891553,
                      FeO=0, Fe2O3=0, F=0, Cl=0)
        record = reference(values)
        with TemporaryDirectory() as folder:
            root = Path(folder)
            database, source = root / "project.sqlite", root / "mica.csv"
            with source.open("w", newline="", encoding="utf-8") as file:
                writer = csv.writer(file)
                writer.writerow(["Analysis", *[f"{name} (wt.%)" for name in values]])
                writer.writerow(["M1", *values.values()])
            recipe = suggest_import_recipe(source)["recipe"]
            recipe = apply_semantic_decision(source, recipe, {"role":"mineral", "value":"phlogopite",
                "block_id": recipe["sections"][0]["block_id"],
                "range": {"start_row":2, "end_row":2, "start_column":0, "end_column":len(values)}})
            apply_import_plan(database, source, recipe)
            row,=list_project_analyses(database)["analyses"]
            ids=[m["measurement_id"] for m in row["measurement_list"]]
            reviewed=review_formula(database,MICA_11["method_id"],row["analysis_id"],ids)
            run=run_formula(database,MICA_11["method_id"],row["analysis_id"],ids,reviewed["input_fingerprint"],
                            reviewed["method_definition_fingerprint"])
            axes=[apfu(run,"Mg"),apfu(run,"Si")]
            with closing(open_project(database)) as conn:
                plans=prepare_reference_axes(conn,axes)
                projected=reference_axis_values(record,plans)
                self.assertEqual([x["status"] for x in projected],["numeric","numeric"])
                self.assertAlmostEqual(projected[0]["value"],3,delta=.001)
                self.assertAlmostEqual(projected[1]["value"],3,delta=.001)
                self.assertEqual(projected[0]["value_kind"],"petrolab_calculated")
                self.assertEqual(projected[0]["calculation_provenance"]["method_definition_fingerprint"], run["method_definition_fingerprint"])
                self.assertAlmostEqual(projected[0]["value"],run["result_manifest"]["apfu"]["Mg"],places=12)
                proof=projected[0]["calculation_provenance"]
                self.assertEqual(proof["reference_phase_evidence"]["phase_identity"],"phlogopite")
                self.assertEqual(proof["project_phase_evidence"][0]["kind"],"user_assigned_phase")
                wrong_phase=deepcopy(record)
                wrong_phase.update(phase="garnet",phase_original="garnet",phase_group="garnet")
                # Identical stoichiometrically good oxides cannot authenticate phase.
                self.assertEqual(reference_axis_values(wrong_phase,plans)[0]["status"],"reference_phase_model_mismatch")
                self.assertIsNone(reference_axis_values(wrong_phase,plans)[0]["value"])
                mixed=deepcopy(record); mixed["phase_original"]="phlogopite + chlorite"
                self.assertEqual(reference_axis_values(mixed,plans)[0]["status"],"reference_phase_unverified")
                extra=reference({**values,"TiO2":2})
                self.assertEqual(reference_axis_values(extra,plans)[0]["status"],"reference_formula_component_basis_mismatch")
                no_split=reference({**{k:v for k,v in values.items() if k not in {"FeO","Fe2O3"}},"FeOt":4})
                self.assertEqual(reference_axis_values(no_split,plans)[0]["status"],"iron_basis_mismatch")
                conflict=reference({**values,"FeOt":4})
                self.assertEqual(reference_axis_values(conflict,plans)[0]["status"],"reference_formula_unresolved_iron")
                stale=deepcopy(axes)
                stale[0]["formula"]["method_definition_fingerprint"]="0"*64
                self.assertEqual(reference_axis_values(record,prepare_reference_axes(conn,stale))[0]["status"],
                                 "project_formula_definition_mismatch")
                self.assertEqual(reference_axis_values(record,prepare_reference_axes(None,axes))[0]["status"],
                                 "project_formula_not_confirmed")
