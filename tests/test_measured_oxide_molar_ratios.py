"""Measured Al/Si and Mg/Si: exact oxide arithmetic, actual v7 public packs."""
from contextlib import closing
from copy import deepcopy
from decimal import Decimal as D
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from uuid import uuid4
import json
import os
import unittest
import zipfile

from petrolab.import_apply import apply_import_plan,open_project
from petrolab.desktop_workflow import suggest_import_recipe
from petrolab.import_preview import ImportCommandError
from petrolab.ndjson_service import handle_request
from petrolab.oxide_molar_ratio import molar_cation_ratio,source_oxide_matches
from petrolab.plot_data import _coordinate_axis,query_plot_data
from petrolab.reference_calculated_axes import prepare_reference_axes,reference_axis_values
from petrolab.reference_library import _record

# Direct published oxide wt.% values, independently calculated Decimal ratios.
BENCH=[
 ("Heft et al. 2008 S5 Pito Deep chlorite, PANGAEA.782657 row1",28.53,18.43,16.65,
  .7613267373940386882,.8699933345689479201),
 ("Kodolanyi et al. 2012 appendix5 chlorite, PANGAEA.779552 sample s016B_01_01_11",34.44,11.32,32.76,
  .3873742984852182271,1.418026050794449985),
 ("Roda-Robles et al. 2026 Castillejo tourmaline-1",35.2,32.22,3.72,
  1.0787738025501729271,.1575446774964812877),
]


def axis(field,method="EPMA",set_id=None):
    return {"field":field,"unit":"wt.%","method":method,"measurement_set":set_id}


def ratio(field,method="EPMA",set_id=None):
    return {"field":"Al/Si (molar)" if field=="Al2O3" else "Mg/Si (molar)",
            "unit":"mol/mol","method":method,"measurement_set":set_id,
            "calculation":{"operation":"molar_cation_ratio","version":1,"operands":[axis(field,method,set_id),axis("SiO2",method,set_id)]}}


def call(command,**params):
    envelope=handle_request({"request_id":str(uuid4()),"protocol_version":"1.0","command":command,"payload":params})
    if "error" in envelope:raise AssertionError(envelope)
    return envelope["result"]


def project(folder,phase,si,al,mg):
    root=Path(folder);source=root/"test.csv";db=root/"project.sqlite"
    source.write_text(f"Analysis,Method,Mineral,SiO2 (wt.%),Al2O3 (wt.%),MgO (wt.%)\nA1,EPMA,{phase},{si},{al},{mg}\n",encoding="utf-8")
    apply_import_plan(db,source,suggest_import_recipe(source)["recipe"])
    catalog=call("plot_data.catalog",project_database_path=str(db))["axes"]
    method=next(a for a in catalog if a["field"]=="SiO2")["method"]
    measurement_set=next(a for a in catalog if a["field"]=="SiO2")["measurement_set"]
    return db,[ratio("Al2O3",method,measurement_set),ratio("MgO",method,measurement_set)]


class MeasuredOxideMolarRatioTests(unittest.TestCase):
    def test_independent_published_controls_and_limits(self):
        for citation,si,al,mg,al_expected,mg_expected in BENCH:
            self.assertAlmostEqual(molar_cation_ratio("Al2O3",[al,si])[0],al_expected,places=14)
            self.assertAlmostEqual(molar_cation_ratio("MgO",[mg,si])[0],mg_expected,places=14)
        self.assertAlmostEqual(molar_cation_ratio("Al2O3",[25.49025,30.0415])[0],1,places=14)
        self.assertAlmostEqual(molar_cation_ratio("MgO",[20.152,30.0415])[0],1,places=14)
        self.assertEqual(molar_cation_ratio("MgO",[0,10]),(0,None))
        self.assertEqual(molar_cation_ratio("MgO",[3,0]),(None,"zero_denominator"))
        self.assertEqual(molar_cation_ratio("MgO",[101,10]),(None,"outside_composition_domain"))
        self.assertFalse(source_oxide_matches({"source_header":"Mg (wt.%)"},"MgO"))
        self.assertFalse(source_oxide_matches({"source_header":"MgO ppm"},"MgO"))
        self.assertTrue(source_oxide_matches({"source_header":"MgO [%] (Electron microprobe (EMP))"},"MgO"))

    def test_project_real_input_and_invalid_context_or_basis(self):
        with TemporaryDirectory() as folder:
            _,si,al,mg,a,m=BENCH[0]
            db,axes=project(folder,"chlorite",si,al,mg)
            plotted=query_plot_data(db,"binary",axes)
            self.assertAlmostEqual(plotted["points"][0]["values"][0],a,places=13)
            self.assertAlmostEqual(plotted["points"][0]["values"][1],m,places=13)
            for item in plotted["points"][0]["axis_inputs"]:
                self.assertIn("no structural APFU",item["molar_cation_ratio_basis"]["basis_note"])
                self.assertTrue(all(x["source_header"] for x in item["measurements"]))
            # Wrong analytical method and wrong source basis must not be inferred.
            for forged in (ratio("MgO",None),{**axes[0],"unit":"ratio"},{**axes[0],"field":"Fe/Si (molar)"}):
                with self.assertRaises((ImportCommandError,ValueError)):_coordinate_axis(forged)
            mixed=deepcopy(axes[1]);mixed["method"]="LA-ICP-MS"
            for operand in mixed["calculation"]["operands"]:operand["method"]="LA-ICP-MS"
            with self.assertRaises(ImportCommandError):query_plot_data(db,"binary",[axes[0],mixed])
            with closing(open_project(db)) as conn, conn:
                conn.execute("UPDATE measurement SET source_column_name='Al (wt.%)' WHERE canonical_field='Al2O3'")
            self.assertFalse(query_plot_data(db,"binary",axes)["points"])

    def test_actual_v7_chlorite_and_tourmaline_exact_service_export(self):
        archive=os.getenv("PETROLAB_REFERENCE_V9_ARCHIVE") or os.getenv("PETROLAB_REFERENCE_V7_ARCHIVE")
        if not archive:self.skipTest("Optional actual v7 or v9 public reference archive not installed")
        p=Path(archive)
        self.assertIn(sha256(p.read_bytes()).hexdigest(),{"51617bdfec9abca92949a38c4567d81514666b083d4f1ba2391f61b8700fcaa4","9ece037a1cda56f19f754b73615030c9472218dfd2172a189be381569f5262a0"})
        for phase,bench,packs,count,eligible in [
            ("chlorite",BENCH[0],["pangaea-782657","pangaea-779552","pangaea-782547"],247,247),
            ("tourmaline",BENCH[2],["castillejo-roda-2026-empa"],143,136)]:
            _,si,al,mg,_,_=bench
            with TemporaryDirectory() as folder, zipfile.ZipFile(p) as z, patch.dict(os.environ,{"PETROLAB_REFERENCE_LIBRARY_DIR":folder+"/library"}):
                db,axes=project(folder,phase,si,al,mg)
                selectors=[]
                for name in packs:
                    stage=Path(folder)/name
                    prefix="datasets/"+name+"/"
                    for member in z.namelist():
                        if not member.startswith(prefix):continue
                        relative=Path(member.removeprefix(prefix))
                        self.assertFalse(relative.is_absolute() or ".." in relative.parts)
                        out=stage/relative;out.parent.mkdir(parents=True,exist_ok=True);out.write_bytes(z.read(member))
                    manifest=call("reference.install",path=str(stage))["dataset"]
                    selectors.append({k:manifest[k] for k in ("dataset_id","version")})
                query={"kind":"binary","axes":axes,"project_database_path":str(db)}
                point=call("plot_data.query",**query)
                payload={"datasets":selectors,"filters":{"domain":"mineral","observation_kind":"measured","phase":phase},
                         "axes":[{k:a[k] for k in ("field","unit")} for a in axes],"project_query":query,"project_projection":point}
                result=call("reference.project",**payload)
                self.assertEqual((result["total"],result["plottable_total"],result["excluded_count"]),(count,eligible,count-eligible))
                self.assertIn("analytical_method_equivalence_not_established",result["warnings"])
                for row in result["rows"]:
                    for item in row["matched_axes"]:
                        self.assertEqual(item["value_kind"],"petrolab_calculated")
                        basis=item["calculation_provenance"]["molar_cation_ratio_basis"]
                        self.assertEqual(basis["unit"],"mol/mol")
                        vals={m["field"]:D(str(m["value"])) for m in item["measurements"]}
                        numerator=basis["numerator"]["oxide"]
                        c,mass=(D(2),D("101.961")) if numerator=="Al2O3" else (D(1),D("40.304"))
                        expected=vals[numerator]*c/mass/(vals["SiO2"]/D("60.083"))
                        self.assertAlmostEqual(item["value"],float(expected),places=13)
                # Same record, different analytical sets never combine to make a coordinate.
                actual=deepcopy(result["rows"][0])
                next(m for m in actual["measurements"] if m["field"]=="MgO")["method"]="LA-ICP-MS"
                with closing(open_project(db)) as conn:
                    plans=prepare_reference_axes(conn,axes)
                    self.assertTrue(all(x["status"]=="analytical_context_mismatch" for x in reference_axis_values(actual,plans)))
                panel={"id":str(uuid4()),"kind":"binary","axes":axes,"reference_layer":{k:result[k] for k in ("datasets","filters","reference_projection_sha256","project_projection_sha256")}}
                saved=call("plot_spec.save",project_database_path=str(db),name="Measured molar ratios",analysis_ids=point["input_analysis_ids"],panels=[panel],colors={})
                self.assertEqual(call("plot_spec.open",project_database_path=str(db),id=saved["id"]),saved)
                local_panel={k:v for k,v in panel.items() if k!="reference_layer"}
                local=call("plot_spec.save",project_database_path=str(db),name="Local measured ratios",analysis_ids=point["input_analysis_ids"],panels=[local_panel],colors={})
                template=call("workspace.template.save",project_database_path=str(db),name="Measured AlSi and MgSi",plot_id=local["id"])
                applied=call("workspace.template.apply",project_database_path=str(db),id=template["id"],name="Repeated ratios",analysis_ids=point["input_analysis_ids"])
                rebound=[{k:v for k,v in a.items() if k not in {"scale","manual_range"}} for a in applied["plot"]["panels"][0]["axes"]]
                self.assertEqual(rebound,axes)
                self.assertEqual(call("plot_data.query",**{**query,"axes":rebound}),point)
                path=Path(folder)/"reference.json"
                call("reference.export",**payload,reference_projection_sha256=result["reference_projection_sha256"],output_path=str(path))
                self.assertEqual(json.loads(path.read_text())["projection"],result)
