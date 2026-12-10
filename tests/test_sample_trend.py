from contextlib import closing
import copy
import hashlib
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from uuid import UUID

import numpy as np

from petrolab.sample_trend import _snapshot, _sensitivity, review_sample_trend

FEATS = [{"field": k, "unit": "ppm", "method": "ICP-MS", "measurement_set": "trace"} for k in ("Cr", "Ni")]
COHORT = {"domain": "whole-rock", "source_id": "f", "sheet_name": "sheet", "block_id": "measurements",
          "basis_note": "Reviewed source block: bulk dry mass, both axes as reported.",
          "reported_mineral": None}
PILOT = [(0.55, 8.0), (0.65, 7.8), (0.75, 8.2), (0.85, 7.9), (0.25, 11.)]


def make(points=PILOT):
    rows, ctx = {}, {}
    for i, (x, y) in enumerate(points, 1):
        aid = str(UUID(int=i))
        ctx[aid] = {**{k: COHORT[k] for k in ("domain", "source_id", "sheet_name", "block_id")},
                    "analysis_id": aid, "sample_id": "S" + str(i), "reported_mineral": None}
        rows[aid] = [{"analysis_id": aid, "measurement_id": str(i) + f["field"], "canonical_field": f["field"],
                      "unit": f["unit"], "measurement_set": f["measurement_set"], "method": f["method"],
                      "raw_token": str(v), "qualifier": None, "value_status": "numeric", "detection_limit": None}
                     for v, f in zip((x, y), FEATS)]
    return {"kind": "analysis_snapshot", "analysis_ids": list(ctx)}, ctx, rows


def snapshot(request, contexts, rows, cohort=COHORT, features=FEATS):
    return _snapshot(request, features, cohort, contexts, rows)


class SampleTrendTests(unittest.TestCase):
    def test_synthetic_pilot_oracle_all_folds(self):
        args = make()
        before = copy.deepcopy(args)
        result = snapshot(*args)
        for policy in result["estimates"].values():
            oracle = lambda points: float(np.corrcoef(np.asarray(points).T)[0, 1])
            self.assertAlmostEqual(policy["full"]["r"], oracle(PILOT))
            self.assertAlmostEqual(policy["full"]["r"], -.865, places=3)
            for i, fold in enumerate(policy["leave_one_sample_out"]):
                self.assertEqual(fold["omitted_sample_id"], f"S{i+1}")
                self.assertAlmostEqual(fold["r"], oracle(PILOT[:i]+PILOT[i+1:]))
            last = policy["leave_one_sample_out"][-1]
            self.assertAlmostEqual(last["r"], .076, places=3)
            self.assertTrue(last["sign_reversal"])
        self.assertEqual(args, before)
        self.assertEqual(json.loads(json.dumps(result, allow_nan=False)), result)

    def test_repeats_are_not_extra_samples(self):
        req, ctx, rows = make(PILOT + [(0.15, 15.)])
        ctx[req["analysis_ids"][-1]]["sample_id"] = "S5"
        res = snapshot(req, ctx, rows)
        self.assertEqual(res["counts"]["analyses_by_sample_used"]["S5"], 2)
        for mode, points in [("equal_analysis", PILOT + [(0.15, 15.)]),
                             ("equal_sample_paired_mean", PILOT[:4] + [(.20, 13.)])]:
            result = res["estimates"][mode]
            self.assertAlmostEqual(result["full"]["r"], float(np.corrcoef(np.asarray(points).T)[0,1]))
            self.assertEqual(result["full"]["n_samples"], 5)
            self.assertEqual(result["full"]["n_points"], len(points))
            without = result["leave_one_sample_out"][-1]
            self.assertEqual((without["n_samples"], without["n_points"]), (4, 4))
            self.assertAlmostEqual(without["r"], .076, places=3)

    def test_empty_constant_insufficient_and_huge_influence(self):
        self.assertEqual(_sensitivity({})["full"]["reason"], "insufficient_linked_samples")
        with_constant = {str(s): [(1., 0.)] for s in range(3)}
        out = _sensitivity(with_constant)
        self.assertEqual(out["full"]["reason"], "constant_both")
        self.assertIsNone(out["r_range"])
        self.assertTrue(all(f["reason"] == "insufficient_linked_samples" for f in out["leave_one_sample_out"]))
        groups = {"a": [(0., 0.)], "b": [(1., 1.)], "c": [(2., 2.)], "z": [(1e300, -1e300)]}
        folds = _sensitivity(groups)
        self.assertTrue(folds["full"]["r"] < 0)
        self.assertEqual(folds["leave_one_sample_out"][-1]["r"], 1.)
        groups = {"a": [(1., 1.)], "b": [(1., 2.)], "c": [(1., 3.)], "z": [(2., 4.)]}
        folds = _sensitivity(groups)
        self.assertEqual(folds["defined_fold_count"], 3)
        self.assertEqual(folds["leave_one_sample_out"][-1]["reason"], "constant_x")

    def test_missing_censored_zero_mixed_provenance(self):
        req, ctx, rows = make([(0.,1.)]*12)
        a,b,c,d,e,f,g,h,i,j,k,l = req["analysis_ids"]
        rows[b][0].update(raw_token="  ", qualifier="missing", value_status="missing")
        rows[c][0].update(raw_token="<0.1", qualifier="below_detection_limit", detection_limit=.1)
        rows[d].pop(0)
        rows[e][1]["unit"] = "ppb"
        rows[f][1]["method"] = "EDS"
        rows[g][1]["measurement_set"] = "other"
        ctx[h]["domain"] = "unknown"
        ctx[i]["sample_id"] = None
        ctx[j]["domain"] = "mineral"
        ctx[k]["source_id"] = "another"
        rows[l].append({**rows[l][1], "measurement_id": "extra"})
        res = snapshot(req, ctx, rows)
        audit = {r["analysis_id"]: r for r in res["input"]["analysis_audit"]}
        self.assertEqual(res["counts"]["used_analyses"], 1)
        self.assertEqual(audit[a]["axes"][0]["value"], 0.)
        self.assertEqual([audit[x]["axes"][0]["reason"] for x in (b,c,d)], ["blank", "censored", "missing"])
        for x in (e,f,g):
            self.assertEqual(audit[x]["exclusions"], ["y:unit_method_or_set_mismatch"])
        self.assertEqual([audit[x]["exclusions"][0] for x in (h,i,j,k,l)],
                         ["unconfirmed_analysis_domain", "no_linked_sample", "different_analysis_domain",
                          "different_source_sheet_or_block", "y:ambiguous_measurements"])
        fp = res["input_fingerprint"]
        rows[c][0]["detection_limit"] = .01
        self.assertNotEqual(snapshot(req, ctx, rows)["input_fingerprint"], fp)

    def test_legacy_censor_and_ambiguous_nd_are_not_zero(self):
        req, ctx, rows = make()
        a, b = req["analysis_ids"][:2]
        rows[a][0].update(raw_token="<0,2", value_status=None, qualifier=None)
        rows[b][0].update(raw_token="n.d.", value_status=None, qualifier=None)
        audit = snapshot(req, ctx, rows)["input"]["analysis_audit"]
        self.assertEqual([r["axes"][0]["reason"] for r in audit[:2]], ["censored", "not_determined"])

    def test_do_not_join_unpaired_analyses_of_same_sample(self):
        req, ctx, rows = make()
        first, second = req["analysis_ids"][:2]
        ctx[second]["sample_id"] = ctx[first]["sample_id"]
        rows[first].pop()
        rows[second].pop(0)
        out = snapshot(req, ctx, rows)
        self.assertEqual(out["counts"]["linked_samples_used"], 3)
        self.assertNotIn("S1", out["counts"]["analyses_by_sample_used"])
        self.assertIsNone(out["estimates"]["equal_analysis"]["r_range"])

    def test_basis_mineral_context_iron_and_units_fail_closed(self):
        args = make()
        with self.assertRaisesRegex(ValueError, "cohort"): snapshot(*args, cohort={**COHORT, "basis_note": ""})
        with self.assertRaisesRegex(ValueError, "reported_mineral"): snapshot(*args, cohort={**COHORT, "domain": "mineral"})
        with self.assertRaisesRegex(ValueError, "units"): snapshot(*args, features=[{**FEATS[0], "unit": "?"}, FEATS[1]])
        with self.assertRaisesRegex(ValueError, "known_methods"): snapshot(*args, features=[{**FEATS[0], "method": None}, FEATS[1]])
        cohort = {**COHORT, "domain": "mineral", "reported_mineral": "Ol"}
        for ctx in args[1].values():
            ctx.update(domain="mineral", reported_mineral="Ol")
        args[1][args[0]["analysis_ids"][0]]["reported_mineral"] = "Cpx"
        self.assertEqual(snapshot(*args, cohort=cohort)["counts"]["used_analyses"], 4)
        for rows in args[2].values():
            rows[0].update(canonical_field="FeO", reported_fe_form="FeOt", fe_handling="strictly_as_reported_no_conversion")
        out = snapshot(*args, cohort=cohort, features=[{**FEATS[0], "field":"FeO"}, FEATS[1]])
        self.assertEqual(out["counts"]["used_analyses"], 0)

    def test_generic_trend_rejects_unconfirmed_isotope_age_and_reference_not_all_ratios(self):
        from petrolab.import_preview import ImportCommandError
        from petrolab.ndjson_service import handle_request
        req, ctx, rows = make([(1.,1.), (2.,2.), (3.,3.), (4.,4.)])
        for f, u in [("εNd(t)", "epsilon"), ("εNd(t)", "ratio"), ("87Sr/86Sr", "ratio"),
                     ("(⁸⁷Sr/⁸⁶Sr)initial", "ratio"), ("Sr87/Sr86", "ratio"), ("δ¹⁸O", "permil"),
                     ("a privately mapped epsilon field", "epsilon"), ("⁸⁷Sr","ppm")]:
            features = [{**FEATS[0], "field":f, "unit":u}, FEATS[1]]
            for record in rows.values(): record[0].update(canonical_field=f,unit=u)
            with self.subTest(f=f,u=u), self.assertRaises(ImportCommandError) as err:
                snapshot(req, ctx, rows, features=features)
            self.assertEqual(err.exception.code,"ISOTOPE_CONTEXT_REQUIRED")
            self.assertEqual(err.exception.details["axes"],[{"axis":"x","field":f,"unit":u}])
        # Ordinary measured elemental ratios have no age/reference semantics.
        for record in rows.values(): record[0].update(canonical_field="Rb/Sr",unit="ratio")
        features = [{**FEATS[0],"field":"Rb/Sr","unit":"ratio"}, FEATS[1]]
        self.assertEqual(snapshot(req,ctx,rows,features=features)["estimates"]["equal_analysis"]["full"]["r"],1.)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/"not-opened.sqlite"
            answer = handle_request({"protocol_version":"1.0","request_id":str(UUID(int=341)),
                "command":"statistics.sample_trend.review","payload":{"project_database_path":str(path),
                "input":req,"cohort":COHORT,"features":[FEATS[0],{**FEATS[1],"field":"εNd(t)","unit":"epsilon"}]}})
            self.assertEqual(answer["error"]["code"],"ISOTOPE_CONTEXT_REQUIRED")
            self.assertEqual(answer["error"]["details"]["axes"][0]["axis"],"y")
            self.assertNotIn("result",answer)
            self.assertFalse(path.exists())

    def test_project_read_requires_registry_without_migrating_or_creating(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "old.sqlite"
            with self.assertRaises(sqlite3.OperationalError):
                review_sample_trend(path, {}, FEATS, COHORT)
            self.assertFalse(path.exists())
            with closing(sqlite3.connect(path)) as db, db:
                db.execute("CREATE TABLE schema_migration (version INTEGER)")
            before = path.read_bytes()
            with self.assertRaisesRegex(ValueError, "rock_registry_migration_required"):
                review_sample_trend(path, {}, FEATS, COHORT)
            self.assertEqual(path.read_bytes(), before)

    def test_migrated_project_linked_samples_and_retraction(self):
        from petrolab.import_apply import MIGRATIONS, open_project, apply_import_plan, retract_latest_import
        from petrolab.desktop_workflow import suggest_import_recipe
        from petrolab.import_preview import inspect_source, create_import_plan, semantic_fingerprint

        if not (MIGRATIONS / "0026_rock_registry.sql").exists():
            self.skipTest("Integration requires the parallel rock registry migration, not present on legacy base.")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            dbpath = root/"local.plab.sqlite"
            src = root/"synthetic.csv"
            src.write_text("Analysis,Cr [ppm],Ni [ppm]\n" + "".join(
                f"A{i},{x},{y}\n" for i,(x,y) in enumerate(PILOT)), encoding="utf-8")
            recipe = suggest_import_recipe(src)["recipe"]
            for field in recipe["sections"][0]["mappings"]:
                if field["target_role"] == "measurement":
                    field.update(method="ICP-MS", measurement_set="trace")
            recipe["semantic_fingerprint"] = semantic_fingerprint(recipe)
            planned = create_import_plan(inspect_source(src), recipe)["planned_records"]
            recipe["global_decisions"]["sample_assignments"] = {
                item["preview_id"]: {"mode": "new", "sample_id": str(UUID(int=i+1)), "sample_name": f"S{i}",
                                     "decided_at":"2026-12-10T00:00:00Z"} for i,item in enumerate(planned)}
            recipe["semantic_fingerprint"] = semantic_fingerprint(recipe)
            apply_import_plan(dbpath, src, recipe)
            with closing(open_project(dbpath)) as db, db:
                active = db.execute("SELECT * FROM rock_active_analysis ORDER BY source_row_number").fetchall()
                req = {"kind": "analysis_snapshot", "analysis_ids": [r["analysis_id"] for r in active]}
                cohort = {**COHORT, **{k:active[0][k] for k in ("source_id","sheet_name","block_id")}}
            self.assertEqual(review_sample_trend(dbpath, req, FEATS, cohort)["counts"]["used_analyses"], 0)
            with closing(open_project(dbpath)) as db, db:
                db.executemany("INSERT INTO analysis_domain_revision (analysis_id,revision,domain,author,basis,created_at) VALUES (?,1,'whole-rock','Tester','known synthetic fixture','now')",
                               [(aid,) for aid in req["analysis_ids"]])
            digest = lambda path: hashlib.sha256(path.read_bytes()).hexdigest()
            before = (digest(dbpath), digest(src))
            result = review_sample_trend(dbpath, req, FEATS, cohort)
            self.assertEqual(result["counts"]["used_analyses"], 5)
            self.assertEqual(sum(f["sign_reversal"] for f in result["estimates"]["equal_analysis"]["leave_one_sample_out"]), 1)
            self.assertEqual({m["source_cell"] for a in result["input"]["analysis_audit"] for m in a["source_measurements"]},
                             {f"{col}{row}" for row in range(2,7) for col in ("B","C")})
            self.assertEqual(result, review_sample_trend(dbpath, req, FEATS, cohort))
            self.assertEqual((digest(dbpath), digest(src)), before)
            from petrolab.ndjson_service import handle_request
            reply = handle_request({"protocol_version":"1.0", "request_id":str(UUID(int=37)),
                "command":"statistics.sample_trend.review", "payload":{"project_database_path":str(dbpath),
                "input":req, "features":FEATS, "cohort":cohort}})
            self.assertEqual(reply.get("result"), result)
            retract_latest_import(dbpath, reason="synthetic validation")
            with self.assertRaisesRegex(ValueError, "unavailable_or_retracted"):
                review_sample_trend(dbpath, req, FEATS, cohort)
