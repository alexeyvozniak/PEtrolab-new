"""Restored source-bound sphalerite and Ca-melilite scientific regressions."""
from contextlib import closing
from decimal import Decimal as D
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import os
import unittest
from uuid import uuid4

from petrolab.formula_service import review_import_formula
from petrolab.import_preview import ImportCommandError
from petrolab.import_apply import apply_import_plan, open_project
from petrolab.desktop_workflow import suggest_import_recipe, list_project_analyses
from petrolab.mineral_formulae import MELILITE, calculate_mineral_formula
from petrolab.ndjson_service import handle_request
from petrolab.plot_data import query_plot_data
from petrolab.reference_calculated_axes import prepare_reference_axes, reference_axis_values, _bridge
from petrolab.reference_library import _record
from petrolab.semantic_import import apply_semantic_decision
from petrolab.sphalerite_formula import SPHALERITE_S, calculate_sphalerite_ratios

# Pinto et al. (2004), Table T10, https://doi.org/10.1594/PANGAEA.779008.
# Source CC BY 3.0, exact primary sample IDs; no ND substitution.
PUBLISHED_S = [
    ("485", {"Fe":5.42,"Cu":3.88,"Zn":55.47,"Au":.05,"S":34.86}),
    ("277", {"Fe":3.90,"Cu":.17,"Zn":61.08,"Au":.19,"S":34.14,"As":.24}),
    ("278", {"Fe":2.59,"Cu":.13,"Zn":62.55,"Au":.12,"S":34.16,"Sb":.09}),
]
S_WEIGHTS = {"S":D("32.06"),"Zn":D("65.38"),"Fe":D("55.845"),"Cu":D("63.546"),
             "Au":D("196.97"),"As":D("74.922"),"Sb":D("121.76")}
# Akasaka et al. 2005 p.230, https://doi.org/10.2465/jmps.100.229.
SYNTHETIC={"SiO2":42.7,"Fe2O3":13.9,"MgO":7.6,"CaO":30.8,"Na2O":5.2}
PUBLISHED_M={"Ca":1.53,"Na":.47,"Mg":.52,"Fe3+":.49,"Si":1.99}
# Neuvonen (1956), Bulletin Geological Commission Finland 172, Table 4,
# FEAE no.39 mineral concentrate; H2O+/- excluded in our DRY method.
# https://www.geologinenseura.fi/sites/geologinenseura.fi/files/bt_172.pdf#page=19
NATURAL={"SiO2":43.12,"Al2O3":4.59,"Fe2O3":0.0,"FeO":2.13,"MnO":.09,"MgO":10.18,
         "CaO":35.75,"Na2O":2.16,"K2O":.69,"TiO2":.11,"P2O5":.14}
ATOMIC={"O":D("15.999"),"Si":D("28.085"),"Al":D("26.982"),"Fe":D("55.845"),
        "Mn":D("54.938"),"Mg":D("24.305"),"Ca":D("40.078"),"Na":D("22.990"),
        "K":D("39.098"),"Ti":D("47.867"),"P":D("30.974")}
OXIDES={"SiO2":("Si",1,2,"Si"),"Al2O3":("Al",2,3,"Al"),"Fe2O3":("Fe",2,3,"Fe3+"),
        "FeO":("Fe",1,1,"Fe2+"),"MnO":("Mn",1,1,"Mn"),"MgO":("Mg",1,1,"Mg"),
        "CaO":("Ca",1,1,"Ca"),"Na2O":("Na",2,1,"Na"),"K2O":("K",2,1,"K"),
        "TiO2":("Ti",1,2,"Ti"),"P2O5":("P",2,5,"P")}


def independent_7o(values):
    moles={}
    oxygen=D("0")
    for ox,wt in values.items():
        element,nc,no,label=OXIDES[ox]
        molecules=D(str(wt))/(ATOMIC[element]*nc+ATOMIC["O"]*no)
        moles[label]=molecules*nc
        oxygen+=molecules*no
    return {element:float(n*7/oxygen) for element,n in moles.items()}


def measurement(field,value,i,header=None,unit="wt.%"):
    qualifier="below_detection_limit" if value is None else None
    return {"field":field,"unit":unit,"raw_token":"ND" if qualifier else str(value),
            "value_status":qualifier or "numeric","qualifier":qualifier,"value":value,
            "source_header":header or ("TS [%]" if field=="S" else field+" [%]"),"source_cell":f"R{i+1}",
            "method":"WDS","measurement_set":"source fixture",
            "reported_fe_form":field if field in {"Fe","FeO","Fe2O3","FeOt","Fe2O3t"} else None,
            "value_kind":"measured"}


def reference(values,phase,group,kind="measured"):
    return {"preview_id":"test-source","source_record_id":"test-source","source_locator":"disposable fixture",
            "domain":"mineral","observation_kind":kind,"phase":phase,"phase_original":phase,"phase_group":group,
            "measurements":[measurement(field,value,i) for i,(field,value) in enumerate(values.items())]}


def apfu(run,element):
    return {"field":"apfu."+element,"unit":"APFU","method":None,"measurement_set":None,
            "formula":{**{k:run[k] for k in ("method_id","method_version","method_definition_fingerprint")},
                       "version":1,"run_ids":[run["id"]]}}


def create_project(folder, method, values, phase):
    source,db=folder/"test.csv",folder/"project.sqlite"
    source.write_text("Analysis,Mineral,"+",".join(k+" (wt.%)" for k in values)+"\nA1,"+phase+","+
                      ",".join(str(v) for v in values.values())+"\n",encoding="utf-8")
    recipe=suggest_import_recipe(source)["recipe"]
    recipe=apply_semantic_decision(source,recipe,{"role":"mineral","value":phase,
        "block_id":recipe["sections"][0]["block_id"],
        "range":{"start_row":2,"end_row":2,"start_column":0,"end_column":len(values)+1}})
    apply_import_plan(db,source,recipe)
    def call(command,**params):
        envelope=handle_request({"request_id":str(uuid4()),"protocol_version":"1.0","command":command,
                                  "payload":{"project_database_path":str(db),**params}})
        if "error" in envelope: raise AssertionError(envelope)
        return envelope["result"]
    row,=list_project_analyses(db)["analyses"]
    inputs={"method_id":method["method_id"],"analysis_id":row["analysis_id"],
            "measurement_ids":[m["measurement_id"] for m in row["measurement_list"]]}
    assert method in call("formula.methods.list")
    checked=call("formula.review",**inputs)
    run=call("formula.run",**inputs,input_fingerprint=checked["input_fingerprint"],
             method_definition_fingerprint=checked["method_definition_fingerprint"])
    assert call("formula.run.open",run_id=run["id"])==run
    return db,run


class RecoveredSphaleriteTests(unittest.TestCase):
    def test_published_atomic_ratios_without_valence_or_sites(self):
        ideal=calculate_sphalerite_ratios({"S":32.06,"Zn":65.38,"Fe":0})
        self.assertAlmostEqual(ideal["apfu"]["S"],1)
        self.assertAlmostEqual(ideal["apfu"]["Zn"],1)
        self.assertEqual(ideal["apfu"]["Fe"],0)
        self.assertNotIn("Fe2+",ideal["apfu"])
        self.assertNotIn("site_occupancy_apfu",ideal)
        for sid,values in PUBLISHED_S:
            with self.subTest(sample=sid):
                result=calculate_sphalerite_ratios(values)
                for atom,v in values.items():
                    expected=float((D(str(v))/S_WEIGHTS[atom])/(D(str(values["S"]))/S_WEIGHTS["S"]))
                    self.assertAlmostEqual(result["apfu"][atom],expected,places=13)
                self.assertEqual(result["sulfur_basis"],1)
        first=calculate_sphalerite_ratios(PUBLISHED_S[0][1])
        self.assertAlmostEqual(first["apfu"]["Zn"],.7802780408879323,places=13)
        self.assertAlmostEqual(first["apfu"]["Fe"],.08925881698519389,places=13)
        partial=calculate_sphalerite_ratios({k:v for k,v in PUBLISHED_S[0][1].items() if k not in ("Au","Cu")})
        self.assertAlmostEqual(partial["apfu"]["Zn"],first["apfu"]["Zn"],places=15)
        self.assertNotIn("Au",partial["apfu"])
        self.assertIn("Au",partial["unmodelled_optional_elements"])

    def test_censoring_and_mixed_basis_fail_closed(self):
        values=PUBLISHED_S[0][1]
        one=reference({**values,"As":None,"Co":None},"sphalerite","sulfide")
        reviewed=review_import_formula(one,SPHALERITE_S["method_id"])
        self.assertNotIn("As",reviewed["preview"]["apfu"])
        self.assertEqual({m["field"] for m in reviewed["excluded_measurements"]},{"As","Co"})
        for element in ("S","Zn"):
            for value in (None,0,-1):
                with self.subTest(element=element,value=value),self.assertRaises(ImportCommandError):
                    review_import_formula(reference({**values,element:value},"sphalerite","sulfide"),SPHALERITE_S["method_id"])
        for header in ("FeO (wt.%)","FeOt (wt.%)","Fe2O3t (wt.%)","unknown"):
            r=reference(values,"sphalerite","sulfide")
            r["measurements"][0]["source_header"]=header
            with self.subTest(header=header),self.assertRaises(ImportCommandError) as error:
                review_import_formula(r,SPHALERITE_S["method_id"])
            self.assertEqual(error.exception.code,"FORMULA_ELEMENT_BASIS_MISMATCH")
        for field,header in (("S","Ts (wt.%)"),("Zn","ZnO (wt.%)")):
            r=reference(values,"sphalerite","sulfide")
            next(m for m in r["measurements"] if m["field"]==field)["source_header"]=header
            with self.assertRaises(ImportCommandError) as error:
                review_import_formula(r,SPHALERITE_S["method_id"])
            self.assertEqual(error.exception.code,"FORMULA_ELEMENT_BASIS_MISMATCH")
        r=reference(values,"sphalerite","sulfide");r["measurements"][2]["method"]="LA-ICP-MS"
        with self.assertRaises(ImportCommandError) as error:review_import_formula(r,SPHALERITE_S["method_id"])
        self.assertEqual(error.exception.code,"FORMULA_MIXED_INPUT")
        r=reference(values,"sphalerite","sulfide");r["measurements"][2]["unit"]="ppm"
        with self.assertRaises(ImportCommandError):review_import_formula(r,SPHALERITE_S["method_id"])

    def test_project_reference_and_provenance(self):
        values=PUBLISHED_S[0][1]; selected={x:values[x] for x in ("S","Zn","Fe")}
        with TemporaryDirectory() as folder:
            db,run=create_project(Path(folder),SPHALERITE_S,selected,"sphalerite")
            point,=query_plot_data(db,"binary",[apfu(run,"Zn"),apfu(run,"Fe")])["points"]
            self.assertEqual(point["axis_inputs"][0]["sulfur_basis"],1)
            with closing(open_project(db)) as conn:
                plans=prepare_reference_axes(conn,[apfu(run,"Zn"),apfu(run,"Fe")])
                self.assertTrue(all(plan["reason"] is None for plan in plans),plans)
                matches=reference_axis_values(reference({**values,"As":None,"Co":None},"sphalerite","sulfide"),plans)
                self.assertEqual([x["status"] for x in matches],["numeric","numeric"])
                self.assertAlmostEqual(matches[0]["value"],.7802780408879323,places=13)
                self.assertAlmostEqual(matches[1]["value"],.08925881698519389,places=13)
                proof=matches[0]["calculation_provenance"]
                self.assertEqual(proof["sulfur_basis"],1)
                self.assertEqual({m["field"] for m in proof["unused_reference_element_context"]},{"Cu","Au","As","Co"})
                self.assertEqual(reference_axis_values(reference(values,"pyrite","sulfide"),plans)[0]["status"],"reference_phase_model_mismatch")

    def test_actual_reference_pack_when_available(self):
        root=os.environ.get("PETROLAB_REFERENCE_DATA_ROOT")
        if not root:self.skipTest("Restore the public verified PANGAEA pack to run this acceptance")
        p=Path(root)/"pangaea-779008"/"analyses.ndjson"
        with p.open(encoding="utf-8") as file:
            rows=[_record(json.loads(line)) for line in file]
        self.assertEqual(len(rows),36)
        for r in rows:
            checked=review_import_formula({"preview_id":r["source_record_id"],"measurements":[_bridge(m) for m in r["measurements"]]},SPHALERITE_S["method_id"])
            self.assertIn("Zn",checked["preview"]["apfu"])
        with TemporaryDirectory() as folder:
            db,run=create_project(Path(folder),SPHALERITE_S,{"S":34.86,"Zn":55.47,"Fe":5.42},"sphalerite")
            with closing(open_project(db)) as conn:
                plans=prepare_reference_axes(conn,[apfu(run,"Zn"),apfu(run,"Fe")])
                self.assertEqual(sum(all(x["status"]=="numeric" for x in reference_axis_values(r,plans)) for r in rows),36)


class RecoveredMeliliteTests(unittest.TestCase):
    def test_ideal_akermanite_gehlenite_soda(self):
        for moles,expected in [
            ({"CaO":2,"MgO":1,"SiO2":2},{"Ca":2,"Mg":1,"Si":2}),
            ({"CaO":2,"Al2O3":1,"SiO2":1},{"Ca":2,"Al":2,"Si":1}),
            ({"CaO":1,"Na2O":.5,"Al2O3":.5,"SiO2":2},{"Ca":1,"Na":1,"Al":1,"Si":2})]:
            masses={ox:D(str(n))*(ATOMIC[OXIDES[ox][0]]*OXIDES[ox][1]+ATOMIC["O"]*OXIDES[ox][2]) for ox,n in moles.items()}
            values={ox:float(mass/sum(masses.values())*100) for ox,mass in masses.items()}
            result=calculate_mineral_formula(values,MELILITE)
            for atom,number in expected.items(): self.assertAlmostEqual(result["apfu"][atom],number,places=13)
            self.assertAlmostEqual(result["cation_sum_apfu"],5)
            self.assertNotIn("site_occupancy_apfu",result)
            self.assertNotIn("end_member_mol_percent",result)

    def test_independent_published_ferric_and_natural_oxide_values(self):
        result=calculate_mineral_formula(SYNTHETIC,MELILITE)
        for atom,expected in independent_7o(SYNTHETIC).items():
            self.assertAlmostEqual(result["apfu"][atom],expected,places=13)
            self.assertAlmostEqual(result["apfu"][atom],PUBLISHED_M[atom],delta=.012)
        self.assertNotIn("Fe2+",result["apfu"])
        result=calculate_mineral_formula(NATURAL,MELILITE)
        for atom,expected in independent_7o(NATURAL).items():self.assertAlmostEqual(result["apfu"][atom],expected,places=13)
        self.assertAlmostEqual(result["apfu"]["Na"],.19199312367355487,places=12)
        self.assertGreater(abs(result["apfu"]["Na"]-.166),.02)  # historical source discrepancy
        self.assertAlmostEqual(result["oxide_sum_wt_pct"],98.96,places=12)

    def test_total_iron_source_and_missing_components(self):
        for total in ("FeOt","Fe2O3t"):
            values={k:v for k,v in SYNTHETIC.items() if k!="Fe2O3"};values[total]=13.9
            with self.assertRaises(ImportCommandError) as error:calculate_mineral_formula(values,MELILITE)
            self.assertEqual(error.exception.code,"FORMULA_UNRESOLVED_IRON")
            with self.assertRaises(ImportCommandError) as error:review_import_formula(reference(values,"melilite","melilite"),MELILITE["method_id"])
            self.assertEqual(error.exception.code,"FORMULA_UNRESOLVED_IRON")
        source=reference(SYNTHETIC,"melilite","melilite");source["measurements"][1]["source_header"]="Fe2O3* (wt.%)"
        with self.assertRaises(ImportCommandError) as error:review_import_formula(source,MELILITE["method_id"])
        self.assertEqual(error.exception.code,"FORMULA_UNRESOLVED_IRON")
        for values in ({k:v for k,v in SYNTHETIC.items() if k!="CaO"},{"SiO2":40.0,"CaO":60.0}):
            with self.assertRaises(ImportCommandError):calculate_mineral_formula(values,MELILITE)

    def test_project_and_compatible_phase_only(self):
        with TemporaryDirectory() as folder:
            db,run=create_project(Path(folder),MELILITE,SYNTHETIC,"melilite")
            graph=query_plot_data(db,"binary",[apfu(run,"Si"),apfu(run,"Fe3+")])
            self.assertEqual(graph["points"][0]["axis_inputs"][0]["oxygen_basis"],7)
            with closing(open_project(db)) as conn:
                plans=prepare_reference_axes(conn,[apfu(run,"Si"),apfu(run,"Fe3+")])
                self.assertTrue(all(plan["reason"] is None for plan in plans),plans)
                match=reference_axis_values(reference(SYNTHETIC,"melilite","melilite"),plans)
                self.assertEqual([x["status"] for x in match],["numeric","numeric"])
                self.assertEqual(match[0]["calculation_provenance"]["oxygen_basis"],7)
                for phase,group in [("monticellite","olivine"),("garnet","garnet")]:
                    self.assertEqual(reference_axis_values(reference(SYNTHETIC,phase,group),plans)[0]["status"],"reference_phase_model_mismatch")
                self.assertEqual(reference_axis_values(reference(SYNTHETIC,"melilite","melilite","aggregate"),plans)[0]["status"],
                                 "reference_calculation_requires_individual_measurement")

    def test_project_omitting_positive_total_fe(self):
        with TemporaryDirectory() as folder:
            root=Path(folder);source=root/"total.csv";database=root/"project.sqlite"
            source.write_text("Analysis,SiO2 (wt.%),CaO (wt.%),MgO (wt.%),FeO* (wt.%)\nM1,40,40,10,10\n",encoding="utf-8")
            apply_import_plan(database,source,suggest_import_recipe(source)["recipe"])
            row,=list_project_analyses(database)["analyses"]
            self.assertIn("FeOt",{m["field"] for m in row["measurement_list"]})
            payload={"project_database_path":str(database),"method_id":MELILITE["method_id"],"analysis_id":row["analysis_id"],
                "measurement_ids":[m["measurement_id"] for m in row["measurement_list"] if m["field"]!="FeOt"]}
            response=handle_request({"request_id":str(uuid4()),"protocol_version":"1.0","command":"formula.review","payload":payload})
            self.assertEqual(response["error"]["code"],"FORMULA_UNRESOLVED_IRON")
