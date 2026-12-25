
import csv
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
from uuid import uuid4
from openpyxl import load_workbook

root = Path("build/main-a3982cb").resolve()
exe = Path(os.environ.get("PETROLAB_QA_SERVICE", root / "image/PFiles/PetroLab/binaries/petrolab-service.exe")).resolve()
class Service:
    def __init__(self):
        self.p = subprocess.Popen([exe],stdin=subprocess.PIPE,stdout=subprocess.PIPE,text=True,encoding="utf-8")
    def close(self):
        self.p.stdin.close()
        assert self.p.wait(timeout=30)==0
        self.p.stdout.close()
    def call(self, cmd, error=None, **args):
        env={"protocol_version":"1.0","request_id":str(uuid4()),"command":cmd,
             "payload":{"project_database_path":str(db),**args}}
        self.p.stdin.write(json.dumps(env)+"\n")
        self.p.stdin.flush()
        out=json.loads(self.p.stdout.readline())
        assert out["request_id"]==env["request_id"]
        if error:
            assert out["error"]["code"]==error,out
            return out["error"]
        assert "result" in out,out
        return out["result"]




run=root/"check-portable-checkpoint"
run.mkdir()
db=run/"project.sqlite"
sender=run/"sender"
sender.mkdir()
db=sender/"project.sqlite"
s=Service()
for name,rows in [("first.csv","A,41,20,39\nB,42,19,39"),("second.csv","C,51,21,28\nD,52,21,27")]:
    path=sender/name
    path.write_text("Analysis,SiO2 (wt.%),Al2O3 (wt.%),MgO (wt.%)\n"+rows+"\n",encoding="utf-8")
    recipe=s.call("import.recipe.suggest",source_path=str(path))["recipe"]
    s.call("import.plan.apply",source_path=str(path),recipe=recipe)
rows=s.call("project.analyses.list")["analyses"]
by_label={r["identity"]["Analysis"]:r for r in rows}
ids=[by_label[key]["analysis_id"] for key in "ABCD"]
first=by_label["A"]["source_id"]
second=by_label["C"]["source_id"]
marked=[ids[0],ids[2]]
axes={x["field"]:x for x in s.call("plot_data.catalog",analysis_ids=ids)["axes"]}
panels=[{"id":str(uuid4()),"kind":"binary","axes":[axes["SiO2"],axes["MgO"]]},
        {"id":str(uuid4()),"kind":"ternary","axes":[axes["SiO2"],axes["Al2O3"],axes["MgO"]]}]
layout=s.call("plot_spec.save",name="Panels at departure",analysis_ids=ids,panels=panels,colors={},hidden_source_ids=[second])
view=s.call("table_view.save",name="First source",columns=[{"field":"source","order":0,"visible":True,"width_px":None}],
    sort=[{"field":"source","direction":"ascending"}],
    filters=[{"id":str(uuid4()),"field":"source","operator":"equals","value":first,"enabled":True}])
state={"data_universe":{"dataset_ids":[],"work_group_ids":[],"analysis_ids":[]},
       "table_view_id":view["id"],"plot_specification_ids":[layout["id"]],"source_visibility":[],
       "selection_restore_policy":"restore_exact_if_available","selection_analysis_ids":marked,
       "active_calculation_run_id":None,"active_surface":"plotting"}
snapshot=s.call("workspace.snapshot.save",name="Continue on another computer",state=state)
archive=run/"transfer.petrolab"
hashes=lambda folder:{str(p.relative_to(folder)):sha256(p.read_bytes()).hexdigest() for p in folder.rglob("*") if p.is_file()}
initial=hashes(sender)
s.call("project.archive.export",output_path=str(archive),level="full")
s.close()
assert hashes(sender)==initial
disconnected=run/"sender-disconnected"
assert sender.resolve().is_relative_to(root) and disconnected.resolve().is_relative_to(root)
sender.rename(disconnected)
dest=run/"recipient"
db=dest/"project.sqlite"
s=Service()
restored=s.call("project.archive.restore",archive_path=str(archive),destination_path=str(dest))
assert Path(restored["project_database_path"])==db
assert s.call("workspace.snapshot.open",id=snapshot["id"])=={"snapshot":snapshot,"migration_report":[]}
assert s.call("table_view.list")["views"][0]==view
assert s.call("plot_spec.open",id=layout["id"])==layout
assert s.call("project.analyses.list")["analyses"]==rows
for panel in panels:
    projected=s.call("plot_data.query",analysis_ids=ids,kind=panel["kind"],axes=panel["axes"],hidden_source_ids=layout["hidden_source_ids"])
    assert {pt["analysis_id"] for pt in projected["points"]}==set(ids[:2])
s.close()
assert hashes(disconnected)==initial and not sender.exists()
report={"build":json.loads(Path(os.environ["PETROLAB_QA_BUILD_INFO"]).read_text("utf-8-sig")),
        "snapshotId":snapshot["id"],"restoredSelection":marked,"layoutId":layout["id"],
        "tableViewId":view["id"],"tableSourceFilter":first,"hiddenPlotSourceId":second,
        "visibleInBothPanels":ids[:2],"archiveSha256":sha256(archive.read_bytes()).hexdigest(),
        "sameAnalysesAndDefinitionsAfterRestore":True,"originalPathsUnavailable":True,"senderFilesUnchanged":True}
(run/"checkpoint-acceptance.json").write_text(json.dumps(report,indent=2)+"\n",encoding="utf-8")
print(run)



print('Verified', sorted(report))
