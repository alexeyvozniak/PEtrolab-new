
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




run=root/"check-correction-selection"
run.mkdir()
db=run/"project.sqlite"
from openpyxl import Workbook
from petrolab.import_preview import semantic_fingerprint

def write(path, name, value):
    w=Workbook()
    w.active.append(["Analysis","F (wt.%)"])
    w.active.append([name,value])
    w.save(path)
    w.close()
clean,conflict=run/"confirmed.xlsx",run/"conflict.xlsx"
write(clean,"confirmed",8.5)
write(conflict,"changed_outside",4.5)
original={f.name:f.read_bytes() for f in (clean,conflict)}
s=Service()
for path in (clean,conflict):
    recipe=s.call("import.recipe.suggest",source_path=str(path))["recipe"]
    recipe["ownership_mode"]="linked_external"
    recipe["semantic_fingerprint"]=semantic_fingerprint(recipe)
    s.call("import.plan.apply",source_path=str(path),recipe=recipe)
analyses=s.call("project.analyses.list")["analyses"]
by_label={r["identity"]["Analysis"]:r for r in analyses}
drafts={}
for label,change in [("confirmed","8.75"),("changed_outside","4.75")]:
    row=by_label[label]
    drafts[label]=s.call("edit_draft.save",measurement_id=row["measurement_list"][0]["measurement_id"],new_value=change)
s.close()
write(conflict,"changed_outside",4.6)
external=conflict.read_bytes()
s=Service()
for label,draft in drafts.items():
    stored=s.call("edit_draft.list",analysis_id=by_label[label]["analysis_id"])
    assert stored["drafts"][0]["draft"]["id"]==draft["id"]
result=s.call("edit_draft.commit",draft_id=drafts["changed_outside"]["id"],actor="QA",reason="Check external correction")
assert not result["applied"] and result["draft"]["conflict"]["kind"]=="source_changed"
assert conflict.read_bytes()==external and not list(run.glob("conflict.xlsx.before-edit-*"))
applied=s.call("edit_draft.commit",draft_id=drafts["confirmed"]["id"],actor="QA",reason="Check confirmed correction")
assert applied["applied"]
params=applied["operation"]["parameters"]
assert Path(params["backup_path"]).read_bytes()==original[clean.name]
assert params["after_sha256"]==sha256(clean.read_bytes()).hexdigest()
confirmed=load_workbook(clean,read_only=True)
assert confirmed.active["B2"].value==8.75
confirmed.close()
after=s.call("project.analyses.list")["analyses"]
assert [{k:r[k] for k in ("analysis_id","measurement_list")} for r in after]==[
    {k:r[k] for k in ("analysis_id","measurement_list")} for r in analyses]
selection=[by_label[label]["analysis_id"] for label in ("changed_outside","confirmed")]
file=run/"after-correction-selection.xlsx"
s.call("analysis.selection.export_xlsx",analysis_ids=selection,output_path=str(file))
s.close()
book=load_workbook(file,read_only=True)
def rows(name):
    values=book[name].values
    header=next(values)
    return [dict(zip(header,line,strict=True)) for line in values]
exported=rows("Analyses")
records=rows("Measurements")
assert [r["analysis_id"] for r in exported]==selection
assert [r["source_sha256"] for r in exported]==[sha256(original[name]).hexdigest() for name in (conflict.name,clean.name)]
assert [(r["source_cell"],r["raw_token"],r["unit"]) for r in records]==[("B2","4.5","wt.%"),("B2","8.5","wt.%")]
book.close()
report={"build":json.loads(Path(os.environ["PETROLAB_QA_BUILD_INFO"]).read_text("utf-8-sig")),
        "restoredDraftsAfterRestart":True,"externalChangeRejectedWithoutOverwrite":True,
        "confirmedValueInSource":8.75,"backupSha256":params["before_sha256"],"correctedWorkbookSha256":params["after_sha256"],
        "rawMeasurementsUnchanged":True,"exportedAnalysisIds":selection,
        "exportedSourceHashes":[r["source_sha256"] for r in exported],"exportedMeasurements":records}
(run/"correction-acceptance.json").write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
print(run)



print('Verified', sorted(report))
