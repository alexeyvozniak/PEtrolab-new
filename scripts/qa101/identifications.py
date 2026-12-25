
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




run=root/"identifications"
run.mkdir()
from shutil import copyfile
fixtures=Path("fixtures/import/mineral-recognition")
cases={
    "bec-dovaga.csv":[("olivine","high","consistent"),("olivine","high","consistent")],
    "mount-agri.csv":[("orthopyroxene","medium","low_confidence"),("orthopyroxene","medium","low_confidence"),
                      ("clinopyroxene","medium","low_confidence")],
    "epma-averages.csv":[("plagioclase","high","consistent"),(None,"ambiguous","low_confidence"),
                         ("Ti-rich calcic amphibole","medium","low_confidence"),(None,"unresolved","insufficient_input")],
}
data = {}
for name, expected in cases.items():
    source=run/name
    copyfile(fixtures/name,source)
    original=source.read_bytes()
    db=source.with_suffix(".sqlite")
    s=Service()
    current=s.call("import.workspace.create", sources=[{"staged_path":str(source)}])
    def revision():
        session=current["session"]
        return {"workspace_id":session["workspace_id"],"expected_revision":session["draft_revision"]}
    def decide(error=None, **decision):
        return s.call("import.workspace.apply_decision",error=error,**revision(),
                      source_id=current["session"]["active_source_id"],decision=decision)
    current=decide(kind="verify_minerals")
    records=current["active"]["plan"]["planned_records"]
    verified=[r["mineral_verification"] for r in records]
    assert [(r["prediction"],r["confidence"],r["status"]) for r in verified]==expected,(name,verified)
    assert all(r["accepted"] is None for r in verified)
    rejected=None
    if name=="epma-averages.csv":
        assert {candidate["target"] for candidate in verified[1]["candidates"]}=={"clinopyroxene","calcic amphibole"}
        rejected=decide(error="MINERAL_UNRESOLVED",kind="accept_mineral",preview_id=records[1]["preview_id"])
    scopes=current["active"]["mineral_acceptance_scopes"]
    if name!="mount-agri.csv":
        assert len(scopes)==1
        current=decide(kind="accept_mineral",scope_id=scopes[0]["scope_id"])
    else:
        assert scopes==[]
    accepted=[r["mineral_verification"] for r in current["active"]["plan"]["planned_records"]]
    s.call("import.workspace.commit",**revision())
    s.close()
    s=Service()
    saved=s.call("project.mineral_identification.list")["identifications"]
    rows=s.call("project.analyses.list")["analyses"]
    assert len(rows)==len(saved)==len(expected)
    assert [r["reported_mineral"] for r in saved]==[r["reported_mineral"] for r in accepted]
    assert [r["status"] for r in saved]==[r["status"] for r in accepted]
    assert [r["accepted"] for r in saved]==[r["accepted"] for r in accepted]
    assert all(r["accepted"].get("input_fingerprint")==r["input_fingerprint"] for r in saved if r["accepted"])
    if name=="epma-averages.csv":
        low=rows[-1]["measurements"]["K2O"]
        assert low["raw_token"]=="bdl" and low["value_status"]=="below_detection_limit" and low["numeric_value"] is None
        iron=rows[-1]["measurements"]["FeOt"]
        assert iron["raw_token"]=="7.22" and iron["source_cell"]=="J5" and iron["reported_fe_form"]=="FeOt"
    assert source.read_bytes()==original and (fixtures/name).read_bytes()==original
    s.close()
    data[name]={"sourceSha256":sha256(original).hexdigest(),"beforeAcceptance":verified,
                "afterRestart":saved,"ambiguousAcceptanceRejected":rejected}
    print(name,[r["status"] for r in saved],flush=True)
(report:=run/"acceptance.json").write_text(json.dumps({
    "build":json.loads(Path(os.environ["PETROLAB_QA_BUILD_INFO"]).read_text(encoding="utf-8-sig")),
    "sources":data,"sourceBytesUnchanged":True,
},ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
print(report)

