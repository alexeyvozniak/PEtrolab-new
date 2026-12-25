
import csv
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
from uuid import uuid4
from openpyxl import load_workbook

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





import tempfile
from openpyxl import Workbook
root.mkdir(parents=True,exist_ok=True)
run=Path(tempfile.mkdtemp(prefix="mixed-methods-",dir=root))
db=run/"project.sqlite"
src=run/"EPMA-SIMS.xlsx"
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
 decisions.append(dict(**base,source_index=i-1,target="Metadata",canonical_field=point))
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
ids=set()
for k,row in enumerate(sorted(rows,key=lambda a:a["source_row_number"]),1):
 n=k+1
 assert row["identity"]=={"Analysis":f"A{k}","Sample":"S1"}
 assert row["sheet_name"]=="Measurements"
 assert row["source_metadata"]["Mineral"]=="olivine"
 assert row["source_metadata"]["Generation"]==("core" if k==1 else "rim")
 assert set(row["measurements"])=={"Ni · EPMA","Ni · SIMS"}
 meta={a["field"]:a for a in row["source_metadata_list"]}
 for method,letter,unit,col,token in [("EPMA","F","wt.%","E",f"E0{k}"),("SIMS","H","ppm","G",f"S0{k}")]:
  m=row["measurements"][f"Ni · {method}"]
  assert m["source_cell"]==f"{letter}{n}" and m["source_header"]=="Ni"
  assert m["method"]==m["measurement_set"]==method and m["unit"]==unit
  ids.add(m["measurement_id"])
  pt=meta[f"Point {method}"]
  assert (pt["raw_token"],pt["source_cell"])==(token,f"{col}{n}")
  expected={"F2":("0.15",0.15),"H2":("1500",1500),"F3":("0",0),"H3":("<0.02",None)}
  assert (m["raw_token"],m["numeric_value"])==expected[m["source_cell"]]
  if m["source_cell"]=="H3":
   assert m["value_status"]=="below_detection_limit" and m["detection_limit"]==0.02
  else:
   assert m["value_status"]=="numeric"
  print(m["source_cell"],m["raw_token"],method,unit,pt["source_cell"],token)
assert len(ids)==4
assert src.read_bytes()==original
(run/"acceptance.json").write_text(json.dumps({"inputSHA256":sha256(original).hexdigest(),"sourceUnchanged":True,"rows":rows},ensure_ascii=False,indent=2),encoding="utf-8")
