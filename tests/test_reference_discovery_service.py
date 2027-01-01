"""Reference discovery is browse metadata, not a phase or model assignment."""
import json
import unittest
from hashlib import sha256
from uuid import uuid4
from unittest.mock import patch

from petrolab.reference_discovery_groups import DISCOVERY_VOCABULARY_VERSION
from petrolab.reference_library import ReferenceLibrary
import test_reference_library
from test_reference_library import row, axes

class ReferenceDiscoveryServiceTests(unittest.TestCase):
    setUp = test_reference_library.ReferenceTests.setUp
    call = test_reference_library.ReferenceTests.call
    ok = test_reference_library.ReferenceTests.ok
    stage = test_reference_library.ReferenceTests.stage
    install = test_reference_library.ReferenceTests.install

    def test_exact_intersections_unknown_alias_and_nonmineral(self):
        records=[
            row(1,phase="monazite",phase_original="Mnz",phase_group="monazite"),
            row(2,phase="apatite",phase_original="Ap",phase_group="phosphate"),
            row(3,phase="zircon",phase_original="Zrn",phase_group="zircon"),
            row(4,phase="thorite",phase_original="Thr",phase_group="silicate"),
            row(5,phase="barite",phase_original="Bar",phase_group="sulfate"),
            row(6,phase="zircon?",phase_original="unknown",phase_group="zircon"),
            row(7,phase="BastnÄsite-(Ce)",phase_original="reported uppercase spelling",phase_group="source-carbonate"),
            row(8,phase="calcite",phase_original="whole rock",phase_group="carbonate",domain="whole-rock"),
            row(9,phase=None,phase_original="unresolved",phase_group=None),
            row(10,phase="xenotime",phase_original="Xtm",phase_group="xenotime",observation_kind="aggregate"),
        ]
        _,sel=self.install(records)
        path=ReferenceLibrary()._filename(sel)
        before=sha256(path.read_bytes()).hexdigest()
        def fetch(**filters): return self.ok("reference.query",datasets=[sel],filters=filters)
        broad=fetch(mineral_class="phosphate")
        self.assertEqual(broad["total"],2)
        self.assertEqual(broad["discovery_vocabulary_version"],DISCOVERY_VOCABULARY_VERSION)
        self.assertEqual([x["phase_group"] for x in broad["rows"]],["monazite","phosphate"])
        self.assertEqual([x["discovery"]["canonical_group"] for x in broad["rows"]],["monazite-group","apatite-group"])
        self.assertEqual(fetch(mineral_class="oxide",phase="monazite")["total"],0)
        self.assertEqual(fetch(phase_group="phosphate",canonical_group="monazite-group")["total"],0)
        self.assertEqual(fetch(canonical_group="zircon-group")["total"],2)
        self.assertEqual(fetch(phase="zircon")["total"],1)
        self.assertEqual(fetch(phase_group="zircon")["total"],2)
        self.assertEqual(fetch(mineral_class="unclassified")["total"],2)
        self.assertEqual(fetch(canonical_group="unclassified")["total"],2)
        self.assertEqual(fetch(canonical_group="bastnasite-group")["rows"][0]["phase"],"BastnÄsite-(Ce)")
        self.assertEqual(fetch(mineral_class="sulfate")["rows"][0]["discovery"]["discovery_status"],"reviewed-alias")
        self.assertEqual(fetch(domain="whole-rock",mineral_class="carbonate")["total"],0)
        self.assertEqual(fetch(domain="whole-rock")["rows"][0]["discovery"]["discovery_status"],"not-mineral")
        self.assertEqual(fetch(mineral_class="phosphate",observation_kind="aggregate")["total"],1)
        self.assertEqual(fetch(mineral_class="halide")["total"],0)
        self.assertIn("error",self.call("reference.query",datasets=[sel],filters={"canonical_group":"invented"}))
        cov=self.ok("reference.coverage",datasets=[sel])
        self.assertEqual(cov["totals"]["records"],10)
        values={x["value"]:x["count"] for x in cov["totals"]["dimensions"]["mineral_class"]}
        self.assertEqual(values,{None:1,"silicate":2,"phosphate":3,"sulfate":1,"unclassified":2,"carbonate":1})
        values={x["value"]:x["count"] for x in cov["totals"]["dimensions"]["canonical_group"]}
        self.assertEqual(values["zircon-group"],2)
        self.assertEqual(values["unclassified"],2)
        self.assertEqual(self.ok("reference.coverage",filters={"mineral_class":"phosphate"})["totals"]["records"],3)
        mineral_group=self.ok("reference.coverage",filters={"canonical_group":"zircon-group"})
        self.assertEqual(mineral_group["totals"]["records"],2)
        self.assertEqual({x["phase_group"] for x in mineral_group["groups"]},{"silicate","zircon"})
        self.assertEqual({x["discovery"]["canonical_group"] for x in mineral_group["groups"]},{"zircon-group"})
        facets=self.ok("reference.facets",datasets=[sel],filters={"mineral_class":"phosphate"})
        self.assertEqual(facets["datasets"][0]["total"],2)
        self.assertEqual({x["value"] for x in facets["facets"]["canonical_group"]},{"monazite-group","apatite-group"})
        self.assertIn("silicate",{x["value"] for x in facets["facets"]["mineral_class"]})
        self.assertEqual(sha256(path.read_bytes()).hexdigest(),before)

    def test_discovery_projection_version_pinned_and_exact_phase_unchanged(self):
        source=self.root/"project.csv"
        source.write_text("Analysis,Method,SiO2 [wt.%],MgO [wt.%]\nA,EPMA,20,10\n")
        db=self.root/"project.sqlite"
        recipe=self.ok("import.recipe.suggest",source_path=str(source))["recipe"]
        self.ok("import.plan.apply",source_path=str(source),recipe=recipe,project_database_path=str(db))
        catalog=self.ok("plot_data.catalog",project_database_path=str(db))["axes"]
        keys=[next(a for a in catalog if a["field"]==field and a["method"]=="EPMA") for field in ("SiO2","MgO")]
        query={"kind":"binary","axes":keys,"project_database_path":str(db)}
        project=self.ok("plot_data.query",**query)
        _,sel=self.install([row(1,phase="phlogopite"),row(2,phase="monazite"),row(3,phase="apatite")])
        payload=dict(datasets=[sel],axes=axes("SiO2","MgO"),project_query=query,project_projection=project)
        raw=self.ok("reference.project",**payload,filters={"domain":"mineral","phase":"monazite"})
        grouped=self.ok("reference.project",**payload,filters={"domain":"mineral","mineral_class":"phosphate"})
        self.assertEqual(grouped["plottable_total"],2)
        self.assertEqual(raw["plottable_total"],1)
        self.assertNotIn("discovery_vocabulary_version",raw)
        self.assertEqual(grouped["discovery_vocabulary_version"],DISCOVERY_VOCABULARY_VERSION)
        def save(result):
            layer={k:result[k] for k in ("datasets","filters","reference_projection_sha256","project_projection_sha256")}
            panel={"id":str(uuid4()),"kind":"binary","axes":keys,"reference_layer":layer}
            return self.ok("plot_spec.save",project_database_path=str(db),name=str(uuid4()),
                           analysis_ids=project["input_analysis_ids"],panels=[panel],colors={})
        original=save(raw); new=save(grouped)
        for saved in (original,new):
            self.assertEqual(self.ok("plot_spec.open",project_database_path=str(db),id=saved["id"]),saved)
        target=self.root/"provenance.json"
        self.ok("reference.export",**payload,filters=grouped["filters"],
                reference_projection_sha256=grouped["reference_projection_sha256"],output_path=str(target))
        self.assertEqual(json.loads(target.read_text())["projection"]["discovery_vocabulary_version"],DISCOVERY_VOCABULARY_VERSION)
        with patch("petrolab.reference_library.DISCOVERY_VOCABULARY_VERSION","new-version"):
            self.assertEqual(self.ok("plot_spec.open",project_database_path=str(db),id=original["id"]),original)
            self.assertEqual(self.call("plot_spec.open",project_database_path=str(db),id=new["id"])["error"]["code"],"REFERENCE_PROJECTION_INVALID")

