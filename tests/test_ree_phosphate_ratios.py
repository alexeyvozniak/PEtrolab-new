"""Independent elemental mass-to-molar ratio controls; NOT structural APFU."""
from contextlib import closing
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import os
import unittest
from unittest.mock import patch
from uuid import uuid4
from petrolab.ndjson_service import handle_request

from petrolab.formula_service import review_import_formula
from petrolab.import_apply import open_project
from petrolab.import_preview import ImportCommandError
from petrolab.plot_data import query_plot_data, _coordinate_axis
from petrolab.reference_calculated_axes import prepare_reference_axes, reference_axis_values, _bridge
from petrolab.reference_library import _record
from petrolab.ree_phosphate_ratios import MONAZITE_P, XENOTIME_P, calculate_ree_phosphate_ratios
from test_recovered_science_methods import apfu, create_project, reference
# Taylor et al. 2024, doi:10.1007/s00126-023-01240-5, Supplement S1.
# Independent decimal calculation at reported precision, CIAAW abridged weights.
PUBLISHED = [
    (MONAZITE_P, "monazite", {"Si":.1918,"P":13.2368,"Ca":.8653,"Th":.7242,"Y":.8137,"La":12.5687,"Ce":26.6904,"Nd":11.2899,"Dy":.303},
     {"Ce":.44572730634883625677,"Th":.007303145459213309776,"Si":.015980430020666700079,"Ca":.050521350328662565027}),
    (MONAZITE_P, "monazite", {"Si":.1477,"P":13.5337,"Ca":.8226,"Th":1.0203,"U":.1489,"Y":.8517,"La":12.8096,"Ce":27.295,"Nd":11.0556,"Dy":.2967},
     {"Ce":.44582428189837676773,"Th":.01006342417301930084,"U":.00143167272048091987,"Si":.01203612850316648477}),
    (XENOTIME_P, "xenotime", {"Si":.1685,"P":15.6804,"Ca":.0747,"Th":1.1392,"U":.6974,"Y":34.2077,"Ce":.1182,"Nd":.2336,"Dy":5.6219,"Yb":2.2748},
     {"Y":.7600338944108887722,"Th":.00969789050505533957,"U":.00578749199458657335,"Dy":.06833920272834484207})
]


def ratio_axis(run, element):
    return {**apfu(run,element), "field":"element_ratio."+element, "unit":"atom/P"}


class REEPhosphateRatiosTests(unittest.TestCase):
    def test_published_values_and_ideal_formula_not_apfu(self):
        for method,phase,values,result in PUBLISHED:
            actual=calculate_ree_phosphate_ratios(values,method)
            self.assertEqual(actual["element_ratio"]["P"],1)
            for atom,expected in result.items():
                self.assertAlmostEqual(actual["element_ratio"][atom],expected,places=13)
            for key in ("apfu","site_occupancy_apfu","cation_sum_apfu","end_member_mol_percent","oxygen_basis"):
                self.assertNotIn(key,actual)
            self.assertIn("не структурные APFU",actual["warnings"][0]["message"])
        for method,metal,weight in [(MONAZITE_P,"Ce",140.12),(XENOTIME_P,"Y",88.906)]:
            total=30.974+weight+4*15.999
            r=calculate_ree_phosphate_ratios({"P":30.974/total*100,metal:weight/total*100},method)
            self.assertAlmostEqual(r["element_ratio"][metal],1,places=13)

    def test_quantitative_elemental_inputs_and_censored_no_zeros(self):
        for values in ({"P":0,"Ce":50},{"P2O5":30,"Ce":50},{"P":15,"Th":20},{"P":-1,"Ce":50}):
            with self.assertRaises(ImportCommandError):
                calculate_ree_phosphate_ratios(values,MONAZITE_P)
        _,phase,values,_=PUBLISHED[0]
        record=reference({**values,"U":None,"O":30.0,"Total":100},phase,"phosphate")
        result=review_import_formula(record,MONAZITE_P["method_id"])["preview"]
        self.assertNotIn("U",result["element_ratio"])
        self.assertNotIn("O",result["element_ratio"])
        self.assertNotIn("Total",result["element_ratio"])
        p=deepcopy(record)
        phosphorus=next(m for m in p["measurements"] if m["field"]=="P")
        phosphorus["source_header"]="P2O5 (wt.%)"
        with self.assertRaises(ImportCommandError):
            review_import_formula(p,MONAZITE_P["method_id"])

    def test_actual_project_saved_formula_and_exact_phase_comparison(self):
        for method,phase,values,expected in PUBLISHED[1:]:
            metal="Ce" if phase=="monazite" else "Y"
            with TemporaryDirectory() as folder:
                db,run=create_project(Path(folder),method,{k:values[k] for k in ("P",metal,"Th")},phase)
                axes=[ratio_axis(run,metal),ratio_axis(run,"Th")]
                projected=query_plot_data(db,"binary",axes)
                self.assertAlmostEqual(projected["points"][0]["values"][1],expected["Th"],places=13)
                self.assertEqual(projected["points"][0]["axis_inputs"][0]["phosphorus_basis"],1)
                self.assertNotIn("apfu",run["result_manifest"])
                for imposter in [{**axes[0],"unit":"APFU"},{**axes[0],"field":"apfu."+metal}]:
                    with self.assertRaises(ValueError):_coordinate_axis(imposter)
                with self.assertRaises(ImportCommandError):
                    query_plot_data(db,"ternary",axes+[ratio_axis(run,"P")])
                with closing(open_project(db)) as conn:
                    plans=prepare_reference_axes(conn,axes)
                    self.assertTrue(all(p["reason"] is None for p in plans),plans)
                    reference_row=reference({**values,"O":None,"Total":100},phase,"phosphate")
                    matched=reference_axis_values(reference_row,plans)
                    self.assertTrue(all(m["status"]=="numeric" for m in matched),matched)
                    evidence=matched[0]["calculation_provenance"]
                    self.assertEqual(evidence["phosphorus_basis"],1)
                    self.assertIn("not structural APFU",evidence["basis_note"])
                    self.assertEqual({m["field"] for m in evidence["unused_reference_element_context"]},(set(values)|{"O","Total"})-{"P",metal,"Th"})
                    other="xenotime" if phase=="monazite" else "monazite"
                    self.assertEqual(reference_axis_values(reference(values,other,"phosphate"),plans)[0]["status"],"reference_phase_model_mismatch")

    def test_actual_taylor_full_pack_if_available(self):
        root=os.getenv("PETROLAB_REFERENCE_DATA_ROOT")
        if not root:self.skipTest("Optional actual open reference archive not installed")
        file=Path(root)/"taylor-2024-hydrothermal-phosphates"/"analyses.ndjson"
        rows=[_record(json.loads(line)) for line in file.read_text().splitlines()]
        self.assertEqual(len(rows),314)
        for method,phase,values,expected in PUBLISHED[1:]:
            phase_rows=[r for r in rows if r["phase"]==phase]
            metal="Ce" if phase=="monazite" else "Y"
            self.assertEqual(len(phase_rows),247 if metal=="Ce" else 67)
            for row in phase_rows:
                preview=review_import_formula({"preview_id":row["source_record_id"],"measurements":[_bridge(m) for m in row["measurements"]]},method["method_id"])["preview"]
                self.assertEqual(preview["element_ratio"]["P"],1)
                self.assertNotIn("O",preview["element_ratio"])
                self.assertNotIn("apfu",preview)
            with TemporaryDirectory() as folder:
                db,run=create_project(Path(folder),method,{k:values[k] for k in ("P",metal,"Th")},phase)
                with closing(open_project(db)) as conn:
                    plans=prepare_reference_axes(conn,[ratio_axis(run,metal),ratio_axis(run,"Th")])
                    results=[reference_axis_values(r,plans) for r in phase_rows]
                    self.assertEqual(sum(all(x["status"]=="numeric" for x in result) for result in results),224 if metal=="Ce" else 48)

    def test_actual_reference_service_and_plot_save_reopen_if_available(self):
        root=os.getenv("PETROLAB_REFERENCE_DATA_ROOT")
        if not root:self.skipTest("Optional actual open reference archive not installed")
        pack=Path(root)/"taylor-2024-hydrothermal-phosphates"
        with TemporaryDirectory() as folder, patch.dict(os.environ, {"PETROLAB_REFERENCE_LIBRARY_DIR":folder+"/library"}):
            _,phase,values,_=PUBLISHED[1]
            db,run=create_project(Path(folder),MONAZITE_P,{k:values[k] for k in ("P","Ce","Th")},phase)
            axes=[ratio_axis(run,"Ce"),ratio_axis(run,"Th")]
            def call(command,**params):
                reply=handle_request({"request_id":str(uuid4()),"protocol_version":"1.0","command":command,"payload":params})
                self.assertIn("result",reply,reply)
                return reply["result"]
            manifest=call("reference.install",path=str(pack))["dataset"]
            selector={k:manifest[k] for k in ("dataset_id","version")}
            query={"kind":"binary","axes":axes,"project_database_path":str(db)}
            project=call("plot_data.query",**query)
            request={"datasets":[selector],"filters":{"domain":"mineral","observation_kind":"measured","phase":phase},
                     "axes":[{k:a[k] for k in ("field","unit")} for a in axes],"project_query":query,"project_projection":project}
            result=call("reference.project",**request)
            self.assertEqual((result["total"],result["plottable_total"],result["excluded_count"]),(247,224,23))
            for definition in result["calculated_axes"]["definitions"]:
                self.assertEqual(definition["operation"],"formula_ratio")
                self.assertEqual(definition["formula_basis"]["phosphorus_basis"],1)
                self.assertEqual(definition["formula_basis"]["unit"],"atom/P")
            panel={"id":str(uuid4()),"kind":"binary","axes":axes,
                   "reference_layer":{k:result[k] for k in ("datasets","filters","reference_projection_sha256","project_projection_sha256")}}
            saved=call("plot_spec.save",project_database_path=str(db),name="Element/P",analysis_ids=project["input_analysis_ids"],panels=[panel],colors={})
            self.assertEqual(call("plot_spec.open",project_database_path=str(db),id=saved["id"]),saved)
            output=Path(folder)/"reference.json"
            call("reference.export",**request,reference_projection_sha256=result["reference_projection_sha256"],output_path=str(output))
            self.assertEqual(json.loads(output.read_text())["projection"],result)
