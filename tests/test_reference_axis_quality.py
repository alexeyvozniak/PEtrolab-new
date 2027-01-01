"""Exact raw reference diagnostic and same scientific eligibility predicates."""
from hashlib import sha256
import unittest
from unittest.mock import patch
from petrolab.reference_library import ReferenceLibrary
from test_reference_library import row,measure,axes
import test_reference_library

class ReferenceAxisQualityTests(unittest.TestCase):
    setUp=test_reference_library.ReferenceTests.setUp
    call=test_reference_library.ReferenceTests.call
    ok=test_reference_library.ReferenceTests.ok
    stage=test_reference_library.ReferenceTests.stage
    install=test_reference_library.ReferenceTests.install

    def test_exact_status_primary_counts_and_reported_context(self):
        items=[row(i) for i in range(1,11)]
        items[1]["measurements"][3].update(field="FeO",source_header="FeO",reported_fe_form="FeO")
        items[2]["measurements"][1].update(unit="ppm")
        items[3]["measurements"][3].update(value=None,raw_token="<0.08",qualifier="below_detection_limit",detection_limit=.08)
        items[3]["measurements"].pop(1)
        items[4]["measurements"].append(measure("MgO","23",23,cell="F2"))
        items[5]["measurements"][1]["method"]="LA-ICP-MS"
        items[6]["measurements"][3].pop("reported_fe_form")
        items[7]["measurements"][3]["value_kind"]="source_derived"
        items[8]["measurements"][3].update(value=None,raw_token="?",qualifier="unresolved")
        items[9]["observation_kind"]="aggregate"
        _,sel=self.install(items)
        path=ReferenceLibrary()._filename(sel);before=sha256(path.read_bytes()).hexdigest()
        payload=dict(datasets=[sel],axes=axes("FeOt","MgO"),filters={"domain":"mineral"})
        raw=self.ok("reference.query",**payload)
        result=self.ok("reference.axis_quality",**payload,kind="binary")
        self.assertEqual((raw["total"],raw["plottable_total"]),(9,1))
        self.assertEqual((result["total"],result["eligible_axes_total"],result["plottable_total"],result["excluded_count"]),(9,1,1,8))
        self.assertEqual(result["primary_exclusion_counts"],{"other_iron_field":1,"unit_mismatch":1,"below_detection_limit":1,
                          "ambiguous":1,"analytical_context_mismatch":1,"uncertain_fe_form":1,"not_measured":1,"unresolved":1})
        self.assertEqual(result["exclusion_reason_counts"]["missing"],1)
        self.assertEqual(sum(result["primary_exclusion_counts"].values()),8)
        self.assertEqual(sum(result["exclusion_reason_counts"].values()),9)
        self.assertTrue(result["exclusion_reason_counts_overlap"])
        self.assertFalse(result["project_method_equivalence_established"])
        ds=result["dataset_counts"][0]
        self.assertEqual(ds["row_method_counts"],[{"method":"EPMA","total":9,"plottable_total":1,"excluded_count":8}])
        self.assertEqual(ds["eligible_measurement_contexts"],[{"method":"EPMA","measurement_set":None,"total":1,"plottable_total":1,"excluded_count":0}])
        self.assertEqual(ds["primary_reason_examples"]["below_detection_limit"][0]["source_record_id"],"4")
        self.assertEqual(sha256(path.read_bytes()).hexdigest(),before)
        with patch("petrolab.reference_axis_quality.MAX_DIAGNOSTIC_RECORDS",1):
            self.assertEqual(self.call("reference.axis_quality",**payload,kind="binary")["error"]["code"],"REFERENCE_AXIS_QUALITY_LIMIT")
        with patch("petrolab.reference_axis_quality.MAX_DIAGNOSTIC_BYTES",1):
            self.assertEqual(self.call("reference.axis_quality",**payload,kind="binary")["error"]["code"],"REFERENCE_AXIS_QUALITY_LIMIT")
        self.assertEqual(self.ok("reference.axis_quality",**{**payload,"filters":{"domain":"mineral","observation_kind":"aggregate"}},kind="binary")["plottable_total"],1)
        self.assertIn("error",self.call("reference.axis_quality",**payload,kind="ree_pattern"))

    def test_ternary_geometry_matches_actual_projection(self):
        records=[]
        for i,values in enumerate([(10,3,7),(0,0,0),(-1,4,3)],1):
            r=row(i)
            r["measurements"]=[measure(field,str(value),value,cell=f"{col}{i}") for col,field,value in zip(("B","C","D"),("SiO2","MgO","Al2O3"),values)]
            records.append(r)
        _,sel=self.install(records)
        payload=dict(datasets=[sel],axes=axes("SiO2","MgO","Al2O3"),filters={"domain":"mineral"})
        diagnosis=self.ok("reference.axis_quality",**payload,kind="ternary")
        self.assertEqual((diagnosis["total"],diagnosis["eligible_axes_total"],diagnosis["plottable_total"],diagnosis["excluded_count"]),(3,3,1,2))
        self.assertEqual(diagnosis["primary_exclusion_counts"],{"negative_component":1,"zero_component_sum":1})
        source=self.root/"project.csv";db=self.root/"project.sqlite"
        source.write_text("Analysis,Method,SiO2 [wt.%],MgO [wt.%],Al2O3 [wt.%]\nA,EPMA,20,10,5\n")
        recipe=self.ok("import.recipe.suggest",source_path=str(source))["recipe"]
        self.ok("import.plan.apply",source_path=str(source),recipe=recipe,project_database_path=str(db))
        catalog=self.ok("plot_data.catalog",project_database_path=str(db))["axes"]
        keys=[next(a for a in catalog if a["field"]==field and a["method"]=="EPMA") for field in ("SiO2","MgO","Al2O3")]
        q={"kind":"ternary","axes":keys,"project_database_path":str(db)};p=self.ok("plot_data.query",**q)
        result=self.ok("reference.project",**payload,project_query=q,project_projection=p)
        self.assertEqual((result["total"],result["plottable_total"],result["excluded_count"]),(diagnosis["total"],diagnosis["plottable_total"],diagnosis["excluded_count"]))
        self.assertEqual(result["rows"][0]["source_record_id"],"1")
