"""Five literal reported oxide fields: raw values and units, not new formulae."""
from contextlib import closing
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from uuid import uuid4
import json
import os
import unittest

from petrolab.analyte_dictionary import (ADDITIONAL_REPORTED_OXIDES,DICTIONARY_VERSION,
                                         LEGACY_COMPONENTS,recognize_analyte)
from petrolab.clean_table import _mapping
from petrolab.import_recognition import mapping_for_header,_field_mapping
from petrolab.import_preview import ImportCommandError
from petrolab.import_apply import apply_import_plan,open_project
from petrolab.desktop_workflow import suggest_import_recipe,list_project_analyses
from petrolab.manual_mapping import revise_import_mappings
from petrolab.formula_service import list_formula_methods,_FORMULA_COMPOSITION_FIELDS,review_import_formula
from petrolab.mineral_formulae import SPINEL_DROOP
from petrolab.reference_calculated_axes import _reference_omitted_4o_components
from petrolab.statistics_service import _fingerprint
from petrolab.statistics_core import feature_domain
from petrolab.reference_library import ReferenceLibrary
from petrolab.ndjson_service import handle_request

ROOT=Path(__file__).resolve().parents[1]
FIELDS={"Rb2O":"Rb₂O","Cs2O":"Cs₂O","WO3":"WO₃","MoO3":"MoO₃","CoO":"CoO"}


def call(command,**params):
    envelope=handle_request({"request_id":str(uuid4()),"protocol_version":"1.0","command":command,"payload":params})
    if "error" in envelope:raise AssertionError(envelope)
    return envelope["result"]


def pack(root,dataset,version,measurements):
    path=root/(dataset+"-"+version);path.mkdir()
    row={"source_record_id":"test-source-1","source_locator":"disposable unit fixture","domain":"mineral",
         "observation_kind":"measured","phase":"spinel","phase_original":"spinel","phase_group":"spinel",
         "method":"EPMA","measurements":measurements}
    data=(json.dumps(row,ensure_ascii=False)+"\n").encode()
    manifest={"schema_version":1,"dataset_id":dataset,"version":version,"title":"Synthetic raw header regression",
              "source_url":"https://example.com/data","license":"CC-BY-4.0","license_url":"https://creativecommons.org/licenses/by/4.0/",
              "citation":"Disposable test only", "redistributable":True,"data_sha256":sha256(data).hexdigest()}
    (path/"manifest.json").write_text(json.dumps(manifest),encoding="utf-8")
    (path/"analyses.ndjson").write_bytes(data)
    return path,manifest


def measurement(field,raw,value,qualifier=None,header=None,unit="wt.%",i=1,value_kind="measured"):
    return {"field":field,"unit":unit,"raw_token":raw,"value":value,"qualifier":qualifier,
            "value_kind":value_kind,"source_cell":"A"+str(i),"source_header":header or field+" [wt.%]"}


class AdditionalRawOxidesTests(unittest.TestCase):
    def test_exact_literal_labels_only_and_explicit_units_two_import_paths(self):
        for canonical,unicode in FIELDS.items():
            for flag in (unicode.lower(),unicode,canonical):
                for unit in ("wt.%","ppm","ppb","mol%"):
                    header=f"{flag} [{unit}]"
                    recognised=recognize_analyte(header)
                    self.assertEqual((recognised["canonical_field"],recognised["unit"]),(canonical,unit))
                    for fn in (_mapping,mapping_for_header):
                        mapping,warning=fn(0,header)
                        self.assertIsNone(warning)
                        self.assertEqual((mapping["canonical_field"],mapping["unit"],mapping["source_header"]),(canonical,unit,header))
                for header in (flag,flag+" [%]",flag+" [% ]"):
                    raw,warning=mapping_for_header(0,header,context_unit="wt.%")
                    self.assertEqual(raw["target_role"],"ignore")
                    self.assertIsNone(raw["unit"])
                for unit in ("at.%","apfu","ratio"):
                    header=f"{flag} [{unit}]"
                    self.assertIsNone(_mapping(0,header)[0])
                    self.assertEqual(mapping_for_header(0,header,context_unit="wt.%")[0]["target_role"],"ignore")
        for field in ("Rb","Cs","W","Mo","Co"):
            self.assertEqual(recognize_analyte(field+" [ppm]")["canonical_field"],field)
        # A physical unit row is explicit source evidence, not inherited context.
        physical,warning=_field_mapping((("Rb₂O",),("wt.%",)),0,"Rb₂O","column",None,(2,0))
        self.assertIsNone(warning)
        self.assertEqual((physical["canonical_field"],physical["unit"],physical["source_header"]),("Rb2O","wt.%","Rb₂O"))
        self.assertEqual(physical["recognition"]["unit_evidence"],{"source_cell":"A2","raw_token":"wt.%"})
        ambiguous,_=_field_mapping((("Rb₂O",),("%",)),0,"Rb₂O","column",None,(2,0))
        self.assertEqual(ambiguous["target_role"],"ignore")
        self.assertFalse(recognize_analyte("CoOO",fuzzy=True)["automatic"])
        self.assertFalse(recognize_analyte("W03",fuzzy=True)["automatic"])

    def test_no_new_structural_formula_eligibility_or_changed_fingerprint(self):
        current={m["method_id"]:_fingerprint(m) for m in list_formula_methods()}
        self.assertEqual(len(current),38)
        self.assertEqual(current,json.loads((ROOT/"fixtures/legacy-formula-fingerprints-660c7eb.json").read_text()))
        self.assertEqual(_FORMULA_COMPOSITION_FIELDS,(frozenset(LEGACY_COMPONENTS)|{"F","Cl","OH"})-{"Total","LOI"})
        for field in ADDITIONAL_REPORTED_OXIDES:
            self.assertEqual(feature_domain({"field":field,"unit":"wt.%"}),"oxide_wt_percent")
            self.assertNotEqual(feature_domain({"field":field,"unit":"apfu"}),"apfu")
            self.assertTrue(all(field not in method["components"] for method in list_formula_methods()))
        # Positive CoO now a literal registry measurement remains explicitly
        # outside the reviewed full structural Droop comparison.
        co={**measurement("CoO","0.159",.159),"method":"EPMA","measurement_set":None}
        self.assertEqual(_reference_omitted_4o_components({"measurements":[co]},("EPMA",None),SPINEL_DROOP),[co])
        # No model becomes valid from these raw fields alone.
        with self.assertRaises(ImportCommandError):
            review_import_formula({"preview_id":"test","measurements":[{**measurement("CoO","0.159",.159),"value_status":"numeric","method":"EPMA","measurement_set":None}]},"formula.spinel.4o.droop")

    def test_ordinary_import_raw_tokens_reopen_and_manual_basis(self):
        with TemporaryDirectory() as folder:
            root=Path(folder);source=root/"test.csv";db=root/"project.sqlite"
            source.write_text("Analysis,Method,Rb₂O [wt.%],Cs2O [wt.%],WO₃ [wt.%],MoO3 [wt.%],CoO [wt.%],W [ppm],Co [ppm]\n"
                              "A1,EPMA,0.12,<0.01,80.512,6.7000000000000004E-2,0.159,12,30\n"
                              "A2,EPMA,0,ND,<LOD,0.1,,13,31\n",encoding="utf-8")
            recipe=suggest_import_recipe(source)["recipe"]
            apply_import_plan(db,source,recipe)
            rows=list_project_analyses(db)["analyses"]
            tokens=[{m["field"]:m["raw_token"] for m in row["measurement_list"]} for row in rows]
            self.assertIn({"Rb2O":"0.12","Cs2O":"<0.01","WO3":"80.512","MoO3":"6.7000000000000004E-2","CoO":"0.159","W":"12","Co":"30"},tokens)
            with closing(open_project(db)) as conn:
                saved=[dict(r) for r in conn.execute("SELECT canonical_field,unit,raw_token,source_column_name,value_status,qualifier FROM measurement ORDER BY rowid")]
                co=next(m for m in saved if m["canonical_field"]=="CoO" and m["raw_token"]=="0.159")
                self.assertEqual((co["source_column_name"],co["unit"]),("CoO [wt.%]","wt.%"))
                self.assertNotEqual(next(m for m in saved if m["canonical_field"]=="Cs2O" and m["raw_token"]=="<0.01")["value_status"],"numeric")
                self.assertNotEqual(next(m for m in saved if m["canonical_field"]=="WO3" and m["raw_token"]=="<LOD")["value_status"],"numeric")
            self.assertEqual(list_project_analyses(db)["analyses"],rows)
            # Implicit context not enough; explicit review of literal ambiguous header is valid.
            bare=root/"bare.csv";bare.write_text("Analysis,CoO,Co [ppm]\nA1,0.159,10\n",encoding="utf-8")
            base=suggest_import_recipe(bare)["recipe"]
            block=base["sections"][0]["block_id"]
            decision={"block_id":block,"source_axis":"column","source_index":1,"target":"Measurement","canonical_field":"CoO","unit":"wt.%"}
            reviewed=revise_import_mappings(bare,base,[decision])["recipe"]
            self.assertEqual(reviewed["sections"][0]["mappings"][1]["canonical_field"],"CoO")
            with self.assertRaises(ImportCommandError):revise_import_mappings(bare,base,[{**decision,"unit":"apfu"}])
            with self.assertRaises(ImportCommandError):revise_import_mappings(bare,base,[{**decision,"source_index":2}])

    def test_reference_raw_new_fields_and_explicit_unknown_zeros(self):
        with TemporaryDirectory() as folder, patch.dict(os.environ,{"PETROLAB_REFERENCE_LIBRARY_DIR":folder+"/library"}):
            root=Path(folder)
            ms=[measurement("WO3","80.512",80.512,header="   WO3   ",i=1),
                measurement("MoO3","6.7000000000000004E-2",.067,header="   MoO3  ",i=2),
                measurement("CoO","0",None,"unresolved",header="   CoO   ",i=3),
                measurement("Rb2O","0.12",.12,header="Rb₂O [wt.%]",i=4),
                measurement("Cs2O","<LOD",None,"below_detection_limit",header="Cs2O",i=5),
                measurement("W","300",300,header="W [ppm]",unit="ppm",i=6)]
            path,manifest=pack(root,"raw-oxide-fixture","v1",ms)
            installed=call("reference.install",path=str(path))["dataset"]
            self.assertEqual(installed["dictionary_version"],DICTIONARY_VERSION)
            selector={k:manifest[k] for k in ("dataset_id","version")}
            result=call("reference.query",datasets=[selector],axes=[{"field":"WO3","unit":"wt.%"},{"field":"MoO3","unit":"wt.%"}])
            row,=result["rows"]
            self.assertEqual([m["value"] for m in row["matched_axes"]],[80.512,.067])
            self.assertEqual(next(m for m in row["measurements"] if m["field"]=="CoO")["qualifier"],"unresolved")
            self.assertEqual(next(m for m in row["measurements"] if m["field"]=="Cs2O")["qualifier"],"below_detection_limit")
            self.assertEqual(next(m for m in row["measurements"] if m["field"]=="MoO3")["raw_token"],"6.7000000000000004E-2")
            for n,bad in enumerate([measurement("CoO","1",1,header="Co [wt.%]"),
                                    measurement("WO3","1",1,header="WO3 [ppm]"),
                                    measurement("MoO3","1",1,header="MoO3 [apfu]",unit="apfu")]):
                invalid,_=pack(root,"bad-oxide-"+str(n),"v1",[bad])
                with self.assertRaises(ImportCommandError):ReferenceLibrary().install(str(invalid))

    def test_old_dictionary_tagged_pack_exact_noop_conflict_and_new_version(self):
        with TemporaryDirectory() as folder, patch.dict(os.environ,{"PETROLAB_REFERENCE_LIBRARY_DIR":folder+"/library"}):
            root=Path(folder);path,manifest=pack(root,"legacy-raw-pack","v1",[measurement("MgO","5.0",5)])
            selector={k:manifest[k] for k in ("dataset_id","version")}
            with patch("petrolab.reference_library.DICTIONARY_VERSION","2026.09.3"):
                old=ReferenceLibrary().install(str(path))["dataset"]
            library=ReferenceLibrary()
            stored=library._filename(selector);initial_bytes=stored.read_bytes()
            info=library.list()["datasets"][0]
            self.assertEqual(info,old)
            no_op=library.install(str(path))
            self.assertFalse(no_op["installed"])
            self.assertEqual(no_op["dataset"],old)
            self.assertEqual(stored.read_bytes(),initial_bytes)
            # Same original bytes/manifest but a hypothetical new parser
            # rendering different normalized content must also conflict.
            from petrolab.reference_library import _record
            def rerender(obj):
                row=_record(obj)
                row["measurements"][0]["value"]=4.25
                return row
            with patch("petrolab.reference_library._record",side_effect=rerender):
                with self.assertRaises(ImportCommandError) as changed_parser:
                    library.install(str(path))
                self.assertEqual(changed_parser.exception.code,"REFERENCE_VERSION_CONFLICT")
            self.assertEqual(stored.read_bytes(),initial_bytes)
            changed=root/"changed";changed.mkdir()
            data=(path/"analyses.ndjson").read_bytes().replace(b'5.0',b'6.0').replace(b'"value": 5',b'"value": 6')
            (changed/"analyses.ndjson").write_bytes(data)
            (changed/"manifest.json").write_text(json.dumps({**manifest,"data_sha256":sha256(data).hexdigest()}))
            with self.assertRaises(ImportCommandError) as error:library.install(str(changed))
            self.assertEqual(error.exception.code,"REFERENCE_VERSION_CONFLICT")
            self.assertEqual(stored.read_bytes(),initial_bytes)
            new,_=pack(root,"legacy-raw-pack","v2",[measurement("CoO","0.159",.159)])
            installed=library.install(str(new))["dataset"]
            self.assertEqual(installed["version"],"v2")
            self.assertEqual(installed["dictionary_version"],DICTIONARY_VERSION)
            self.assertEqual(stored.read_bytes(),initial_bytes)
