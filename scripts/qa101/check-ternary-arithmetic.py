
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




run=root/"check-ternary-arithmetic"
run.mkdir()
db=run/"project.sqlite"
from math import isclose

s=Service()
cases={
    "AFM":("Analysis,Na2O [wt.%],K2O [wt.%],FeOt [wt.%],MgO [wt.%]\n"
           "A1,2,3,15,30\nBdl,<DL,3,15,30\nZero,0,0,0,0\nNegative,2,3,15,-1\n",
           [5,15,30], [.6,.6], {"below_detection_limit","zero_component_sum","negative_component"}),
    "Ratios":("Analysis,La [ppm],Ce [ppm],Nd [ppm],Yb [ppb]\n"
              "P1,2,4,6,2000\nZero,2,4,6,0\nBdl,2,4,6,<DL\nNegative,-2,-4,-6,-2000\n",
              [1,2,3], [7/12,.5], {"zero_denominator","below_detection_limit","negative_operand"}),
}
report={}
sources={}
for name,(original,values,xy,reasons) in cases.items():
    path=run/f"{name}.csv"
    path.write_text(original,encoding="utf-8",newline="")
    sources[path]=path.read_bytes()
    source_path=str(path)
    recipe=s.call("import.recipe.suggest",source_path=source_path)["recipe"]
    s.call("import.plan.apply",source_path=source_path,recipe=recipe)
    analyses=s.call("project.analyses.list")["analyses"]
    ids=[a["analysis_id"] for a in analyses if a["source_name"]==path.name]
    assert len(ids)==4
    catalog={axis["field"]:axis for axis in s.call("plot_data.catalog",analysis_ids=ids)["axes"]}
    if name=="AFM":
        alkalis={**catalog["Na2O"],"field":"Na2O + K2O","calculation":{
            "operation":"sum","version":1,"operands":[catalog["Na2O"],catalog["K2O"]]}}
        axes=[alkalis,catalog["FeOt"],catalog["MgO"]]
    else:
        axes=[{**catalog[element],"field":f"{element}/Yb","unit":"ratio","calculation":{
            "operation":"ratio","version":1,"operands":[catalog[element],catalog["Yb"]]}} for element in ("La","Ce","Nd")]
    query={"kind":"ternary","axes":axes,"analysis_ids":ids}
    projection=s.call("plot_data.query",**query)
    point,=projection["points"]
    assert point["values"]==values,(point,values)
    assert all(isclose(point[k],v,abs_tol=1e-12) for k,v in zip(("u","v"),xy,strict=True))
    assert {e["reason"] for e in projection["exclusions"]}==reasons
    if name=="AFM":
        assert point["axis_inputs"][1]["measurements"][0]["reported_fe_form"]=="FeOt"
    layout=s.call("plot_spec.save",name=name,analysis_ids=ids,panels=[{"id":str(uuid4()),"kind":"ternary","axes":axes}],colors={})
    s.close()
    s=Service()
    reopened=s.call("plot_spec.open",id=layout["id"])
    assert reopened==layout
    rebound=[{k:v for k,v in axis.items() if k not in {"scale","manual_range"}} for axis in reopened["panels"][0]["axes"]]
    assert s.call("plot_data.query",**{**query,"axes":rebound})==projection
    assert s.call("project.analyses.list")["analyses"]==analyses
    report[name]={"restoredLayoutId":layout["id"],"included":point,"axes":axes,"excluded":projection["exclusions"]}
s.close()
assert all(path.read_bytes()==original for path,original in sources.items())
out=run/"acceptance.json"
report["sourceSha256"]={path.name:sha256(original).hexdigest() for path, original in sources.items()}
report["build"]=json.loads(Path(os.environ["PETROLAB_QA_BUILD_INFO"]).read_text("utf-8-sig"))
out.write_text(json.dumps(report,indent=2,ensure_ascii=False)+"\n",encoding="utf-8")
print(out)


print('Verified', sorted(report))
