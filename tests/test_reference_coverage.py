"""Universal, read-only mineral coverage independent of a project."""
from hashlib import sha256
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from uuid import uuid4

from petrolab.ndjson_service import serve
from petrolab.reference_library import ReferenceLibrary
from test_reference_library import row, measure


class CoverageTests(unittest.TestCase):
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

    def stage(self, dataset_id, version, records, **extra):
        path = self.root / str(uuid4())
        path.mkdir()
        data = "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in records).encode("utf-8")
        manifest = {"schema_version": 1, "dataset_id": dataset_id, "version": version,
                    "title": "Synthetic fixture only", "source_url": "https://example.com/data",
                    "license": "CC-BY-4.0", "license_url": "https://creativecommons.org/licenses/by/4.0/",
                    "citation": "Synthetic fixture citation", "doi": "10.1234/fixture", "redistributable": True,
                    "data_sha256": sha256(data).hexdigest(), **extra}
        (path / "manifest.json").write_text(json.dumps(manifest),encoding="utf-8")
        (path / "analyses.ndjson").write_bytes(data)
        installed = self.ok("reference.install", path=str(path))["dataset"]
        return {k: installed[k] for k in ("dataset_id","version")}

    def test_empty_coverage_no_project_or_library_creation(self):
        result = self.ok("reference.coverage")
        self.assertEqual(result["totals"]["records"],0)
        self.assertEqual(result["groups"],[])
        self.assertEqual(result["datasets"],[])
        self.assertFalse((self.root/"library").exists())

    def test_unfiltered_all_observation_kinds_labels_and_exact_phase_group_page(self):
        individual = row(1, sample=" same ", phase="phlogopite", phase_original="Phl", phase_group="mica",
                         reference_doi="10.1234/one", source_metadata={"publication_doi":"10.1234/Study"})
        individual["measurements"].append(measure("Total","95.00",95,cell="F2",value_kind="source_derived"))
        individual["measurements"].append(measure("Rb",None,None,cell="G2",qualifier="missing"))
        aggregate = row(2, sample="same", phase="phlogopite", phase_original="Phlogopite", phase_group="mica",
                        reference_doi="10.1234/two", observation_kind="aggregate",
                        source_metadata={"publication_doi":"https://doi.org/10.1234/study"})
        bulk = row(3, domain="whole-rock", observation_kind="source_derived", phase="whole-rock",
                   phase_original="WR", phase_group=None, sample=None, reference_doi="10.1234/bulk", method="reconstruction")
        missing_name = row(4, phase=None, phase_original="unresolved source label", phase_group=None, sample=None,
                           reference_doi="10.1234/one")
        one = self.stage("individual","1",[individual,missing_name])
        two = self.stage("aggregate","1",[aggregate])
        self.stage("bulk","1",[bulk])
        old = {sel:sha256(path.read_bytes()).hexdigest() for sel,path in
               [(str(key),ReferenceLibrary()._filename(key)) for key in [one,two]]}
        result = self.ok("reference.coverage", limit=1)
        totals = result["totals"]
        self.assertEqual((totals["records"],totals["measurement_slots"]),(4,18))
        self.assertEqual(totals["observation_kind_counts"], {"aggregate":1,"measured":2,"source_derived":1,"unknown":0})
        self.assertEqual(totals["domain_counts"], {"mineral":3,"whole-rock":1})
        self.assertEqual(totals["qualifier_counts"], {"numeric":13,"below_detection_limit":4,"missing":1,
                                                    "not_applicable":0,"unresolved":0})
        self.assertEqual(totals["individual_measured_numeric_slots"],6)
        self.assertEqual(totals["measurement_value_kind_counts"]["source_derived"],1)
        self.assertEqual(totals["distinct_sample_labels"],1)
        self.assertEqual(totals["distinct_publication_scoped_sample_labels"],1)
        self.assertEqual(totals["distinct_source_doi_scoped_sample_labels"],2)
        self.assertEqual(totals["declared_publication_doi_count"],1)
        self.assertEqual(totals["records_without_sample_label"],2)
        self.assertEqual(result["groups_total"],4)
        later=self.ok("reference.coverage",limit=3,offset=1)
        self.assertEqual(len(result["groups"]+later["groups"]),4)
        self.assertEqual(later["totals"],totals)
        self.assertTrue(any(x["value"] is None for x in totals["dimensions"]["phase"]))
        field=next(x for x in totals["analyte_fields"] if x["field"]=="Total")
        self.assertEqual((field["numeric"],field["individual_numeric"],field["source_derived_slots"]),(1,0,1))
        phlog=self.ok("reference.coverage", filters={"phase":"phlogopite"})
        self.assertEqual(phlog["totals"]["records"],2)
        self.assertEqual({x["phase_original"] for x in phlog["groups"]},{"Phl","Phlogopite"})
        self.assertEqual(self.ok("reference.coverage",filters={"phase_original":"Phl"})["totals"]["records"],1)
        self.assertEqual(self.ok("reference.coverage",filters={"phase":"флогопит"})["totals"]["records"],0)
        raw=self.ok("reference.query",datasets=[one],filters={"phase":"phlogopite","domain":"mineral","observation_kind":"measured"})
        self.assertEqual(raw["total"],1)
        self.assertEqual(raw["rows"][0]["phase_original"],"Phl")
        for key in (one,two):
            self.assertEqual(sha256(ReferenceLibrary()._filename(key).read_bytes()).hexdigest(),old[str(key)])

    def test_exact_duplicate_content_and_versions_never_double_count(self):
        first=self.stage("one","1",[row(1)])
        self.stage("duplicate","1",[row(1)])
        q=self.ok("reference.coverage")
        self.assertEqual(len(q["datasets"]),2)
        self.assertEqual(q["totals"]["records"],1)
        self.assertEqual(sum(d["included_in_totals"] for d in q["datasets"]),1)
        self.assertEqual(len(q["identical_content_releases"]),1)
        self.assertIn("identical_content_deduplicated_in_totals",q["warnings"])
        old=self.stage("one","2",[row(2)])
        q=self.ok("reference.coverage")
        self.assertIsNone(q["totals"])
        self.assertEqual(q["ambiguous_dataset_ids"],[{"dataset_id":"one","versions":["1","2"]}])
        self.assertTrue(all(not d["included_in_totals"] for d in q["datasets"]))
        narrowed=self.ok("reference.coverage",datasets=[old])
        self.assertEqual(narrowed["totals"]["records"],1)
        self.assertEqual(narrowed["datasets"][0]["version"],"2")
        explicit=self.ok("reference.coverage",datasets=[first,old])
        self.assertIsNone(explicit["totals"])

    def test_overlap_warnings_and_bounded_distinct_counts(self):
        one=row(1,origin_reference_doi="10.1234/primary",origin_record_id="first-grain")
        two=row(2,origin_reference_doi="10.1234/PRIMARY",origin_record_id="first-grain")
        self.stage("one","1",[one])
        self.stage("two","1",[two])
        result=self.ok("reference.coverage")
        self.assertEqual(result["totals"]["records"],2)  # Known overlap is shown, never merged automatically.
        self.assertEqual(result["totals"]["explicit_origin_overlap_count"],1)
        self.assertIn("explicit_origin_overlap",result["warnings"])
        self.assertIn("cross_dataset_overlap_not_verified",result["warnings"])
        with patch("petrolab.reference_coverage.MAX_DISTINCT_KEYS",1):
            limited=self.ok("reference.coverage")
            self.assertEqual(limited["totals"]["records"],2)
            self.assertIn("distinct_count_limit",limited["warnings"])
            self.assertTrue(limited["totals"]["distinct_counts_limited"])
        with patch("petrolab.reference_coverage.MAX_DIMENSION_VALUES",1):
            limited=self.ok("reference.coverage")
            self.assertTrue(limited["totals"]["analyte_fields_truncated"])
        with patch("petrolab.reference_coverage.MAX_RESPONSE_BYTES",10):
            self.assertEqual(self.call("reference.coverage")["error"]["code"],"REFERENCE_RESULT_LIMIT")
