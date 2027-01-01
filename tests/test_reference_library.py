"""Contract and entry-point checks for the independent literature packs."""
import copy
from hashlib import sha256
import io
import json
import os
import sqlite3
from contextlib import closing
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from uuid import uuid4

from petrolab.ndjson_service import serve


def measure(field, raw, value, *, cell, qualifier=None, **extra):
    return {"field":field, "unit":"wt.%", "raw_token":raw, "value":value,
            "qualifier":qualifier, "source_cell":cell, "source_header":field, **extra}


def row(i=1, **extra):
    return {"source_record_id":str(i), "source_locator":f"Table 1 row {i}",
            "phase":"phlogopite", "phase_original":"Phl", "phase_group":"mica",
            "rock":"dunite", "region":"test region", "sample":"A", "method":"EPMA",
            "reference_doi":"10.1234/fixture", "measurements":[
                measure("SiO2","40.00",40,cell="B2"),
                measure("MgO","20",20,cell="C2"),
                measure("TiO2","<0.08",None,cell="D2",qualifier="below_detection_limit",detection_limit=.08),
                measure("FeOt","5",5,cell="E2",reported_fe_form="FeOt"),
            ], **extra}


def axes(*fields):
    return [{"field":field,"unit":"wt.%"} for field in fields]


class ReferenceTests(unittest.TestCase):
    def setUp(self):
        stack = tempfile.TemporaryDirectory()
        self.addCleanup(stack.cleanup)
        self.root = Path(stack.name)
        env = patch.dict(os.environ, {"PETROLAB_REFERENCE_LIBRARY_DIR":str(self.root / "library")})
        self.addCleanup(env.stop)
        env.start()

    def call(self, operation, **payload):
        request = {"protocol_version":"1.0", "request_id":str(uuid4()), "command":operation,"payload":payload}
        out = io.StringIO()
        serve(io.StringIO(json.dumps(request) + "\n"),out)
        return json.loads(out.getvalue())

    def ok(self, operation, **payload):
        response = self.call(operation, **payload)
        self.assertIn("result",response,response)
        return response["result"]

    def stage(self, records, *, dataset_id="test-dataset", version="2026.1", raw=None, **overrides):
        staged = self.root / str(uuid4())
        staged.mkdir()
        data = "".join(json.dumps(r,ensure_ascii=False)+"\n" for r in records).encode()
        manifest = {"schema_version":1,"dataset_id":dataset_id,"version":version,"title":"Test fixture",
                    "source_url":"https://example.com/data","license":"CC-BY-4.0",
                    "license_url":"https://creativecommons.org/licenses/by/4.0/",
                    "citation":"Test publication","data_sha256":sha256(data).hexdigest(),
                    "redistributable":True,**overrides}
        if raw is not None:
            (staged / "raw").mkdir()
            (staged / "raw" / "data.tsv").write_bytes(raw)
            manifest.update(raw_filename="data.tsv",raw_sha256=sha256(raw).hexdigest())
        (staged / "manifest.json").write_text(json.dumps(manifest),encoding="utf-8")
        (staged / "analyses.ndjson").write_bytes(data)
        return staged,{"dataset_id":dataset_id,"version":version}

    def install(self, records, **kwargs):
        staged, selector = self.stage(records, **kwargs)
        result = self.ok("reference.install",path=str(staged))
        self.assertTrue(result["installed"])
        return staged,selector

    def test_install_roundtrip_and_pinned_version(self):
        staged, selector = self.install([row()],raw=b"source bytes")
        library = self.root/"library"
        installed_file, = library.glob("*.sqlite")
        first_hash = sha256(installed_file.read_bytes()).hexdigest()
        self.assertFalse(self.ok("reference.install",path=str(staged))["installed"])
        self.assertEqual(sha256(installed_file.read_bytes()).hexdigest(),first_hash)
        self.assertEqual(self.ok("reference.list")["datasets"][0]["license"],"CC-BY-4.0")
        q = self.ok("reference.query",datasets=[selector],axes=axes("TiO2", "FeOt"))
        self.assertEqual((q["total"],q["plottable_total"]),(1,0))
        result = q["rows"][0]
        self.assertEqual(result["source_locator"],"Table 1 row 1")
        self.assertEqual(result["phase_original"],"Phl")
        self.assertEqual(result["matched_axes"][0]["status"],"below_detection_limit")
        self.assertEqual(result["matched_axes"][0]["measurement"]["raw_token"],"<0.08")
        self.assertEqual(result["matched_axes"][0]["measurement"]["detection_limit"],.08)
        self.assertEqual(result["matched_axes"][1]["value"],5)
        self.assertEqual(result["matched_axes"][1]["measurement"]["reported_fe_form"],"FeOt")
        self.install([row(2)],version="2026.2")
        self.assertEqual(self.ok("reference.query",datasets=[selector])["rows"][0]["source_record_id"],"1")
        self.assertEqual(len(self.ok("reference.list")["datasets"]),2)
        change,same=self.stage([row(3)])
        reply=self.call("reference.install",path=str(change))
        self.assertEqual(reply["error"]["code"],"REFERENCE_VERSION_CONFLICT")
        self.assertEqual(sha256(installed_file.read_bytes()).hexdigest(),first_hash)
        self.assertIn("error",self.call("reference.query",datasets=[selector,{**selector,"version":"2026.2"}]))
        self.assertEqual(self.call("reference.query",datasets=[{**selector,"version":"unavailable"}])["error"]["code"],
                         "REFERENCE_DATASET_UNAVAILABLE")

    def test_atomic_reject_bad_hash_duplicates_and_invalid_measurements(self):
        bad, _ = self.stage([row()],data_sha256="0"*64)
        self.assertIn("error",self.call("reference.install",path=str(bad)))
        dup, _= self.stage([row(),row()])
        self.assertIn("error",self.call("reference.install",path=str(dup)))
        for modification in (
            {"value":0,"qualifier":"below_detection_limit","raw_token":"<0.08"},
            {"value":12}, # silent scaling
            {"field":"FeO*"}, # alias not authoritative canonical form
            {"reported_fe_form":"FeOt"}, # conflicts with SiO2
            {"value":True},
        ):
            r=row()
            r["measurements"][0].update(modification)
            p,_=self.stage([r])
            self.assertIn("error",self.call("reference.install",path=str(p)), modification)
        with_raw,_=self.stage([row()],raw=b"original")
        (with_raw/"raw"/"data.tsv").write_bytes(b"tamper")
        self.assertIn("error",self.call("reference.install",path=str(with_raw)))
        self.assertEqual(self.ok("reference.list")["datasets"],[])
        self.assertEqual(list((self.root/"library").glob(".incoming-*")),[])

    def test_filters_pagination_zero_ambiguous_context_and_separate_observations(self):
        ambiguous=row(2)
        ambiguous["measurements"].append(measure("MgO","22",22,cell="F2"))
        mismatch=row(3)
        mismatch["measurements"][1]["method"]="LA-ICP-MS"
        zero=row(4)
        zero["measurements"][1].update(raw_token="0",value=0)
        aggregate=row(5,observation_kind="aggregate",source_metadata={"analysis_kind":"mineral_average"})
        derived=row(6)
        derived["measurements"][1]["value_kind"]="source_derived"
        no_fe=row(7)
        no_fe["measurements"][3].pop("reported_fe_form")
        _,selector=self.install([row(),ambiguous,mismatch,zero,aggregate,derived,no_fe])
        q=self.ok("reference.query",datasets=[selector],axes=axes("SiO2","MgO"))
        self.assertEqual((q["total"],q["plottable_total"]),(6,3))
        self.assertEqual([x["matched_axes"][1]["status"] for x in q["rows"]],
                         ["numeric","ambiguous","analytical_context_mismatch","numeric","not_measured","numeric"])
        self.assertEqual(q["rows"][3]["matched_axes"][1]["value"],0)
        alt=self.ok("reference.query",datasets=[selector],filters={"observation_kind":"aggregate"})
        self.assertEqual([x["source_record_id"] for x in alt["rows"]],["5"])
        page=self.ok("reference.query",datasets=[selector],filters={"phase":"phlogopite"},limit=2,offset=2)
        self.assertEqual([x["source_record_id"] for x in page["rows"]],["3","4"])
        fe=self.ok("reference.query",datasets=[selector],axes=axes("FeOt"))
        self.assertEqual(fe["rows"][-1]["matched_axes"][0]["status"],"uncertain_fe_form")
        self.assertEqual(fe["plottable_total"],5)
        self.assertEqual(self.ok("reference.query",datasets=[selector],axes=[{"field":"FeO","unit":"wt.%"}])["plottable_total"],0)

    def test_unknown_granularity_and_stale_layout_review_never_mix_or_rewrite(self):
        source=self.root/"project.csv";db=self.root/"project.sqlite"
        source.write_text("Analysis,Method,SiO2 [wt.%],MgO [wt.%]\nQA,EPMA,40,22\n")
        self.ok("import.plan.apply",source_path=str(source),recipe=self.ok("import.recipe.suggest",source_path=str(source))["recipe"],project_database_path=str(db))
        _,selector=self.install([row(),row(2,observation_kind="unknown",measurements=[measure("SiO2","39",39,cell="B3",value_kind="measured"),measure("MgO","21",21,cell="C3",value_kind="measured")])])
        keys=self.ok("plot_data.catalog",project_database_path=str(db))["axes"]
        query={"kind":"binary","axes":[next(a for a in keys if a["field"]==f) for f in ("SiO2","MgO")],"project_database_path":str(db)}
        projected=self.ok("plot_data.query",**query)
        default=dict(datasets=[selector],axes=axes("SiO2","MgO"),project_query=query,project_projection=projected)
        ordinary=self.ok("reference.project",**default,filters={"domain":"mineral"})
        separate=self.ok("reference.project",**default,filters={"domain":"mineral","observation_kind":"unknown"})
        self.assertEqual((ordinary["total"],separate["total"],separate["plottable_total"]),(1,1,1))
        self.assertEqual(separate["rows"][0]["source_record_id"],"2")
        self.assertIn("reference_observation_granularity_unknown",separate["warnings"])
        self.assertNotIn("reference_observation_granularity_unknown",ordinary["warnings"])
        layer={k:separate[k] for k in ("datasets","filters","reference_projection_sha256","project_projection_sha256")}
        panel={"id":str(uuid4()),"kind":"binary","axes":query["axes"],"reference_layer":layer}
        saved=self.ok("plot_spec.save",project_database_path=str(db),name="Old reference layer",analysis_ids=projected["input_analysis_ids"],panels=[panel],colors={})
        stale=copy.deepcopy(saved);stale["panels"][0]["reference_layer"]["reference_projection_sha256"]="0"*64
        with closing(sqlite3.connect(db)) as conn, conn:conn.execute("UPDATE plot_specification SET definition_json=? WHERE id=?",(json.dumps(stale),saved["id"]))
        before=sha256(db.read_bytes()).hexdigest()
        self.assertEqual(self.call("plot_spec.open",project_database_path=str(db),id=saved["id"])["error"]["code"],"REFERENCE_PROJECTION_INVALID")
        review=self.ok("plot_spec.review_reference",project_database_path=str(db),id=saved["id"])
        self.assertFalse(review["persisted"]);self.assertEqual(review["proposal"],saved);self.assertEqual(review["panels"][0]["old_reference_sha256"],"0"*64)
        self.assertEqual(review["original"]["panels"][0]["reference_layer"],stale["panels"][0]["reference_layer"])
        self.assertEqual(sha256(db.read_bytes()).hexdigest(),before)
        fresh=self.ok("plot_spec.save",project_database_path=str(db),name="Reviewed copy",analysis_ids=projected["input_analysis_ids"],panels=[panel],colors={})
        self.assertEqual(self.ok("plot_spec.open",project_database_path=str(db),id=fresh["id"]),fresh)
        self.assertEqual(len(self.ok("plot_spec.list",project_database_path=str(db))),2)
        self.assertEqual(self.call("plot_spec.open",project_database_path=str(db),id=saved["id"])["error"]["code"],"REFERENCE_PROJECTION_INVALID")
        self.install([row(3)],dataset_id=selector["dataset_id"],version="2027.2")
        from petrolab.reference_library import ReferenceLibrary
        ReferenceLibrary()._filename(selector).unlink()
        unavailable=self.ok("plot_spec.review_reference",project_database_path=str(db),id=saved["id"])
        self.assertIsNone(unavailable["proposal"]);self.assertIn("review_error",unavailable)
        self.assertEqual(unavailable["original"]["panels"][0]["reference_layer"]["datasets"],[selector])

    def test_shared_coordinates_real_project_and_no_project_writes(self):
        source=self.root/"project.csv"
        source.write_text("Analysis,Method,SiO2 [wt.%],MgO [wt.%],Al2O3 [wt.%]\nA,EPMA,20,10,5\nB,EPMA,30,15,10\n")
        db=self.root/"project.sqlite"
        recipe=self.ok("import.recipe.suggest",source_path=str(source))["recipe"]
        self.ok("import.plan.apply",source_path=str(source),recipe=recipe,project_database_path=str(db))
        catalog=self.ok("plot_data.catalog",project_database_path=str(db))["axes"]
        keys=[next(a for a in catalog if a["field"]==field and a["method"]=="EPMA")
              for field in ["SiO2","MgO"]]
        query={"kind":"binary","axes":keys,"project_database_path":str(db)}
        project=self.ok("plot_data.query",**query)
        before=sha256(db.read_bytes()).hexdigest()
        _,selector=self.install([row(),row(2,measurements=[measure("SiO2","<40",None,cell="A2",qualifier="below_detection_limit",detection_limit=40)])])
        result=self.ok("reference.project",datasets=[selector],filters={"domain":"mineral"},axes=axes("SiO2","MgO"),
                       project_query=query,project_projection=project)
        self.assertEqual((result["total"],result["plottable_total"],result["excluded_count"]),(2,1,1))
        self.assertEqual(result["project_projection_sha256"],project["projection_sha256"])
        self.assertEqual([p["analysis_id"] for p in result["project_points"]],[p["analysis_id"] for p in project["points"]])
        self.assertEqual([p["values"] for p in result["project_points"]],[p["values"] for p in project["points"]])
        self.assertAlmostEqual(result["rows"][0]["u"],1)
        self.assertAlmostEqual(result["rows"][0]["v"],1)
        midpoint=next(p for p in result["project_points"] if p["values"][0]==30)
        self.assertAlmostEqual(midpoint["u"],.5)
        self.assertAlmostEqual(midpoint["v"],.5)
        self.assertEqual(sha256(db.read_bytes()).hexdigest(),before)
        self.assertEqual(self.ok("plot_data.query",**query),project)
        spoofed={**project,"points":[{}],"projection_sha256":project["projection_sha256"]}
        self.assertEqual(self.ok("reference.project",datasets=[selector],filters={"domain":"mineral"},axes=axes("SiO2","MgO"),
                                 project_query=query,project_projection=spoofed),result)
        stale={**project,"projection_sha256":"0"*64}
        self.assertEqual(self.call("reference.project",datasets=[selector],filters={"domain":"mineral"},axes=axes("SiO2","MgO"),
                                   project_query=query,project_projection=stale)["error"]["code"],
                         "REFERENCE_PROJECTION_INVALID")
        self.assertIn("error",self.call("reference.project",datasets=[selector],filters={"domain":"mineral"},axes=axes("FeOt","MgO"),
                                        project_query=query,project_projection=project))
        layer={k:result[k] for k in ("datasets","filters","reference_projection_sha256","project_projection_sha256")}
        panel={"id":str(uuid4()),"kind":"binary","axes":keys,"reference_layer":layer}
        saved=self.ok("plot_spec.save",project_database_path=str(db),name="Reference comparison",
                      analysis_ids=project["input_analysis_ids"],panels=[panel],colors={})
        self.assertEqual(saved["schema_version"],10)
        self.assertEqual(self.ok("plot_spec.open",project_database_path=str(db),id=saved["id"]),saved)
        # Reopening with a newer installed reference version keeps the old pinned selection.
        self.install([row(3)],version="2026.2")
        self.assertEqual(self.ok("plot_spec.open",project_database_path=str(db),id=saved["id"]),saved)
        path=self.root/"provenance.json"
        exported=self.ok("reference.export",datasets=[selector],filters={"domain":"mineral"},axes=axes("SiO2","MgO"),
                         project_query=query,project_projection=project,reference_projection_sha256=result["reference_projection_sha256"],
                         output_path=str(path))
        self.assertEqual(exported["sha256"],sha256(path.read_bytes()).hexdigest())
        manifest=json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(manifest["projection"],result)
        self.assertEqual(manifest["projection"]["dataset_metadata"][0]["license"],"CC-BY-4.0")
        self.assertIs(result["exportable"],True)
        self.assertEqual(result["export_blockers"],[])
        self.assertEqual(self.call("reference.export",datasets=[selector],filters={"domain":"mineral"},axes=axes("SiO2","MgO"),
                                   project_query=query,project_projection=project,reference_projection_sha256=result["reference_projection_sha256"],
                                   output_path=str(path))["error"]["code"],"EXPORT_FILE_EXISTS")
        self.assertIn("error",self.call("workspace.template.save",project_database_path=str(db),
                                       name="Unsupported template",plot_id=saved["id"]))
        self.assertEqual(self.call("reference.project",datasets=[selector],axes=axes("SiO2","MgO"),
                                   project_query=query,project_projection=project)["error"]["code"],
                         "REFERENCE_DOMAIN_REQUIRED")
        self.assertEqual(result["domain_scope"]["unverified_count"],2)
        self.assertIn("project_domain_unverified",result["warnings"])
        _, restricted = self.install([row(4)],dataset_id="license-unknown",license="Unknown open license")
        restricted_result=self.ok("reference.project",datasets=[restricted],filters={"domain":"mineral"},
                                  axes=axes("SiO2","MgO"),project_query=query,project_projection=project)
        self.assertIs(restricted_result["exportable"],False)
        self.assertEqual(restricted_result["export_blockers"],[{**restricted,"reason":"license_unverified_for_redistribution"}])
        _, forged = self.install([row(5)],dataset_id="license-spoof",license="CC-BY-4.0",license_url="https://example.com/false-license")
        forged_result=self.ok("reference.project",datasets=[forged],filters={"domain":"mineral"},axes=axes("SiO2","MgO"),project_query=query,project_projection=project)
        self.assertIs(forged_result["exportable"],False)
        self.assertEqual(forged_result["export_blockers"],[{**forged,"reason":"license_unverified_for_redistribution"}])
        self.assertEqual(self.call("reference.export",datasets=[restricted],filters={"domain":"mineral"},
                                   axes=axes("SiO2","MgO"),project_query=query,project_projection=project,
                                   reference_projection_sha256=restricted_result["reference_projection_sha256"],
                                   output_path=str(self.root/"unlicensed.json"))["error"]["code"], "REFERENCE_EXPORT_LICENSE")
        self.assertFalse((self.root/"unlicensed.json").exists())
        with patch("petrolab.reference_library.MAX_OVERLAY",0):
            self.assertEqual(self.call("reference.project",datasets=[selector],filters={"domain":"mineral"},axes=axes("SiO2","MgO"),
                                       project_query=query,project_projection=project)["error"]["code"],
                             "REFERENCE_OVERLAY_LIMIT")
        one=project["points"][0]["analysis_id"]
        self.ok("project.rocks.analysis_domain.save",project_database_path=str(db),analysis_id=one,
                domain="whole-rock",author="test scientist",basis="verified bulk assay",expected_revision=0)
        self.assertEqual(self.call("reference.project",datasets=[selector],filters={"domain":"mineral"},
                                   axes=axes("SiO2","MgO"),project_query=query,project_projection=project)["error"]["code"],
                         "REFERENCE_DOMAIN_MISMATCH")
        self.assertIn("error", self.call("plot_spec.open",project_database_path=str(db),id=saved["id"]))

    def test_patterns_use_existing_reference_ppm_and_ppb_with_gaps(self):
        source=self.root/"trace.csv"
        source.write_text("Analysis,Method,La [ppm],Ce [ppm],Pr [ppm],Nd [ppm]\nA,LA-ICP-MS,2,4,0.5,2\n")
        db=self.root/"trace.sqlite"
        recipe=self.ok("import.recipe.suggest",source_path=str(source))["recipe"]
        self.ok("import.plan.apply",source_path=str(source),recipe=recipe,project_database_path=str(db))
        catalog=self.ok("plot_data.catalog",project_database_path=str(db))["axes"]
        keys=[next(a for a in catalog if a["field"]==field and a["method"]=="LA-ICP-MS")
              for field in ["La","Ce","Pr","Nd"]]
        def m(field,raw,value,cell,unit="ppm",**extra):
            return {**measure(field,raw,value,cell=cell,**extra),"unit":unit}
        observed=row(1,method="LA-ICP-MS",measurements=[
            m("La","3000",3000,"A2",unit="ppb"),
            m("Ce","<0.04",None,"B2",qualifier="below_detection_limit",detection_limit=.04),
            m("Pr","8",8,"C2"),m("Pr","8000",8000,"D2",unit="ppb"),
            m("Nd","0",0,"E2"),
        ])
        mixed=row(2,method="LA-ICP-MS",measurements=[
            m("La","3",3,"B2"),m("Nd","2",2,"C2",method="SIMS")
        ])
        _,selector=self.install([observed,mixed])
        for kind in ("ree_pattern","spider"):
            query={"kind":kind,"axes":keys,"project_database_path":str(db)}
            project=self.ok("plot_data.query",**query)
            if kind=="ree_pattern":
                self.assertIn("chondrite",project["normalization"]["label"].lower())
            else:
                self.assertIn("mantle",project["normalization"]["label"].lower())
            before=sha256(db.read_bytes()).hexdigest()
            result=self.ok("reference.project",datasets=[selector],filters={"domain":"mineral"},
                           axes=[{k:a[k] for k in ("field","unit")} for a in keys],
                           project_query=query,project_projection=project)
            self.assertEqual((result["total"],result["plottable_total"],result["excluded_count"]),(2,1,1))
            self.assertEqual(result["normalization"],project["normalization"])
            vertices=result["rows"][0]["vertices"]
            expected=3/project["normalization"]["concentrations"]["La"]
            self.assertAlmostEqual(vertices[0]["ratio"],expected)
            self.assertEqual([x["status"] for x in vertices],
                             ["numeric","below_detection_limit","duplicate_measurements","nonpositive"])
            self.assertTrue(all(x["ratio"] is None and x["v"] is None for x in vertices[1:]))
            self.assertEqual(vertices[0]["measurements"][0]["unit"],"ppb")
            self.assertEqual(sha256(db.read_bytes()).hexdigest(),before)
            layer={k:result[k] for k in ("datasets","filters","reference_projection_sha256","project_projection_sha256")}
            panel={"id":str(uuid4()),"kind":kind,"axes":keys,"reference_layer":layer}
            saved=self.ok("plot_spec.save",project_database_path=str(db),name=kind,
                          analysis_ids=project["input_analysis_ids"],panels=[panel],colors={})
            self.assertEqual(self.ok("plot_spec.open",project_database_path=str(db),id=saved["id"]),saved)


    def test_exact_pack_duplicates_and_tamper_detected(self):
        _,sel1=self.install([row()],dataset_id="pack-one",raw=b"source bytes")
        _,sel2=self.install([row()],dataset_id="pack-two",raw=b"source bytes")
        self.assertEqual(self.call("reference.query",datasets=[sel1,sel2])["error"]["code"],
                         "REFERENCE_DATASET_DUPLICATE")
        from petrolab.reference_library import ReferenceLibrary
        target=ReferenceLibrary()._filename(sel1)
        with closing(sqlite3.connect(target)) as db, db:
            db.execute("UPDATE reference_measurement SET value=1 WHERE field='MgO'")
        self.assertEqual(self.call("reference.query",datasets=[sel1])["error"]["code"],"REFERENCE_DATASET_INVALID")
        listed=self.ok("reference.list")
        self.assertEqual([x["dataset_id"] for x in listed["datasets"]],["pack-two"])
        self.assertIn(target.name,listed["unavailable"])
        with patch("petrolab.reference_library.MAX_RESPONSE_BYTES",10):
            self.assertEqual(self.call("reference.query",datasets=[sel2])["error"]["code"],"REFERENCE_RESULT_LIMIT")
