"""Measured elemental sulfur ratios benchmarked against primary ODP tables."""
from contextlib import closing
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from uuid import uuid4
import json
import os
import unittest

from petrolab.formula_service import review_import_formula
from petrolab.import_apply import open_project
from petrolab.import_preview import ImportCommandError
from petrolab.ndjson_service import handle_request
from petrolab.plot_data import query_plot_data, _coordinate_axis
from petrolab.reference_calculated_axes import prepare_reference_axes, reference_axis_values, _bridge
from petrolab.reference_library import _record
from petrolab.sulfide_element_ratios import PYRITE_S, CHALCOPYRITE_S, GALENA_S, calculate_sulfide_element_ratios
from test_recovered_science_methods import apfu, create_project, reference

# Pinto et al. (2004), ODP 193; independent Decimal from primary exact tokens.
# Table T3 analysis 568, T7 analysis 578, T11 analysis 386.
CASES=[
    (PYRITE_S,"pyrite","779006",189,37,{"S":53.51,"Fe":46.21,"Cu":.06},
     {"Fe":.4957699966430364071176462724,"Cu":.0005657070603329050181551205814},("Fe","Cu")),
    (CHALCOPYRITE_S,"chalcopyrite","779007",61,61,{"S":36.06,"Fe":30.25,"Cu":34.83},
     {"Fe":.4815915734596793964675322767,"Cu":.4873074507897720586860629948},("Fe","Cu")),
    (GALENA_S,"galena","779009",26,15,{"S":13.46,"Pb":86.6,"Ag":.18},
     {"Pb":.9955122284245612625998955865,"Ag":.003974571229388299795678883184},("Pb","Ag")),
]


def sulfur_axis(run,field):
    return {**apfu(run,field),"field":"element_ratio."+field,"unit":"atom/S"}


class SulfideElementRatioTests(unittest.TestCase):
    def test_primary_decimal_and_ideal_formula_controls(self):
        for method,phase,_,_,_,values,expected,metals in CASES:
            result=calculate_sulfide_element_ratios(values,method)
            self.assertEqual(result["element_ratio"]["S"],1)
            for atom,number in expected.items():self.assertAlmostEqual(result["element_ratio"][atom],number,places=14)
            self.assertNotIn("apfu",result)
            self.assertNotIn("site_occupancy_apfu",result)
            self.assertNotIn("iron_partition_apfu",result)
            self.assertIn("не структурные APFU",result["warnings"][0]["message"])
        for method,masses,ideal in [
            (PYRITE_S,{"S":64.12,"Fe":55.845},{"Fe":.5}),
            (CHALCOPYRITE_S,{"S":64.12,"Fe":55.845,"Cu":63.546},{"Fe":.5,"Cu":.5}),
            (GALENA_S,{"S":32.06,"Pb":207.2},{"Pb":1})]:
            values={k:v/sum(masses.values())*100 for k,v in masses.items()}
            result=calculate_sulfide_element_ratios(values,method)
            for atom,expected in ideal.items():self.assertAlmostEqual(result["element_ratio"][atom],expected,places=14)

    def test_missing_censored_oxide_and_wrong_phase_never_substitute(self):
        for method,phase,_,_,_,values,expected,metals in CASES:
            for field in method["required_components"]:
                for replacement in (None,0):
                    bad=dict(values)
                    if replacement is None:bad.pop(field)
                    else:bad[field]=replacement
                    with self.assertRaises(ImportCommandError):calculate_sulfide_element_ratios(bad,method)
            record=reference({**values,"As":None,"Total":100},phase,"sulfide")
            calculated=review_import_formula(record,method["method_id"])["preview"]
            self.assertNotIn("As",calculated["element_ratio"])
            self.assertNotIn("Total",calculated["element_ratio"])
            bad=deepcopy(record)
            next(m for m in bad["measurements"] if m["field"]=="S")["source_header"]="SO3 (wt.%)"
            with self.assertRaises(ImportCommandError):review_import_formula(bad,method["method_id"])
            with TemporaryDirectory() as folder:
                db,run=create_project(Path(folder),method,values,phase)
                axes=[sulfur_axis(run,m) for m in metals]
                for wrong in ("atom/P","APFU"):
                    with self.assertRaises(ValueError):_coordinate_axis({**axes[0],"unit":wrong})
                projected=query_plot_data(db,"binary",axes)
                self.assertEqual(projected["points"][0]["axis_inputs"][0]["sulfur_basis"],1)
                self.assertAlmostEqual(projected["points"][0]["values"][0],expected[metals[0]],places=14)
                with self.assertRaises(ImportCommandError):query_plot_data(db,"ternary",axes+[sulfur_axis(run,"S")])
                self.assertNotIn("apfu",run["result_manifest"])
                with closing(open_project(db)) as conn:
                    plans=prepare_reference_axes(conn,axes)
                    good=reference_axis_values(record,plans)
                    self.assertTrue(all(x["status"]=="numeric" for x in good),good)
                    self.assertIn("not structural APFU",good[0]["calculation_provenance"]["basis_note"])
                    for other in ("sphalerite","pyrite","chalcopyrite","galena","wurtzite"):
                        if other!=phase:
                            self.assertEqual(reference_axis_values(reference(values,other,"sulfide"),plans)[0]["status"],"reference_phase_model_mismatch")
                    self.assertEqual(reference_axis_values(reference(values,phase,"sulfide","aggregate"),plans)[0]["status"],"reference_calculation_requires_individual_measurement")

    def test_all_actual_public_tables_and_service_projection_save_export(self):
        root=os.getenv("PETROLAB_REFERENCE_DATA_ROOT")
        if not root:self.skipTest("Optional actual open reference archive not installed")
        def call(command,**params):
            envelope=handle_request({"request_id":str(uuid4()),"protocol_version":"1.0","command":command,"payload":params})
            self.assertIn("result",envelope,envelope)
            return envelope["result"]
        for method,phase,code,count,eligible,values,expected,metals in CASES:
            pack=Path(root)/("pangaea-"+code)
            rows=[_record(json.loads(line)) for line in (pack/"analyses.ndjson").read_text().splitlines()]
            self.assertEqual(len(rows),count)
            for row in rows:
                result=review_import_formula({"preview_id":row["source_record_id"],"measurements":[_bridge(m) for m in row["measurements"]]},method["method_id"])["preview"]
                self.assertIn(metals[0],result["element_ratio"])
                self.assertEqual(result["element_ratio"]["S"],1)
                self.assertNotIn("apfu",result)
            with TemporaryDirectory() as folder, patch.dict(os.environ, {"PETROLAB_REFERENCE_LIBRARY_DIR":folder+"/library"}):
                db,run=create_project(Path(folder),method,values,phase)
                axes=[sulfur_axis(run,m) for m in metals]
                installed=call("reference.install",path=str(pack))["dataset"]
                query={"kind":"binary","axes":axes,"project_database_path":str(db)}
                project=call("plot_data.query",**query)
                payload={"datasets":[{k:installed[k] for k in ("dataset_id","version")}],
                         "filters":{"domain":"mineral","observation_kind":"measured","phase":phase},
                         "axes":[{k:a[k] for k in ("field","unit")} for a in axes],"project_query":query,"project_projection":project}
                projection=call("reference.project",**payload)
                self.assertEqual((projection["total"],projection["plottable_total"],projection["excluded_count"]),(count,eligible,count-eligible))
                for definition in projection["calculated_axes"]["definitions"]:
                    self.assertEqual(definition["formula_basis"]["sulfur_basis"],1)
                    self.assertEqual(definition["formula_basis"]["unit"],"atom/S")
                panel={"id":str(uuid4()),"kind":"binary","axes":axes,"reference_layer":{k:projection[k] for k in ("datasets","filters","reference_projection_sha256","project_projection_sha256")}}
                saved=call("plot_spec.save",project_database_path=str(db),name="Source S ratios",analysis_ids=project["input_analysis_ids"],panels=[panel],colors={})
                self.assertEqual(call("plot_spec.open",project_database_path=str(db),id=saved["id"]),saved)
                path=Path(folder)/"reference.json"
                call("reference.export",**payload,reference_projection_sha256=projection["reference_projection_sha256"],output_path=str(path))
                self.assertEqual(json.loads(path.read_text())["projection"],projection)
