"""Small wholly synthetic project for the actual desktop normalization UI/NDJSON test."""
import json
from contextlib import closing
from pathlib import Path
import sys
from uuid import uuid4

from petrolab.desktop_workflow import suggest_import_recipe
from petrolab.import_apply import apply_import_plan, open_project
from petrolab.import_preview import create_import_plan, inspect_source, semantic_fingerprint

root = Path(sys.argv[1])
root.mkdir(parents=True, exist_ok=True)
dbfile = root / "synthetic.sqlite"
source = root / "test chemistry.csv"
oxides = ["SiO2","TiO2","Al2O3","MnO","MgO","CaO","Na2O","K2O","P2O5","FeOt"]
header = ["Analysis","La [ppm]","Ce [ppb]","Nd [ppm]","Gd [ppm]","Yb [ppm]","Lu [ppm]",*[f"{f} [wt.%]" for f in oxides],"LOI [wt.%]","CO2 [wt.%]"]
rows = [["A",23.7,306,5,3,1,.2,*([11]*10),3,1],
        ["B",2,612,.467,2,1.3,.3,45,1,13,4,8,11,3.2,2.5,.1,8,4,2],
        ["C",12.3,900,.934,3,1,.2,44,1,12,.2,9,10,3,2,.1,7,5,3],
        ["D",14,340,.961,3,1,.2,40,1.3,13,.4,10,11,3.2,1.8,.4,9,6,2],
        ["E",15,408,.86,3,1,.2,39,1.1,14,.2,12,10,3.3,1.9,.2,8,7,3]]
source.write_text("\n".join(",".join(map(str,row)) for row in [header,*rows])+"\n",encoding="utf-8")
recipe = suggest_import_recipe(source)["recipe"]
for f in recipe["sections"][0]["mappings"]:
    if f["target_role"] != "measurement":
        continue
    is_trace = f["source_header"].split(" ")[0] in ("La","Ce","Nd","Gd","Yb","Lu")
    f.update(method="ICP-MS" if is_trace else "XRF",measurement_set="trace" if is_trace else "major")
recipe["semantic_fingerprint"]=semantic_fingerprint(recipe)
planned = create_import_plan(inspect_source(source),recipe)["planned_records"]
recipe["global_decisions"]["sample_assignments"]={r["preview_id"]:{"sample_id":str(uuid4()),"sample_name":name,
    "mode":"new","decided_at":"2026-12-10T00:00:00Z"} for r,name in zip(planned,["S1","S2","S3","S4","Mineral"])}
recipe["semantic_fingerprint"]=semantic_fingerprint(recipe)
apply_import_plan(dbfile,source,recipe)
with closing(open_project(dbfile)) as db,db:
    ids=[r[0] for r in db.execute("SELECT analysis_id FROM rock_active_analysis ORDER BY source_row_number")]
    db.executemany("INSERT INTO analysis_domain_revision VALUES (?,1,?,'tester','synthetic fixture','now')",
                   [(aid,"mineral" if i==4 else "whole-rock") for i,aid in enumerate(ids)])
    analyses=[dict(r) for r in db.execute("SELECT a.*,s.sample_name FROM rock_active_analysis a JOIN sample s USING (sample_id) ORDER BY source_row_number")]
print(json.dumps({"path":str(dbfile),"ids":ids,"analyses":analyses}))
