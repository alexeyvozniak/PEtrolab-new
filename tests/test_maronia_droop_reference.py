"""Maronia revised FeOt source; independently test final charge and source aliases."""
from contextlib import closing
from copy import deepcopy
from decimal import Decimal as D
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from uuid import uuid4
import json
import os
import unittest

from petrolab.formula_service import review_import_formula, review_formula, run_formula
from petrolab.import_apply import open_project, apply_import_plan
from petrolab.desktop_workflow import suggest_import_recipe, list_project_analyses
from petrolab.semantic_import import apply_semantic_decision
from petrolab.mineral_formulae import SPINEL_DROOP,ILMENITE_DROOP,calculate_mineral_formula
from petrolab.ndjson_service import handle_request
from petrolab.reference_calculated_axes import (_outside_formula_model,_resolved_droop_trial_warning,
                                                  _bridge,prepare_reference_axes,_reference_omitted_4o_components,_context)
from petrolab.reference_formula_phase import reference_phase_evidence
from petrolab.reference_library import _record
from test_recovered_science_methods import apfu, create_project

# Published measured FeO-equivalent, 10.1594/PANGAEA.922960, ordinal 1007/1008.
# Author's alternate APFU workbook linked with original source; author partition
# is calculated, and source-specific revised total Fe basis independently audited.
MT={"Al2O3":.770,"MnO":.087,"TiO2":.310,"FeOt":89.512,"MgO":.024,"Cr2O3":.575,"NiO":.030,"V2O3":1.102,"SiO2":.048,"CaO":0}
IL={"Al2O3":.059,"MnO":2.298,"TiO2":50.434,"FeOt":47.968,"MgO":.284,"Cr2O3":.066,"NiO":0,"V2O3":.569,"SiO2":.003,"CaO":.018}
CASES=[(SPINEL_DROOP,"magnetite",MT,3,4,(1.0064136663044501,1.8908526077397581),.002),
       (ILMENITE_DROOP,"ilmenite",IL,2,3,(.8776226428479315,.1125524333490159),.0006)]
# Independently typed nominal CIAAW masses and oxide stoichiometric coefficients;
# solve charge from cation-normalized moles (not the code's initial O formula).
O=D("15.999")
FACTORS={"Al2O3":("Al","26.982",2,3),"MnO":("Mn","54.938",1,1),"TiO2":("Ti","47.867",1,2),
         "FeOt":("Fe_total","55.845",1,1),"MgO":("Mg","24.305",1,1),"Cr2O3":("Cr","51.996",2,3),
         "NiO":("Ni","58.693",1,1),"V2O3":("V3+","50.942",2,3),"SiO2":("Si","28.085",1,2),
         "CaO":("Ca","40.078",1,1)}


def independent_decimal(values,target,oxygen):
    moles={};charges={}
    for oxide,value in values.items():
        element,weight,c,n=FACTORS[oxide]
        moles[element]=D(str(value))*c/(D(weight)*c+O*n)
        charges[element]=D(2*n)/c
    factor=D(target)/sum(moles.values())
    result={k:v*factor for k,v in moles.items()}
    fe=result.pop("Fe_total")
    ferric=D(2*oxygen)-sum(result[k]*charges[k] for k in result)-2*fe
    return {**result,"Fe2+":float(fe-ferric),"Fe3+":float(ferric)}


class MaroniaDroopReferenceTests(unittest.TestCase):
    def test_primary_decimal_controls_and_precise_trial_gate(self):
        for method,phase,values,target,oxygen,author,tolerance in CASES:
            result=calculate_mineral_formula(values,method)
            for atom,expected in independent_decimal(values,target,oxygen).items():
                self.assertAlmostEqual(result["apfu"][atom],float(expected),places=12)
            self.assertAlmostEqual(result["iron_partition_apfu"]["Fe2+"],author[0],delta=tolerance)
            self.assertAlmostEqual(result["iron_partition_apfu"]["Fe3+"],author[1],delta=tolerance)
            self.assertFalse(_outside_formula_model(result["warnings"],result,method))
        result=calculate_mineral_formula(MT,SPINEL_DROOP)
        warning=next(w for w in result["warnings"] if w["field"]=="cation_sum_apfu")
        self.assertAlmostEqual(warning["value"],3.9288411281308657)
        self.assertTrue(_resolved_droop_trial_warning(warning,result,SPINEL_DROOP))
        self.assertTrue(_outside_formula_model(result["warnings"])) # never bypass without evidence
        for tamper in ("partition_missing","negative_ferric","wrong_warning","wrong_trial","wrong_target","wrong_charge","wrong_sum","inconsistent_iron"):
            bad=deepcopy(result);w=deepcopy(warning)
            if tamper=="partition_missing":bad.pop("iron_partition_apfu")
            if tamper=="negative_ferric":bad["iron_partition_apfu"]["Fe3+"]=-1
            if tamper=="wrong_warning":w["value"]+=.01
            if tamper=="wrong_trial":bad["droop_diagnostics_apfu"]["initial_cation_sum"]+=.01
            if tamper=="wrong_target":bad["droop_diagnostics_apfu"]["target_cation_sum"]=4
            if tamper=="wrong_charge":
                bad["apfu"]["Ti"]+=.001;bad["apfu"]["Al"]-=.001
            if tamper=="wrong_sum":bad["cation_sum_apfu"]=4
            if tamper=="inconsistent_iron":bad["apfu"]["Fe2+"]+=.01
            self.assertFalse(_resolved_droop_trial_warning(w,bad,SPINEL_DROOP),tamper)
        self.assertTrue(_outside_formula_model(result["warnings"]+[{"kind":"outside_model_check","field":"droop_Fe3+"}],result,SPINEL_DROOP))
        invalid=calculate_mineral_formula({"MgO":85,"FeOt":1,"SiO2":1},SPINEL_DROOP)
        self.assertTrue(_outside_formula_model(invalid["warnings"],invalid,SPINEL_DROOP))

    def test_project_pinned_current_run_trial_accepted_stale_not_accepted(self):
        with TemporaryDirectory() as folder:
            db,run=create_project(Path(folder),SPINEL_DROOP,MT,"magnetite")
            with closing(open_project(db)) as conn:
                plans=prepare_reference_axes(conn,[apfu(run,"Fe2+"),apfu(run,"Fe3+")])
                self.assertTrue(all(x["reason"] is None for x in plans),plans)
            with closing(open_project(db)) as conn, conn:
                conn.execute("UPDATE measurement SET raw_token='89.5' WHERE canonical_field='FeOt'")
                stale=prepare_reference_axes(conn,[apfu(run,"Fe2+")])
                self.assertEqual(stale[0]["reason"],"project_formula_not_confirmed")

    def test_project_selected_scope_cannot_drop_positive_mgo(self):
        with TemporaryDirectory() as folder:
            root=Path(folder);source=root/"test.csv";db=root/"project.sqlite"
            source.write_text("Analysis,Mineral,FeOt (wt.%),MgO (wt.%)\nA1,magnetite,93.09,0.2\n",encoding="utf-8")
            recipe=suggest_import_recipe(source)["recipe"]
            recipe=apply_semantic_decision(source,recipe,{"role":"mineral","value":"magnetite","block_id":recipe["sections"][0]["block_id"],
                 "range":{"start_row":2,"end_row":2,"start_column":0,"end_column":3}})
            apply_import_plan(db,source,recipe)
            analysis,=list_project_analyses(db)["analyses"]
            ids=[m["measurement_id"] for m in analysis["measurement_list"] if m["field"]=="FeOt"]
            reviewed=review_formula(db,SPINEL_DROOP["method_id"],analysis["analysis_id"],ids)
            run=run_formula(db,SPINEL_DROOP["method_id"],analysis["analysis_id"],ids,reviewed["input_fingerprint"],reviewed["method_definition_fingerprint"])
            self.assertAlmostEqual(run["result_manifest"]["iron_partition_apfu"]["Fe3+"],2)
            with closing(open_project(db)) as conn:
                plans=prepare_reference_axes(conn,[apfu(run,"Fe3+")])
                self.assertEqual(plans[0]["reason"],"project_formula_unmodelled_component")

    def test_actual_revision_all_123_and_old_version_refusal(self):
        source=os.getenv("PETROLAB_MARONIA_REVISED_PACK")
        old=os.getenv("PETROLAB_MARONIA_OLD_PACK")
        workbook=os.getenv("PETROLAB_MARONIA_AUTHOR_APFU")
        if not (source and old and workbook):self.skipTest("Optional actual open revised/old packs and author APFU workbook")
        from openpyxl import load_workbook
        base=Path(source)
        manifest=json.loads((base/"manifest.json").read_text())
        selector={k:manifest[k] for k in ("dataset_id","version")}
        records=[{**_record(json.loads(line)),**selector} for line in (base/"analyses.ndjson").read_text().splitlines()]
        with open(workbook,"rb") as f:
            from hashlib import sha256
            self.assertEqual(sha256(f.read()).hexdigest(),"2312246c5fc7256e2a5c75c291aad27b00e718081f2affc8a6da566fe0787759")
        book=load_workbook(workbook,read_only=True,data_only=True)
        rows=list(book.active.values);book.close()
        authors={row[0]:dict(zip(rows[0],row)) for row in rows[1:] if isinstance(row[0],int)}
        self.assertEqual(len(records),123)
        for r in records:
            mt=r["phase"]=="magnetite"
            method,target,oxygen,tol=(SPINEL_DROOP,3,4,.002) if mt else (ILMENITE_DROOP,2,3,.0006)
            values={m["field"]:m["value"] for m in r["measurements"] if m["field"] in method["components"] and m["qualifier"] is None and m["value_kind"]=="measured"}
            proof,reason=reference_phase_evidence(r,method)
            self.assertIsNone(reason)
            self.assertEqual(proof["source_alias_proof"]["ordinal"],r["source_metadata"]["source_ordinal"])
            result=review_import_formula({"preview_id":r["source_record_id"],"measurements":[_bridge(m) for m in r["measurements"]]},method["method_id"])["preview"]
            self.assertFalse(_outside_formula_model(result["warnings"],result,method),result)
            author=authors[int(r["source_metadata"]["source_ordinal"])]
            for atom,expected in independent_decimal(values,target,oxygen).items():
                self.assertAlmostEqual(result["apfu"][atom],float(expected),places=12)
                key="V" if atom=="V3+" else atom
                self.assertAlmostEqual(result["apfu"][atom],author[key],delta=tol)
            for tampered in ({**r,"dataset_id":"unrelated"},{**r,"version":"verified-snapshot-2027-01-01"},{**r,"reference_doi":"10.1000/wrong"}):
                self.assertEqual(reference_phase_evidence(tampered,method)[1],"reference_phase_unverified")
        def call(command,**params):
            envelope=handle_request({"request_id":str(uuid4()),"protocol_version":"1.0","command":command,"payload":params})
            self.assertIn("result",envelope,envelope);return envelope["result"]
        for method,phase,values,target,oxygen,author,tol in CASES:
            with TemporaryDirectory() as folder, patch.dict(os.environ, {"PETROLAB_REFERENCE_LIBRARY_DIR":folder+"/library"}):
                db,run=create_project(Path(folder),method,values,phase)
                for path in (old,source):call("reference.install",path=str(path))
                old_manifest=json.loads((Path(old)/"manifest.json").read_text())
                old_selector={k:old_manifest[k] for k in ("dataset_id","version")}
                axes=[apfu(run,"Fe2+"),apfu(run,"Fe3+")]
                query={"kind":"binary","axes":axes,"project_database_path":str(db)}
                projected=call("plot_data.query",**query)
                payload={"filters":{"domain":"mineral","observation_kind":"measured","phase":phase},
                         "axes":[{k:a[k] for k in ("field","unit")} for a in axes],"project_query":query,"project_projection":projected}
                former=call("reference.project",**payload,datasets=[old_selector])
                self.assertEqual(former["plottable_total"],0)
                final=call("reference.project",**payload,datasets=[selector])
                count,eligible=(63,49) if phase=="magnetite" else (60,30)
                self.assertEqual((final["total"],final["plottable_total"],final["excluded_count"]),(count,eligible,count-eligible))
                self.assertEqual(final["exclusion_reasons"],{"unresolved":count-eligible}) # printed source zeros are not measured zeros
                if phase=="magnetite":
                    self.assertTrue(final["calculated_axes"]["definitions"][0]["formula_basis"]["project_droop_trial_diagnostics"][0]["final_charge_and_cation_balance_verified"])
                # Explicit source-derived FeOt evidence used; author APFU not promoted.
                for record in final["rows"]:
                    for item in record["matched_axes"]:
                        self.assertEqual(item["value_kind"],"petrolab_calculated")
                        origin=item["calculation_provenance"]["reference_phase_evidence"]
                        self.assertIn("source_alias_proof",origin)
                        iron=next(m for m in item["measurements"] if m["field"]=="FeOt")
                        self.assertEqual(iron["reported_fe_form"],"FeOt")
                        self.assertEqual(iron["source_header"],"FeO [%]")
                        self.assertIn("source_apfu_fe2_raw",iron["source_metadata"])
                if phase=="magnetite":
                    self.assertTrue(all("droop_trial_diagnostic_review" in row["matched_axes"][0]["calculation_provenance"] for row in final["rows"]))
                panel={"id":str(uuid4()),"kind":"binary","axes":axes,"reference_layer":{k:final[k] for k in ("datasets","filters","reference_projection_sha256","project_projection_sha256")}}
                saved=call("plot_spec.save",project_database_path=str(db),name="Maronia revised source",analysis_ids=projected["input_analysis_ids"],panels=[panel],colors={})
                self.assertEqual(call("plot_spec.open",project_database_path=str(db),id=saved["id"]),saved)
                path=Path(folder)/"reference.json"
                call("reference.export",**payload,datasets=[selector],reference_projection_sha256=final["reference_projection_sha256"],output_path=str(path))
                self.assertEqual(json.loads(path.read_text())["projection"],final)


    def test_explicit_unmapped_cobalt_constituent_not_silently_discarded(self):
        for token,qualifier in [("0.159",None),("0","unresolved")]:
            record={"measurements":[],"source_metadata":{"unmodeled_source_measurement":
                    {"field_original":"CoO","unit":"wt.%","raw_token":token,"qualifier":qualifier,"source_cell":"fixture"}}}
            found,=_reference_omitted_4o_components(record,("EPMA",None),SPINEL_DROOP)
            self.assertEqual(found["field_original"],"CoO")
            self.assertEqual(found["raw_token"],token)
        path=os.getenv("PETROLAB_CALERA_OLD_PACK")
        if path:
            rows=[_record(json.loads(line)) for line in (Path(path)/"analyses.ndjson").read_text().splitlines()]
            self.assertEqual(len(rows),2418)
            self.assertTrue(all(any(x.get("field_original")=="CoO" for x in _reference_omitted_4o_components(r,_context(r["measurements"][0]),SPINEL_DROOP)) for r in rows))
