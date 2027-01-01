"""Actual service integration for calculated literature axes; no real user data."""
from copy import deepcopy
from hashlib import sha256
import io
import json
import os
from pathlib import Path
import sqlite3
from contextlib import closing
import tempfile
import unittest
from unittest.mock import patch
from uuid import uuid4

from petrolab.mineral_formulae import MICA_11
from petrolab.ndjson_service import serve
from petrolab.reference_library import ReferenceLibrary
from petrolab.semantic_import import apply_semantic_decision
from test_reference_calculated_axes import apfu, reference
from test_reference_major_staging import RAW, a as adapter


class ReferenceCalculatedServiceTests(unittest.TestCase):
    def setUp(self):
        stack = tempfile.TemporaryDirectory()
        self.addCleanup(stack.cleanup)
        self.root = Path(stack.name)
        env = patch.dict(os.environ, {"PETROLAB_REFERENCE_LIBRARY_DIR": str(self.root / "library")})
        self.addCleanup(env.stop)
        env.start()

    def call(self, operation, **payload):
        request = {"protocol_version": "1.0", "request_id": str(uuid4()), "command": operation, "payload": payload}
        out = io.StringIO()
        serve(io.StringIO(json.dumps(request) + "\n"), out)
        return json.loads(out.getvalue())

    def ok(self, operation, **payload):
        response = self.call(operation, **payload)
        self.assertIn("result", response, response)
        return response["result"]

    def real_phlogopite(self):
        manifest, records = adapter.stage_pangaea(RAW)
        stage = self.root / str(uuid4())
        adapter.write_pack(stage, RAW, "PANGAEA.772275.tab", manifest, records)
        result = self.ok("reference.install", path=str(stage))["dataset"]
        selector = {k: result[k] for k in ("dataset_id", "version")}
        return selector, stage

    def stage(self, rows, dataset_id="synthetic-mica-axes"):
        stage = self.root / str(uuid4())
        stage.mkdir()
        data = "".join(json.dumps({"phase_original": r["phase"], **r}, ensure_ascii=False) + "\n"
                       for r in rows).encode("utf-8")
        manifest = {"schema_version": 1, "dataset_id": dataset_id, "version": "fixture",
                    "title": "Synthetic test data, not a publication", "source_url": "https://example.com/data",
                    "license": "CC-BY-4.0", "license_url": "https://creativecommons.org/licenses/by/4.0/",
                    "citation": "Synthetic test only", "redistributable": True, "data_sha256": sha256(data).hexdigest()}
        (stage / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
        (stage / "analyses.ndjson").write_bytes(data)
        installed = self.ok("reference.install", path=str(stage))["dataset"]
        return {k: installed[k] for k in ("dataset_id", "version")}

    def import_csv(self, csv_text, confirmed_phase=None):
        source = self.root / (str(uuid4()) + ".csv")
        db = self.root / (str(uuid4()) + ".sqlite")
        source.write_text(csv_text, encoding="utf-8")
        recipe = self.ok("import.recipe.suggest", source_path=str(source))["recipe"]
        if confirmed_phase:
            recipe=apply_semantic_decision(source,recipe,{"role":"mineral","value":confirmed_phase,"block_id":recipe["sections"][0]["block_id"],"range":{"start_row":2,"end_row":2,"start_column":0,"end_column":len(csv_text.splitlines()[0].split(","))-1}})
        self.ok("import.plan.apply", source_path=str(source), recipe=recipe, project_database_path=str(db))
        return db, source

    def compound_project(self, iron="FeOt"):
        # Synthetic Kandalaksha-like major-element rows, precision chosen for
        # an independent equal-moles Mg# test; not Алексей's own analyses.
        value = "35.922" if iron == "FeOt" else "17.961"
        db, source = self.import_csv(
            f"Analysis,Method,TiO2 [wt.%],MgO [wt.%],{iron} [wt.%]\n"
            f"Synthetic-KL1,EPMA,2.1,20.152,{value}\n"
            "Synthetic-KL2,EPMA,3.8,24.3,5.3\n")
        return db, source, self.compound_query(db, iron)

    def compound_query(self, db, iron):
        catalog = self.ok("plot_data.catalog", project_database_path=str(db))["axes"]
        mg, fe, ti = [next(x for x in catalog if x["field"] == field)
                      for field in ("MgO", iron, "TiO2")]
        calculated = {**mg, "field": "Mg# (FeOt, total Fe)" if iron == "FeOt" else "Mg# (FeO)",
                      "unit": "mol.%", "calculation": {"operation": "mg_number", "version": 1,
                                                       "operands": [mg, fe]}}
        return {"kind": "binary", "axes": [calculated, ti], "project_database_path": str(db)}

    def payload(self, selector, query, projection, **filters):
        return {"datasets": [selector], "filters": {"domain": "mineral", "observation_kind": "measured",
                                                     "phase": "phlogopite", **filters},
                "axes": [{k: axis[k] for k in ("field", "unit")} for axis in query["axes"]],
                "project_query": query, "project_projection": projection}

    @staticmethod
    def measurements(db):
        with closing(sqlite3.connect(db)) as connection, connection:
            return connection.execute("SELECT * FROM measurement ORDER BY measurement_id").fetchall()

    def save_and_export(self, query, source_projection, ref_projection, payload):
        db = query["project_database_path"]
        layer = {k: ref_projection[k] for k in ("datasets", "filters", "reference_projection_sha256",
                                                "project_projection_sha256")}
        panel = {"id": str(uuid4()), "kind": query["kind"], "axes": query["axes"], "reference_layer": layer}
        saved = self.ok("plot_spec.save", project_database_path=db, name="Calculated reference " + str(uuid4()),
                        analysis_ids=source_projection["input_analysis_ids"], panels=[panel], colors={})
        self.assertEqual(saved["schema_version"], 10)
        self.assertEqual(self.ok("plot_spec.open", project_database_path=db, id=saved["id"]), saved)
        output = self.root / (str(uuid4()) + ".json")
        result = self.ok("reference.export", **payload, reference_projection_sha256=ref_projection["reference_projection_sha256"],
                         output_path=str(output))
        self.assertEqual(result["sha256"], sha256(output.read_bytes()).hexdigest())
        exported = json.loads(output.read_text(encoding="utf-8"))
        self.assertEqual(exported["projection"], ref_projection)
        self.assertEqual(exported["project_axes"], query["axes"])
        return saved

    def test_real_pangaea_mg_total_ti_and_reproducibility(self):
        selector, stage = self.real_phlogopite()
        db, source, query = self.compound_project()
        project = self.ok("plot_data.query", **query)
        self.assertAlmostEqual(next(p["values"][0] for p in project["points"] if p["values"][1] == 2.1), 50)
        payload = self.payload(selector, query, project)
        original_db_hash = sha256(db.read_bytes()).hexdigest()
        source_hash = sha256(source.read_bytes()).hexdigest()
        pack = ReferenceLibrary()._filename(selector)
        pack_hash = sha256(pack.read_bytes()).hexdigest()
        original_measurements = self.measurements(db)
        result = self.ok("reference.project", **payload)
        self.assertEqual((result["total"], result["plottable_total"], result["excluded_count"]), (5, 1, 4))
        self.assertEqual(result["exclusion_reasons"], {"below_detection_limit": 4})
        self.assertEqual([x["reason"] for x in result["exclusions"]], ["below_detection_limit"]*4)
        self.assertEqual(result["calculated_axes"]["version"], "1.0.0")
        self.assertEqual(result["calculated_axes"]["definitions"][0]["axis_definition"], query["axes"][0])
        plotted, = result["rows"]
        mg, titanium = plotted["matched_axes"]
        expected = 100 * (24.53 / 40.304) / (24.53 / 40.304 + 2.58 / 71.844)
        self.assertAlmostEqual(mg["value"], expected)
        self.assertEqual(mg["unit"], "mol.%")
        self.assertEqual(mg["value_kind"], "petrolab_calculated")
        self.assertEqual(mg["calculation_provenance"]["basis"], "molar_Mg_over_Mg_plus_total_Fe")
        self.assertEqual([m["field"] for m in mg["measurements"]], ["MgO", "FeOt"])
        self.assertEqual(titanium["measurement"]["raw_token"], "0.08")
        self.assertEqual(titanium["value_kind"], "measured")
        published, = [m for m in plotted["measurements"] if m["field"] == "Mg#"]
        self.assertEqual((published["value"], published["unit"], published["value_kind"]), (.944, "ratio", "source_derived"))
        self.assertTrue(all(ex["matched_axes"][0]["status"] == "numeric" and
                            ex["matched_axes"][1]["measurements"][0]["raw_token"] == "<0.08" and
                            ex["matched_axes"][1]["value"] is None for ex in result["exclusions"]))
        self.assertEqual(sha256(db.read_bytes()).hexdigest(), original_db_hash)
        self.assertEqual(sha256(pack.read_bytes()).hexdigest(), pack_hash)
        self.assertEqual(self.ok("plot_data.query", **query), project)
        saved = self.save_and_export(query, project, result, payload)
        self.assertEqual(self.measurements(db), original_measurements)
        self.assertEqual(sha256(source.read_bytes()).hexdigest(), source_hash)
        self.assertEqual(sha256(pack.read_bytes()).hexdigest(), pack_hash)
        self.assertEqual((stage / "raw" / "PANGAEA.772275.tab").read_bytes(), RAW)
        stale = {**payload, "project_projection": {**project, "projection_sha256": "0"*64}}
        self.assertEqual(self.call("reference.project", **stale)["error"]["code"], "REFERENCE_PROJECTION_INVALID")
        deceptive = {**payload, "axes": [{"field": "Mg# (FeO)", "unit": "mol.%"}, payload["axes"][1]]}
        self.assertEqual(self.call("reference.project", **deceptive)["error"]["code"], "REFERENCE_PROJECTION_UNSUPPORTED")
        self.assertIn("error", self.call("reference.query", datasets=[selector], axes=payload["axes"]))
        with patch("petrolab.reference_library.MAX_OVERLAY", 4):
            self.assertEqual(self.call("reference.project", **payload)["error"]["code"], "REFERENCE_OVERLAY_LIMIT")
        self.assertEqual(self.ok("plot_spec.open", project_database_path=str(db), id=saved["id"]), saved)

    def test_ferrous_is_not_total_and_legacy_wrong_header_rejected(self):
        selector, _ = self.real_phlogopite()
        db, source, query = self.compound_project("FeO")
        project = self.ok("plot_data.query", **query)
        self.assertAlmostEqual(next(p["values"][0] for p in project["points"] if p["values"][1] == 2.1), 200 / 3)
        payload = self.payload(selector, query, project)
        result = self.ok("reference.project", **payload)
        self.assertEqual((result["total"], result["plottable_total"]), (5, 0))
        self.assertEqual(result["exclusion_reasons"], {"iron_basis_mismatch": 5})
        # Emulate an old mis-mapped header on an explicitly synthetic database.
        with closing(sqlite3.connect(db)) as conn, conn:
            conn.execute("UPDATE measurement SET source_column_name='FeO* [wt.%]' WHERE canonical_field='FeO'")
        self.assertEqual(self.ok("plot_data.query", **query), project)  # legacy engine did not inspect the header
        reply = self.call("reference.project", **payload)
        self.assertEqual(reply["error"]["code"], "REFERENCE_IRON_FORM_UNCONFIRMED")

    def test_no_calculation_on_averages_unapproved_ratio_or_mixed_context(self):
        selector, _ = self.real_phlogopite()
        db, _, query = self.compound_project()
        project = self.ok("plot_data.query", **query)
        self.assertEqual(self.call("reference.project", **self.payload(selector, query, project, observation_kind="aggregate"))[
            "error"]["code"], "REFERENCE_CALCULATION_UNSUPPORTED")
        mg, fe = query["axes"][0]["calculation"]["operands"]
        ratio = {**mg, "field": "MgO / FeOt", "unit": "ratio",
                 "calculation": {"operation": "ratio", "version": 1, "operands": [mg, fe]}}
        other = {**query, "axes": [ratio, query["axes"][1]]}
        other_project = self.ok("plot_data.query", **other)
        reply = self.call("reference.project", **self.payload(selector, other, other_project))
        self.assertEqual(reply["error"]["code"], "REFERENCE_CALCULATION_UNSUPPORTED")
        self.assertEqual(reply["error"]["details"]["axes"][0]["reason"], "reference_calculation_unsupported")
        with closing(sqlite3.connect(db)) as conn, conn:
            conn.execute("UPDATE measurement SET method='LA-ICP-MS' WHERE canonical_field='TiO2'")
        mixed_query = self.compound_query(db, "FeOt")
        mixed_project = self.ok("plot_data.query", **mixed_query)
        self.assertEqual(self.call("reference.project", **self.payload(selector, mixed_query, mixed_project))[
            "error"]["code"], "REFERENCE_PROJECT_CONTEXT_MISMATCH")

    def test_apfu_exact_confirmed_model_scope_and_saved_provenance(self):
        values = dict(SiO2=43.1988668773, Al2O3=12.220, MgO=28.9780325653, K2O=11.2874891553,
                      FeO=0, Fe2O3=0, F=0, Cl=0)
        db, source = self.import_csv("Analysis,Method," + ",".join(f"{name} [wt.%]" for name in values)
                                     + "\nSynthetic-mica,EPMA," + ",".join(map(str, values.values())) + "\n",confirmed_phase="phlogopite")
        analysis, = self.ok("project.analyses.list", project_database_path=str(db))["analyses"]
        ids = [m["measurement_id"] for m in analysis["measurement_list"]]
        args = {"project_database_path": str(db), "method_id": MICA_11["method_id"],
                "analysis_id": analysis["analysis_id"], "measurement_ids": ids}
        reviewed = self.ok("formula.review", **args)
        run = self.ok("formula.run", **args, input_fingerprint=reviewed["input_fingerprint"],
                      method_definition_fingerprint=reviewed["method_definition_fingerprint"])
        query = {"kind": "binary", "axes": [apfu(run, "Mg"), apfu(run, "Si")], "project_database_path": str(db)}
        project = self.ok("plot_data.query", **query)
        exact = reference(values)
        extra = reference({**values, "TiO2": 2})
        extra.update(source_record_id="extra", source_locator="Synthetic row 2")
        wrong = reference({**{k: v for k, v in values.items() if k not in {"FeO", "Fe2O3"}}, "FeOt": 4})
        wrong.update(source_record_id="wrong", source_locator="Synthetic row 3")
        different = reference(values)
        different.update(source_record_id="wrong-phase",source_locator="Synthetic row 4",phase="garnet",phase_original="garnet",phase_group="garnet")
        selector = self.stage([exact, extra, wrong, different])
        payload = self.payload(selector, query, project)
        original = sha256(db.read_bytes()).hexdigest()
        result = self.ok("reference.project", **payload)
        self.assertEqual((result["total"], result["plottable_total"], result["excluded_count"]), (3, 1, 2))
        broader = self.payload(selector,query,project,phase="garnet")
        rejected = self.ok("reference.project",**broader)
        self.assertEqual((rejected["total"],rejected["plottable_total"]),(1,0))
        self.assertEqual(rejected["exclusion_reasons"],{"reference_phase_model_mismatch":1})
        self.assertEqual(result["exclusion_reasons"], {"iron_basis_mismatch": 1, "reference_formula_component_basis_mismatch": 1})
        plotted, = result["rows"]
        self.assertAlmostEqual(plotted["values"][0], 3, delta=.001)
        self.assertAlmostEqual(plotted["values"][1], 3, delta=.001)
        for axis in plotted["matched_axes"]:
            evidence = axis["calculation_provenance"]
            self.assertEqual(axis["value_kind"], "petrolab_calculated")
            self.assertEqual(evidence["method_definition_fingerprint"], run["method_definition_fingerprint"])
            self.assertEqual(evidence["project_run_ids"], [run["id"]])
            self.assertEqual(evidence["reference_phase_evidence"]["phase_identity"],"phlogopite")
            self.assertEqual(evidence["project_phase_evidence"][0]["kind"],"user_assigned_phase")
        self.assertEqual(sha256(db.read_bytes()).hexdigest(), original)
        self.save_and_export(query, project, result, payload)
