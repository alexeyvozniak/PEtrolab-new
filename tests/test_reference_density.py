"""Exact binary count grids are never synthetic measurement markers."""
from collections import Counter
import json
from hashlib import sha256
from math import floor
import sqlite3
from contextlib import closing
import unittest
from unittest.mock import patch

from petrolab.plot_data import _linear_coordinates
from petrolab.reference_density import _position, _cell
from petrolab.reference_library import ReferenceLibrary, MAX_OVERLAY
from test_reference_library import row, measure, axes
import test_reference_library

class DensityTests(unittest.TestCase):
    setUp = test_reference_library.ReferenceTests.setUp
    call = test_reference_library.ReferenceTests.call
    ok = test_reference_library.ReferenceTests.ok
    stage = test_reference_library.ReferenceTests.stage
    install = test_reference_library.ReferenceTests.install

    def project(self, fields=("SiO2","MgO")):
        source=self.root/"project.csv"
        source.write_text(f"Analysis,Method,{fields[0]} [wt.%],{fields[1]} [wt.%]\nA,EPMA,20,10\nB,EPMA,30,15\nC,EPMA,45,20\n")
        db=self.root/"project.sqlite"
        recipe=self.ok("import.recipe.suggest",source_path=str(source))["recipe"]
        self.ok("import.plan.apply",source_path=str(source),recipe=recipe,project_database_path=str(db))
        catalog=self.ok("plot_data.catalog",project_database_path=str(db))["axes"]
        keys=[next(a for a in catalog if a["field"]==field and a["method"]=="EPMA") for field in fields]
        query={"kind":"binary","axes":keys,"project_database_path":str(db)}
        project=self.ok("plot_data.query",**query)
        # Match exactly the project visibility chosen by the user.
        query["hidden_analysis_ids"]=[project["points"][-1]["analysis_id"]]
        project=self.ok("plot_data.query",**query)
        return db,query,project

    def test_exact_bins_match_points_statuses_and_drilldown(self):
        db,query,project=self.project()
        rows=[]
        for i in range(1,9):
            r=row(i,reference_doi="10.1234/one" if i%2 else "10.1234/two")
            r["measurements"][0].update(value=i*10,raw_token=str(i*10))
            r["measurements"][1].update(value=i*2,raw_token=str(i*2))
            rows.append(r)
        rows[1]["measurements"][0].update(value=None,raw_token="<0.08",qualifier="below_detection_limit",detection_limit=.08)
        rows[2]["measurements"].append(measure("MgO","6",6,cell="F2"))
        rows[3]["measurements"][1]["value_kind"]="source_derived"
        rows[4]["measurements"][1]["method"]="LA-ICP-MS"
        rows[5]["measurements"].pop(0)
        rows[6]["measurements"][1].update(value=None,raw_token=None,qualifier="missing")
        _,sel1=self.install(rows)
        _,sel2=self.install([row(10),row(11),row(12,observation_kind="aggregate")],dataset_id="two")
        payload=dict(datasets=[sel1,sel2],filters={"domain":"mineral","observation_kind":"measured"},axes=axes("SiO2","MgO"),project_query=query,project_projection=project)
        before=sha256(db.read_bytes()).hexdigest()
        point=self.ok("reference.project",**payload)
        self.assertEqual(self.call("reference.density",**payload)["error"]["code"],"REFERENCE_DENSITY_NOT_REQUIRED")
        # Small fixture can prove exact equality with point overlay by lowering
        # only the density trigger; real production trigger remains 2000.
        with patch("petrolab.reference_density.MAX_OVERLAY",0):
            d=self.ok("reference.density",**payload,bins=8)
            self.assertFalse(d["is_measurement_points"])
            self.assertEqual(d["sampling"],"none")
            self.assertEqual((d["total"],d["plottable_total"],d["excluded_count"]),(10,4,6))
            self.assertEqual(d,self.ok("reference.density",**{**payload,"project_query":{**query,"normalization":None}},bins=8))
            self.assertEqual(self.call("reference.density",**{**payload,"project_query":{**query,"normalization":"chondrite"}},bins=8)["error"]["code"],"REFERENCE_DENSITY_UNSUPPORTED")
            self.assertEqual(d["ticks"],point["ticks"])
            self.assertEqual(d["project_points"],point["project_points"])
            self.assertEqual([x["analysis_id"] for x in d["project_points"]],[x["analysis_id"] for x in project["points"]])
            expected=Counter((min(7,floor(r["u"]*8)),min(7,floor(r["v"]*8))) for r in point["rows"])
            self.assertEqual({(c["x"],c["y"]):c["count"] for c in d["cells"]},expected)
            self.assertEqual(d["exclusion_reason_counts"],{"ambiguous":1,"analytical_context_mismatch":1,
                             "below_detection_limit":1,"missing":2,"not_measured":1})
            self.assertTrue(d["exclusion_reason_counts_overlap"])
            self.assertEqual([r["plottable_total"] for r in d["dataset_counts"]],[2,2])
            self.assertEqual(sum(r["total"] for r in d["dataset_counts"][0]["source_doi_counts"]),8)
            self.assertEqual([sum(a["status_counts"].values()) for a in d["axis_status_counts"]],[10,10])
            with patch("petrolab.reference_density._scan_summary",side_effect=AssertionError("verified identical grid should be cached")):
                self.assertEqual(d,self.ok("reference.density",**payload,bins=8))
            # Exact bin drill-down is raw original rows, stable across pages.
            for cell in d["cells"]:
                request={**payload,"bins":8,"density_sha256":d["density_sha256"],"x":cell["x"],"y":cell["y"]}
                actual=[]; n=cell["count"]
                for offset in range(n):
                    page=self.ok("reference.density_rows",**request,limit=1,offset=offset)
                    self.assertEqual(page["total"],n)
                    actual.extend(page["rows"])
                expected_rows=[r for r in point["rows"] if (min(7,floor(r["u"]*8)),min(7,floor(r["v"]*8)))==(cell["x"],cell["y"])]
                self.assertEqual([(r["dataset_id"],r["source_record_id"],r["measurements"]) for r in actual],
                                 [(r["dataset_id"],r["source_record_id"],r["measurements"]) for r in expected_rows])
                self.assertEqual(self.ok("reference.density_rows",**request,limit=1,offset=n)["rows"],[])
                self.assertEqual(self.call("reference.density_rows",**{**request,"density_sha256":"0"*64})["error"]["code"],"REFERENCE_DENSITY_CHANGED")
            cell=d["dataset_counts"][1]["cells"][0]
            page=self.ok("reference.density_rows",**payload,bins=8,density_sha256=d["density_sha256"],x=cell["x"],y=cell["y"],dataset=sel2)
            self.assertEqual(page["total"],cell["count"])
            self.assertTrue(all(r["dataset_id"]==sel2["dataset_id"] for r in page["rows"]))
            out=self.root/"density.json"
            e=self.ok("reference.density_export",**payload,bins=8,density_sha256=d["density_sha256"],output_path=str(out))
            self.assertEqual(e["sha256"],sha256(out.read_bytes()).hexdigest())
            self.assertEqual(json.loads(out.read_bytes())["density"],d)
            self.assertEqual(self.call("reference.density_export",**payload,bins=8,density_sha256=d["density_sha256"],output_path=str(out))["error"]["code"],"EXPORT_FILE_EXISTS")
            with patch("petrolab.reference_density.MAX_SOURCE_DOIS",1):
                limited=self.ok("reference.density",**payload,bins=8)
                self.assertIsNone(limited["dataset_counts"][0]["source_doi_counts"])
                self.assertTrue(limited["dataset_counts"][0]["source_doi_breakdown_limited"])
                self.assertEqual(limited["cells"],d["cells"])
                self.assertIn("source_doi_breakdown_limit",limited["warnings"])
        self.assertEqual(sha256(db.read_bytes()).hexdigest(),before)
        self.assertEqual(self.ok("plot_data.query",**query),project)

    def test_production_threshold_no_point_limit_weakening_and_licence_tamper(self):
        db,query,project=self.project()
        records=[row(i,reference_doi="10.1234/origin") for i in range(MAX_OVERLAY+1)]
        _,sel=self.install(records,dataset_id="large",redistributable=False)
        payload=dict(datasets=[sel],filters={"domain":"mineral"},axes=axes("SiO2","MgO"),project_query=query,project_projection=project)
        self.assertEqual(self.call("reference.project",**payload)["error"]["code"],"REFERENCE_OVERLAY_LIMIT")
        density=self.ok("reference.density",**payload,bins=16)
        self.assertEqual(density["plottable_total"],MAX_OVERLAY+1)
        self.assertEqual(sum(c["count"] for c in density["cells"]),MAX_OVERLAY+1)
        self.assertEqual(len(density["cells"]),1)
        self.assertFalse(density["exportable"])
        cell=density["cells"][0]
        request={**payload,"bins":16,"density_sha256":density["density_sha256"],"x":cell["x"],"y":cell["y"]}
        page=self.ok("reference.density_rows",**request,limit=3,offset=MAX_OVERLAY-2)
        self.assertEqual([r["source_record_id"] for r in page["rows"]],list(map(str,range(MAX_OVERLAY-2,MAX_OVERLAY+1))))
        out=self.root/"blocked.json"
        self.assertEqual(self.call("reference.density_export",**payload,bins=16,density_sha256=density["density_sha256"],output_path=str(out))["error"]["code"],"REFERENCE_EXPORT_LICENSE")
        self.assertFalse(out.exists())
        self.assertEqual(self.call("reference.density",**{**payload,"project_projection":{**project,"projection_sha256":"0"*64}})["error"]["code"],"REFERENCE_PROJECTION_INVALID")
        self.assertEqual(self.call("reference.density",**{**payload,"filters":{}})["error"]["code"],"REFERENCE_DOMAIN_REQUIRED")
        with patch("petrolab.reference_density.MAX_DENSITY_RECORDS",1):
            self.assertEqual(self.call("reference.density",**payload)["error"]["code"],"REFERENCE_DENSITY_LIMIT")
        path=ReferenceLibrary()._filename(sel)
        with closing(sqlite3.connect(path)) as c, c:
            c.execute("UPDATE reference_measurement SET value=123 WHERE field='MgO' AND analysis_id=1")
        self.assertEqual(self.call("reference.density_rows",**request)["error"]["code"],"REFERENCE_DATASET_INVALID")

    def test_binary_coordinate_edges_and_unsupported_schema(self):
        for values in ([1,1,1],[-1e300,0,1e300],[-10,0,23],[0,2,10],[1,1+2**-52,1+2**-51]):
            positions,ticks=_linear_coordinates(values)
            bounds=[min(values),max(values)]
            self.assertEqual([_position(v,bounds) for v in values],positions)
            self.assertEqual([_cell((v,v),(bounds,bounds),8)[0] for v in values],
                             [min(7,floor(p*8)) for p in positions])
        db,query,project=self.project()
        _,sel=self.install([row()])
        payload=dict(datasets=[sel],filters={"domain":"mineral"},axes=axes("SiO2","MgO"),project_query=query,project_projection=project)
        self.assertEqual(self.call("reference.density",**{**payload,"project_projection":{**project,"kind":"ternary"}})["error"]["code"],"REFERENCE_DENSITY_UNSUPPORTED")
        altered={**query,"axes":[{**query["axes"][0],"calculation":{}},query["axes"][1]]}
        self.assertEqual(self.call("reference.density",**{**payload,"project_query":altered})["error"]["code"],"REFERENCE_DENSITY_UNSUPPORTED")
        self.assertEqual(self.call("reference.density",**{**payload,"axes":axes("FeOt","MgO")})["error"]["code"],"REFERENCE_DENSITY_UNSUPPORTED")
        self.assertIn("error",self.call("reference.density",**payload,bins=999))
