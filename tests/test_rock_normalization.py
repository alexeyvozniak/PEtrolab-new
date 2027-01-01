"""Public synthetic benchmarks; no user data are required for these checks."""
from contextlib import closing
from fractions import Fraction
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from uuid import UUID, uuid4

from petrolab.desktop_workflow import suggest_import_recipe
from petrolab.import_apply import apply_import_plan, open_project, retract_latest_import
from petrolab.import_preview import create_import_plan, inspect_source, semantic_fingerprint
from petrolab.ndjson_service import handle_request
from petrolab.rock_normalization import _major, _parameters, _trace, review_rock_normalization


C = {"source_id":"src", "sheet_name":"sheet", "block_id":"b", "basis_note":"Валовое вещество, база сверена"}
T = {"kind":"ree_pattern", "method":"ICP-MS", "measurement_set":"trace",
     "fields":["La","Ce","Nd"], "reference_id":"sun_mcdonough_1989_c1_v1"}
M = {"kind":"major_sum_100", "method":"XRF", "measurement_set":"major","iron_basis":"as_reported_FeOt"}
OX = ["SiO2","TiO2","Al2O3","MnO","MgO","CaO","Na2O","K2O","P2O5","FeOt"]
OX_VAL = [45, 1, 13, .2, 8, 11, 3.2, 2.5, .1, 8]


def measurement(field, val, unit, mode, **kwargs):
    return {"measurement_id":field+"/"+unit, "analysis_id":"A","canonical_field":field, "unit":unit,
            "method":mode["method"],"measurement_set":mode["measurement_set"],"value_status":"numeric",
            "raw_token":str(val),"qualifier":None,"detection_limit":None, **kwargs}


def major_rows():
    return [measurement(f,v,"wt.%",M, **({"reported_fe_form":f,"fe_handling":"strictly_as_reported_no_conversion"}
                                         if f=="FeOt" else {})) for f,v in zip(OX, OX_VAL)]


class RockNormalizationTests(unittest.TestCase):
    def test_existing_two_standards_ppm_ppb_and_log_gaps(self):
        rows = [measurement("La", ".474", "ppm", T), measurement("Ce","306","ppb",T),
                measurement("Nd","0","ppm",T)]
        fields,_,ref = _parameters(C,T)
        c1 = _trace(rows,fields,ref,T)
        self.assertEqual(ref["table"],"Table 1")
        self.assertEqual([v["ratio"] for v in c1["values"]], [2., .5, 0.])
        self.assertIsNone(c1["vertices"][2]["ratio"])
        self.assertEqual(c1["vertices"][2]["status"],"zero_on_log_axis")
        opts = {**T, "kind":"spider", "reference_id":"sun_mcdonough_1989_mantle_diagram_v1"}
        _,_,ref = _parameters(C,opts)
        got = _trace(rows,fields,ref,opts)
        self.assertAlmostEqual(got["values"][0]["ratio"],float(Fraction(474,687)))
        self.assertAlmostEqual(got["values"][1]["ratio"],float(Fraction(306,1775)))
        self.assertEqual(ref["table"],"Table 1, footnote b")

    def test_wrong_units_censor_duplicate_and_negative(self):
        fields,_,ref = _parameters(C,T)
        rows=[measurement("La", .474,"ppm",T),measurement("La",474,"ppb",T),
              measurement("Ce","<0.02","ppm",T,qualifier="below_detection_limit",detection_limit=.02),
              measurement("Nd",3,"wt.%",T)]
        vals = _trace(rows,fields,ref,T)["values"]
        self.assertEqual([v["reason"] for v in vals],["ambiguous_measurements","censored","unit_method_or_set_mismatch"])
        self.assertIsNone(vals[1]["ratio"])
        rows=[measurement("La", -1,"ppm",T),measurement("Ce"," ","ppm",T,qualifier="missing")]
        self.assertEqual([v["reason"] for v in _trace(rows,fields,ref,T)["values"]],
                         ["negative_concentration","blank","missing"])
        rows=[measurement("La",2,"ppm",{**T, "method":"LA-ICP-MS"})]
        self.assertEqual(_trace(rows,fields,ref,T)["values"][0]["reason"], "unit_method_or_set_mismatch")

    def test_major_explicit_closure_against_exact_rationals(self):
        rows = major_rows()+[measurement("LOI",4,"wt.%",M),measurement("CO2",2,"wt.%",M),
                             measurement("Total",96,"wt.%",M)]
        fields,_,_ = _parameters(C,M)
        result = _major(rows,fields,M)
        exact_sum = sum(map(lambda x:Fraction(str(x)),OX_VAL))
        self.assertEqual(result["measured_sum_wt_pct"],float(exact_sum))
        self.assertEqual(result["exclusions"],[])
        self.assertAlmostEqual(sum(v["closed_pct"] for v in result["values"]),100)
        for v in result["values"]:
            expected = 100 * Fraction(str(OX_VAL[OX.index(v["field"])])) / exact_sum
            self.assertAlmostEqual(v["closed_pct"],float(expected))
        self.assertEqual(result["diagnostic_measurements_not_in_sum"]["CO2"],["CO2/wt.%"])
        self.assertEqual(result["diagnostic_measurements_not_in_sum"]["LOI"],["LOI/wt.%"])
        rows[10]["raw_token"] = "75"
        rows[11]["raw_token"] = "25"
        self.assertEqual(_major(rows,fields,M)["values"],result["values"])

    def test_major_missing_oxide_blocks_entire_recalculation(self):
        fields,_,_ = _parameters(C,M)
        rows=major_rows()
        for change, expected in [({"raw_token":"<0.02","qualifier":"below_detection_limit"},"censored"),
                                 ({"raw_token":"0","unit":"ppm"},"unit_method_or_set_mismatch"),
                                 ({"raw_token":"101"},"oxide_exceeds_100_wt_percent"),
                                 ({"raw_token":"-1"},"negative_concentration")]:
            result=_major([*rows[:2], {**rows[2],**change},*rows[3:]],fields,M)
            self.assertTrue(all(v["closed_pct"] is None for v in result["values"]))
            self.assertIn("Al2O3:"+expected,result["exclusions"])
        rows[2]["raw_token"]="0"
        self.assertEqual(_major(rows,fields,M)["values"][2]["closed_pct"],0.)
        rows.pop(2)
        self.assertIn("Al2O3:missing",_major(rows,fields,M)["exclusions"])
        self.assertIn("zero_denominator",_major([{**r,"raw_token":"0"} for r in major_rows()],fields,M)["exclusions"])

    def test_individual_bad_wt_percent_excluded_but_excess_sum_warned_per_analysis(self):
        fields, _, _ = _parameters(C,M)
        for token in ("-1","950"):
            rows = major_rows()
            rows[0]["raw_token"] = token
            out = _major(rows, fields, M)
            self.assertTrue(out["exclusions"])
            self.assertTrue(all(v["closed_pct"] is None for v in out["values"]))
            self.assertEqual(out["values"][0]["measurement_ids"],[rows[0]["measurement_id"]])
            self.assertEqual(rows[0]["raw_token"],token)
        for first, following, sum_wt in [(10.,10.,100.), (10.01,10.,100.01), (95.,95.,950.)]:
            rows = major_rows()
            for i, row in enumerate(rows):
                row["raw_token"] = str(first if i == 0 else following)
            out = _major(rows, fields, M)
            self.assertEqual(out["measured_sum_wt_pct"],sum_wt)
            self.assertEqual(out["exclusions"],[])
            self.assertAlmostEqual(sum(v["closed_pct"] for v in out["values"]),100.)
            if sum_wt == 100.:
                self.assertEqual(out["warnings"],[])
            else:
                warning, = out["warnings"]
                self.assertEqual(warning["code"],"measured_oxide_sum_above_100_wt_pct")
                self.assertEqual(warning["measured_sum_wt_pct"],sum_wt)
                self.assertAlmostEqual(warning["excess_wt_pct"],sum_wt - 100.)

    def test_iron_form_is_not_converted_guessed_or_double_counted(self):
        rows=major_rows()
        fields,_,_=_parameters(C,M)
        separate={**M,"iron_basis":"as_reported_separate_FeO_Fe2O3"}
        both,_,_=_parameters(C,separate)
        rows[-1]["reported_fe_form"]="FeO"
        self.assertIn("FeOt:unconfirmed_or_different_iron_form", _major(rows,fields,M)["exclusions"])
        self.assertIn("FeO:missing",_major(rows,both,separate)["exclusions"])
        rows=major_rows()
        rows += [measurement(f,v,"wt.%",M,reported_fe_form=f,fe_handling="strictly_as_reported_no_conversion")
                 for f,v in [("FeO",3),("Fe2O3",4)]]
        total_mode, two_mode = _major(rows,fields,M),_major(rows,both,separate)
        self.assertAlmostEqual(total_mode["measured_sum_wt_pct"]-two_mode["measured_sum_wt_pct"],1.)
        self.assertEqual(two_mode["other_iron_measurements_not_in_sum"],["FeOt/wt.%"])

    def test_legacy_total_iron_source_header_blocks_split_closure(self):
        separate={**M,"iron_basis":"as_reported_separate_FeO_Fe2O3"}
        fields,_,_=_parameters(C,separate)
        real_split=major_rows()[:-1]+[measurement(f,v,"wt.%",M,reported_fe_form=f,
                    fe_handling="strictly_as_reported_no_conversion",source_column_name=f+" [wt.%]")
                    for f,v in [("FeO",3),("Fe2O3",4)]]
        positive=_major(real_split,fields,separate)
        self.assertEqual(positive["exclusions"],[])
        self.assertAlmostEqual(sum(v["closed_pct"] for v in positive["values"]),100.)
        for i,header in [(-2,"FeO* (wt.%)"),(-1,"Fe2O3(T) (wt.%)"),(-2,"FeO(t) (wt.%)")]:
            dirty=[dict(r) for r in real_split]
            dirty[i]["source_column_name"]=header
            before=json.dumps(dirty,sort_keys=True)
            result=_major(dirty,fields,separate)
            field=dirty[i]["canonical_field"]
            self.assertIn(field+":original_header_iron_mismatch",result["exclusions"])
            self.assertTrue(all(v["closed_pct"] is None for v in result["values"]))
            evidence=next(v for v in result["values"] if v["field"]==field)["iron_source_evidence"]
            self.assertEqual(evidence["source_header"],header)
            self.assertEqual(evidence["stored_form"],field)
            self.assertEqual(json.dumps(dirty,sort_keys=True),before)
        # Correct total-iron label for total basis remains valid, no guessed split.
        rows=major_rows(); rows[-1]["source_column_name"]="FeO* (wt.%)"
        fields,_,_=_parameters(C,M)
        self.assertFalse(_major(rows,fields,M)["exclusions"])

    def test_legacy_iron_header_real_project_normalization_review_read_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp); db=root/"rock.sqlite"; src=root/"synthetic.csv"
            fields=OX[:-1]+["FeO","Fe2O3"]
            src.write_text("Analysis,"+",".join(f"{f} [wt.%]" for f in fields)+"\nA,"+
                           ",".join(map(str,OX_VAL[:-1]+[3,4]))+"\n",encoding="utf-8")
            recipe=suggest_import_recipe(src)["recipe"]
            for field in recipe["sections"][0]["mappings"]:
                if field["target_role"]=="measurement":
                    field.update(method=M["method"],measurement_set=M["measurement_set"])
            recipe["semantic_fingerprint"]=semantic_fingerprint(recipe)
            plan=create_import_plan(inspect_source(src),recipe)["planned_records"]
            recipe["global_decisions"]["sample_assignments"]={plan[0]["preview_id"]:{
                "sample_id":str(uuid4()),"sample_name":"Synthetic control","mode":"new",
                "decided_at":"2027-01-01T00:00:00Z"}}
            recipe["semantic_fingerprint"]=semantic_fingerprint(recipe)
            apply_import_plan(db,src,recipe)
            with closing(open_project(db)) as conn,conn:
                row=conn.execute("SELECT * FROM rock_active_analysis").fetchone()
                aid=row["analysis_id"]
                conn.execute("INSERT INTO analysis_domain_revision VALUES (?,1,'whole-rock','Tester','known test','now')",(aid,))
                cohort={**C,**{k:row[k] for k in ("source_id","sheet_name","block_id")}}
            opts={**M,"iron_basis":"as_reported_separate_FeO_Fe2O3"}
            request={"kind":"analysis_snapshot","analysis_ids":[aid]}
            def review():
                before=(db.read_bytes(),src.read_bytes())
                out=review_rock_normalization(db,request,cohort,opts)
                self.assertEqual((db.read_bytes(),src.read_bytes()),before)
                return out
            good=review()
            self.assertEqual(good["counts"]["calculated_analyses"],1)
            self.assertEqual(good["method"]["version"],"1.0.2")
            self.assertAlmostEqual(good["results"][0]["measured_sum_wt_pct"],91.)
            # A disposable synthetic database mimics the historical parser's
            # wrong canonical field. This is NOT a user project or data repair.
            with closing(open_project(db)) as conn,conn:
                conn.execute("UPDATE measurement SET source_column_name='FeO* (wt.%)' WHERE canonical_field='FeO'")
            bad=review()
            self.assertEqual(bad["counts"]["calculated_analyses"],0)
            self.assertIn("FeO:original_header_iron_mismatch",bad["results"][0]["exclusions"])
            self.assertTrue(all(v["closed_pct"] is None for v in bad["results"][0]["values"]))
            stored=next(m for m in bad["input"]["analysis_audit"][0]["source_measurements"] if m["canonical_field"]=="FeO")
            self.assertEqual(stored["source_column_name"],"FeO* (wt.%)")
            self.assertEqual(stored["reported_fe_form"],"FeO")
            self.assertEqual(stored["raw_token"],"3")

    def test_invalid_reference_scope_and_missing_explicit_iron(self):
        for opts in ({**T,"fields":["Ce","La"]},{**T,"reference_id":None},{**T,"reference_id":"absent"},
                     {**T,"fields":["La","La"]},{**M,"iron_basis":"all_iron"},{**M,"method":"unknown"}):
            with self.assertRaises(ValueError): _parameters(C,opts)
        with self.assertRaises(ValueError): _parameters({**C,"basis_note":""},M)

    def test_real_project_csv_to_ndjson_stable_retract_and_mixed_scope(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp); path=root/"project.sqlite"; src=root/"synthetic.csv"
            src.write_text("Analysis,La [ppm],Ce [ppb],Nd [ppm]\nA,0.474,306,0\nB,<0.01,612,0.467\n"
                           "C,0.237,612,0.467\nD,0.237,612,0.467\nE,0.237,612,0.467\n",encoding="utf-8")
            recipe=suggest_import_recipe(src)["recipe"]
            for field in recipe["sections"][0]["mappings"]:
                if field["target_role"]=="measurement":
                    field.update(method=T["method"],measurement_set=T["measurement_set"])
            recipe["semantic_fingerprint"]=semantic_fingerprint(recipe)
            planned=create_import_plan(inspect_source(src),recipe)["planned_records"]
            recipe["global_decisions"]["sample_assignments"]={
                r["preview_id"]:{"mode":"new","sample_id":str(UUID(int=i//2+1)), "sample_name":f"S{i//2+1}",
                                 "decided_at":"2026-12-10T00:00:00Z"} for i,r in enumerate(planned[:4])}
            recipe["semantic_fingerprint"]=semantic_fingerprint(recipe)
            apply_import_plan(path,src,recipe)
            with closing(open_project(path)) as db,db:
                rows=db.execute("SELECT * FROM rock_active_analysis ORDER BY source_row_number").fetchall()
                ids=[r["analysis_id"] for r in rows]
                for i,domain in [(0,"whole-rock"),(1,"whole-rock"),(2,"mineral"),(4,"whole-rock")]:
                    db.execute("INSERT INTO analysis_domain_revision VALUES (?,1,?,'Tester','provenance','now')",(ids[i],domain))
                cohort={**C,**{k:rows[0][k] for k in ("source_id","sheet_name","block_id")}}
            request={"kind":"analysis_snapshot","analysis_ids":ids}
            def read(c):
                return handle_request({"protocol_version":"1.0","request_id":str(uuid4()),
                    "command":"project.rocks.normalization.review","payload":{"project_database_path":str(path),
                    "input":request,"cohort":c,"options":T}})
            digest=lambda p: hashlib.sha256(p.read_bytes()).hexdigest()
            before=digest(path),digest(src)
            reply=read(cohort)
            self.assertIn("result",reply)
            result=reply["result"]
            self.assertEqual(result,read(cohort)["result"])
            self.assertEqual(result,json.loads(json.dumps(result,allow_nan=False)))
            self.assertEqual((digest(path),digest(src)),before)
            self.assertEqual(result["counts"],{"selected_analyses":5,"in_scope_analyses":2,"calculated_analyses":2})
            self.assertEqual(len(result["pattern_plot"]["series"]),2)
            self.assertEqual(len({r["sample_id"] for r in result["results"]}),1)  # two repeats; never merged
            out={r["analysis_id"]:r for r in result["results"]}
            self.assertEqual([v["ratio"] for v in out[ids[0]]["values"]],[2,.5,0])
            self.assertEqual(out[ids[1]]["values"][0]["reason"],"censored")
            self.assertTrue(result["pattern_plot"]["y_ticks"])
            audit={a["analysis_id"]:a for a in result["input"]["analysis_audit"]}
            self.assertEqual({m["source_cell"] for m in audit[ids[0]]["source_measurements"]},{"B2","C2","D2"})
            self.assertIn("not_confirmed_whole_rock",audit[ids[2]]["scope_exclusions"])
            self.assertIn("not_confirmed_whole_rock",audit[ids[3]]["scope_exclusions"])
            self.assertIn("no_confirmed_sample",audit[ids[4]]["scope_exclusions"])
            self.assertEqual(read({**cohort,"block_id":"different"})["result"]["counts"]["in_scope_analyses"],0)
            retract_latest_import(path,reason="validation")
            self.assertEqual(read(cohort)["error"]["details"]["parameter"],"unavailable_or_retracted_analysis")

    def test_imported_xrf_preserves_fe_form_loi_co2_and_missing_mno(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp); path=root/"rock.sqlite"; src=root/"xrf.csv"
            fields=[*OX,"LOI","CO2"]
            header="Analysis,"+",".join(f"{f} [wt.%]" for f in fields)
            src.write_text(header+"\nA,"+",".join(map(str,[*OX_VAL,4,2]))+"\nB,"+
                           ",".join(str(v) if f!="MnO" else "<0.02" for f,v in zip(fields,[*OX_VAL,5,3]))+"\n",
                           encoding="utf-8")
            recipe=suggest_import_recipe(src)["recipe"]
            for field in recipe["sections"][0]["mappings"]:
                if field["target_role"]=="measurement":
                    field.update(method=M["method"],measurement_set=M["measurement_set"])
            recipe["semantic_fingerprint"]=semantic_fingerprint(recipe)
            planned=create_import_plan(inspect_source(src),recipe)["planned_records"]
            recipe["global_decisions"]["sample_assignments"]={r["preview_id"]:{
                "sample_id":str(uuid4()),"sample_name":str(i),"mode":"new","decided_at":"2026-12-10T00:00:00Z"}
                for i,r in enumerate(planned)}
            recipe["semantic_fingerprint"]=semantic_fingerprint(recipe)
            apply_import_plan(path,src,recipe)
            with closing(open_project(path)) as db,db:
                rows=db.execute("SELECT * FROM rock_active_analysis ORDER BY source_row_number").fetchall()
                ids=[r["analysis_id"] for r in rows]
                db.executemany("INSERT INTO analysis_domain_revision VALUES (?,1,'whole-rock','Tester','known test','now')",
                               [(aid,) for aid in ids])
                cohort={**C, **{k:rows[0][k] for k in ("source_id","sheet_name","block_id")}}
            before=path.read_bytes(),src.read_bytes()
            r=review_rock_normalization(path,{"kind":"analysis_snapshot","analysis_ids":ids},cohort,M)
            self.assertEqual(r["counts"]["calculated_analyses"],1)
            out={row["analysis_id"]:row for row in r["results"]}
            self.assertIsNone(r["pattern_plot"])
            self.assertIn("MnO:censored",out[ids[1]]["exclusions"])
            self.assertAlmostEqual(out[ids[0]]["measured_sum_wt_pct"],92.)
            self.assertEqual(set(out[ids[0]]["diagnostic_measurements_not_in_sum"]).intersection({"LOI","CO2"}),{"LOI","CO2"})
            for field in ("LOI","CO2"):
                self.assertEqual(len(out[ids[0]]["diagnostic_measurements_not_in_sum"][field]),1)
            self.assertEqual((path.read_bytes(),src.read_bytes()),before)
