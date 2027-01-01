"""Existing 4 O REE-phosphate runs: comparison may not omit major constituents."""
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import os
import unittest

from petrolab.formula_service import review_formula, run_formula, open_formula_run
from petrolab.mineral_formulae import MONAZITE,XENOTIME
from petrolab.import_apply import open_project, apply_import_plan
from petrolab.desktop_workflow import suggest_import_recipe, list_project_analyses
from petrolab.semantic_import import apply_semantic_decision
from petrolab.plot_data import query_plot_data
from petrolab.reference_calculated_axes import prepare_reference_axes, reference_axis_values, _context, _reference_omitted_4o_components
from petrolab.reference_library import _record
from test_recovered_science_methods import apfu, create_project, reference

# Ideal selected CePO4 basis, no omitted positive oxides.
IDEAL={"P2O5":30.188,"Ce2O3":69.812}


class PhosphateComparisonGuardTests(unittest.TestCase):
    def test_reference_positive_unsupported_not_just_balance(self):
        for method,phase,ideal,metal in [(MONAZITE,"monazite",IDEAL,"Ce"),(XENOTIME,"xenotime",{"P2O5":38.59,"Y2O3":61.41},"Y")]:
            with TemporaryDirectory() as folder:
                db,run=create_project(Path(folder),method,ideal,phase)
                with closing(open_project(db)) as conn:
                    plans=prepare_reference_axes(conn,[apfu(run,"P"),apfu(run,metal)])
                    self.assertTrue(all(p["reason"] is None for p in plans),plans)
                    clean=reference({**ideal,"SO3":0,"SrO":None,"Total":100},phase,"phosphate")
                    self.assertTrue(all(m["status"]=="numeric" for m in reference_axis_values(clean,plans)))
                    for field,value in (("SO3",.51),("SrO",2.35),("BaO",.91),("Al2O3",.30),("As2O5",.1),("As",.1)):
                        record=reference({**ideal,field:value},phase,"phosphate")
                        match=reference_axis_values(record,plans)
                        self.assertEqual(match[0]["status"],"reference_formula_unmodelled_component")
                        self.assertEqual(match[0]["calculation_provenance"]["unmodelled_components"][0]["field"],field)
                        self.assertEqual(match[0]["calculation_provenance"]["unmodelled_components"][0]["value"],value)
                        self.assertIsNone(match[0]["value"])

    def test_project_omission_blocks_comparison_but_does_not_mutate_historical_run(self):
        with TemporaryDirectory() as folder:
            root=Path(folder);source=root/"test.csv";db=root/"project.sqlite"
            source.write_text("Analysis,Mineral,P2O5 (wt.%),Ce2O3 (wt.%),SO3 (wt.%),SrO (wt.%)\n"
                              "A1,monazite,28.98048,67.01952,1,3\n",encoding="utf-8")
            recipe=suggest_import_recipe(source)["recipe"]
            recipe=apply_semantic_decision(source,recipe,{"role":"mineral","value":"monazite",
                "block_id":recipe["sections"][0]["block_id"],
                "range":{"start_row":2,"end_row":2,"start_column":0,"end_column":5}})
            apply_import_plan(db,source,recipe)
            analysis,=list_project_analyses(db)["analyses"]
            ids=[m["measurement_id"] for m in analysis["measurement_list"] if m["field"] in IDEAL]
            reviewed=review_formula(db,MONAZITE["method_id"],analysis["analysis_id"],ids)
            run=run_formula(db,MONAZITE["method_id"],analysis["analysis_id"],ids,reviewed["input_fingerprint"],reviewed["method_definition_fingerprint"])
            # Existing computation remains current; the new comparison does not imply correctness of its denominator.
            self.assertEqual(open_formula_run(db,run["id"]),run)
            axes=[apfu(run,"P"),apfu(run,"Ce")]
            self.assertTrue(query_plot_data(db,"binary",axes)["points"])
            with closing(open_project(db)) as conn:
                plans=prepare_reference_axes(conn,axes)
                self.assertEqual([p["reason"] for p in plans],["project_formula_unmodelled_component"]*2)
                self.assertEqual(reference_axis_values(reference(IDEAL,"monazite","phosphate"),plans)[0]["status"],"project_formula_unmodelled_component")

    def test_real_petyayan_all_27_block_and_espinhaco_normal_compositions_allowed(self):
        root=os.getenv("PETROLAB_REFERENCE_DATA_ROOT")
        if not root:self.skipTest("Optional actual open reference archive not installed")
        base=Path(root)
        def rows(pack):
            return [_record(json.loads(line)) for line in (base/pack/"analyses.ndjson").read_text().splitlines()]
        regional=[r for r in rows("petyayan-vara-kozlov-2020-minerals") if r["phase"]=="monazite"]
        self.assertEqual(len(regional),27)
        with TemporaryDirectory() as folder:
            db,run=create_project(Path(folder),MONAZITE,IDEAL,"monazite")
            with closing(open_project(db)) as conn:
                plans=prepare_reference_axes(conn,[apfu(run,"P"),apfu(run,"Ce")])
                self.assertTrue(all(p["reason"] is None for p in plans))
                for record in regional:
                    # All these source records are explicitly unknown individual/aggregate.
                    # Observe the existing eligibility gate without promoting them.
                    self.assertEqual(record["observation_kind"],"unknown")
                    result=reference_axis_values(record,plans)
                    self.assertTrue(all(m["status"]=="reference_calculation_requires_individual_measurement" for m in result),result)
                    omitted=_reference_omitted_4o_components(record,_context(record["measurements"][0]),MONAZITE)
                    fields={m["field"] for m in omitted}
                    self.assertTrue({"SO3","SrO"} <= fields,fields)
        other=rows("espinhaco-zeh-2025-epma")
        for method,phase,metal,count in [(MONAZITE,"monazite","Ce",42),(XENOTIME,"xenotime","Y",4)]:
            selected=[r for r in other if r["phase"]==phase]
            self.assertEqual(len(selected),count)
            eligible=0
            for record in selected:
                self.assertFalse(_reference_omitted_4o_components(record,_context(record["measurements"][0]),method))
                values={m["field"]:m["value"] for m in record["measurements"] if m["field"] in method["components"]
                        and m["qualifier"] is None and m["value_kind"]=="measured" and m["value"] is not None}
                with TemporaryDirectory() as folder:
                    db,run=create_project(Path(folder),method,values,phase)
                    with closing(open_project(db)) as conn:
                        plans=prepare_reference_axes(conn,[apfu(run,"P"),apfu(run,metal)])
                        output=reference_axis_values(record,plans)
                        if record["observation_kind"]!="measured":
                            self.assertTrue(all(m["status"]=="reference_calculation_requires_individual_measurement" for m in output),output)
                        else:
                            eligible+=1
                            self.assertTrue(all(m["status"]=="numeric" for m in output),output)
                            self.assertAlmostEqual(output[0]["value"],run["result_manifest"]["apfu"]["P"],places=12)
            self.assertEqual(eligible,39 if phase=="monazite" else 4)
