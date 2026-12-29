
import sys
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
from uuid import uuid4
from openpyxl import Workbook

root = Path("build/main-a3982cb").resolve()
exe = Path(os.environ["PETROLAB_QA_SERVICE"]).resolve()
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





root.mkdir(parents=True,exist_ok=True)
run=root/"upgrade-points"
if sys.argv[1]=="seed":
 run.mkdir()
db=run/"project.sqlite"
src=run/"EPMA-SIMS.xlsx"
if sys.argv[1]=="verify":
 s=Service()
 rows=s.call("project.analyses.list")["analyses"]
 s.close()
 before=json.loads((run/"before.json").read_text())
 assert len(rows)==len(before["rows"])==2
 assert sha256(src.read_bytes()).hexdigest()==before["sha"]
 for a,b in zip(before["rows"],rows,strict=True):
  i=a["source_row_number"]-1
  assert a["identity"]["Point"]==f"S0{i}"
  assert b["identity"]=={"Analysis":f"A{i}","Sample":"S1","Point EPMA":f"E0{i}","Point SIMS":f"S0{i}"}
  assert {k:v for k,v in a.items() if k!="identity"}=={k:v for k,v in b.items() if k!="identity"}
  print(b["identity"],[(m["source_cell"],m["raw_token"],m["method"],m["unit"]) for m in b["measurement_list"]])
 (run/"after.json").write_text(json.dumps(rows,indent=2))
 sys.exit(0)
book=Workbook()
tab=book.active
tab.title="Measurements"
tab.append(["Analysis","Sample","Mineral","Generation","Point EPMA","Ni","Point SIMS","Ni"])
tab.append(["A1","S1","olivine","core","E01",0.15,"S01",1500])
tab.append(["A2","S1","olivine","rim","E02",0,"S02","<0.02"])
book.create_sheet("Graph").append(["Graph helpers"])
book.create_sheet("Notes").append(["No raw measurements"])
book.save(src)
book.close()
original=src.read_bytes()
s=Service()
draft=s.call("import.workspace.create",sources=[{"staged_path":str(src)}])
session=draft["session"]
blocks=draft["active"]["recipe"]["sections"]
print("blocks",len(blocks),session["readiness"]["blocking_reason_codes"],flush=True)
assert len(blocks)==1
decisions=[]
for i,method,point,unit in [(5,"EPMA","Point EPMA","wt.%"),(7,"SIMS","Point SIMS","ppm")]:
 base=dict(block_id=blocks[0]["block_id"],source_axis="column")
 decisions.append(dict(**base,source_index=i,target="Measurement",canonical_field="Ni",unit=unit,method=method,measurement_set=method))
changed=s.call("import.workspace.apply_decision",workspace_id=session["workspace_id"],expected_revision=session["draft_revision"],source_id=session["active_source_id"],decision={"kind":"mappings","decisions":decisions})
session=changed["session"]
assert session["readiness"]["ready_to_commit"],session["readiness"]
result=s.call("import.workspace.commit",workspace_id=session["workspace_id"],expected_revision=session["draft_revision"])
assert (result["analysis_count"],result["measurement_count"])==(2,4)
s.close()
s=Service()
rows=s.call("project.analyses.list")["analyses"]
s.close()
assert len(rows)==2
assert "UNIT_REQUIRES_REVIEW" in draft["session"]["readiness"]["blocking_reason_codes"]
assert not draft["session"]["readiness"]["ready_to_commit"]
assert src.read_bytes()==original
(run/"before.json").write_text(json.dumps({"sha":sha256(original).hexdigest(),"rows":rows},indent=2))

