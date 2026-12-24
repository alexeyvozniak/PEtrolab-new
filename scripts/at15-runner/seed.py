
import csv
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
from uuid import uuid4


root = Path("build/main-d993bb3").resolve()
exe = Path(os.environ.get("PETROLAB_QA_SERVICE", root / "image/PFiles/PetroLab/binaries/petrolab-service.exe")).resolve()
run = root / "photo-route"
run.mkdir(parents=True)
db = run / "project.sqlite"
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



from io import BytesIO
from pathlib import Path
from shutil import copyfile,copytree
from zipfile import ZipFile
from PIL import Image,ImageDraw


seed=run/"first.csv"
incoming=run/"second.csv"
head="Analysis,Sample,SiO2 (wt.%),MgO (wt.%)\n"
seed.write_text(head+"S1,K-17,38,12\n",encoding="utf8")
incoming.write_text(head+"A1,K-17,39,19\nA2,K-17,40,22\nA3,K-17,<DL,16\n",encoding="utf8")
def start(s, path):
    return s.call("import.workspace.create",sources=[{"staged_path":str(path)}])
def command(s,state,operation,**fields):
    z=state["session"]
    return s.call("import.workspace."+operation,workspace_id=z["workspace_id"],source_id=z["active_source_id"],
                  expected_revision=z["draft_revision"],**fields)
def assign(s,state,row,mode,error=None,**fields):
    return command(s,state,"apply_decision",error=error,decision={"kind":"sample_assignment","preview_ids":[row],"mode":mode,**fields})
def ids(state):
    return [r["preview_id"] for r in state["active"]["plan"]["planned_records"]]

s=Service()
state=start(s,seed)
state=assign(s,state,ids(state)[0],"new",sample_name="K-17")
command(s,state,"commit")
items=s.call("project.analyses.list")["analyses"]
existing=items[0]["sample_association"]["sample_id"]
state=start(s,incoming)
records=state["active"]["plan"]["planned_records"]
assert all(r["sample_association"]["sample_id"] is None for r in records)
a,b,c=ids(state)
state=assign(s,state,a,"existing",sample_id=existing)
state=assign(s,state,b,"new",sample_name="K-17 B")
command(s,state,"commit")
s.close()
photo=run/"thin-section-test.png"
with Image.new("RGB",(640,400),"#ab9979") as canvas:
    ImageDraw.Draw(canvas).polygon([(30,42),(512,74),(594,326),(164,369)],fill="#617d74")
    canvas.save(photo)
original=photo.read_bytes()
sha=sha256(original).hexdigest()
s=Service()
analyses=s.call("project.analyses.list")["analyses"]
sample_id=next(x["sample_association"]["sample_id"] for x in analyses if x["identity"]["Analysis"]=="S1")
members=[x["analysis_id"] for x in analyses if x["sample_association"]["sample_id"]==sample_id]
assert len(members)==2
point=s.call("analytical_point.create",sample_id=sample_id,point_name="P-07",analysis_ids=members,link_type="same_point",actor="QA")
point_id=point["analytical_point_id"]
placement={"kind":"point","x_px":124.5,"y_px":160.25}
plan=s.call("media.import.plan",assignments=[{"source_path":str(photo),"ownership_mode":"managed_copy",
  "media_type":"BSE","sample_name":"K-17","thin_section_name":"K-17 TS1","placements":[
  {"analytical_point_id":point_id,"geometry":placement,"cross_sample_exception_reason":None}]}])
s.call("media.import.apply",plan=plan)
item=plan["items"][0]
asset=item["media_asset_id"]
annotation=item["placements"][0]["spatial_annotation_id"]
region_geometry={"kind":"rectangle","x_px":220,"y_px":190,"width_px":150,"height_px":95}
region=s.call("media.region.create",media_asset_id=asset,geometry=region_geometry)
region_id=region["spatial_annotation_id"]

field_photo=run/"field-photo-test.png"
with Image.new("RGB",(640,400),"#a5a58b") as canvas:
    drawing=ImageDraw.Draw(canvas)
    drawing.polygon([(0,110),(640,35),(640,310),(0,400)],fill="#717e70")
    drawing.line([(0,245),(520,178),(640,190)],fill="#ded5b4",width=15)
    canvas.save(field_photo)
field_plan=s.call("media.import.plan",assignments=[{"source_path":str(field_photo),"ownership_mode":"managed_copy",
  "media_type":"Полевое фото","sample_name":"K-17","thin_section_name":None,"placements":[]}])
s.call("media.import.apply",plan=field_plan)
context={"locality":"Учебное обнажение 12","storage":"Ящик 4, кассета B","collection_position":"2,4 м от подошвы",
         "collector":"Иванов А.С.","collection_date":"2024-05-15"}
s.call("project.sample.context.save",sample_id=sample_id,context=context,expected_revision=0)
s.call("project.sample.note.add",sample_id=sample_id,author="Иванов А.С.",body="Учебная заметка о полевом образце.")
s.close()
(run/"media-seed.json").write_text(json.dumps({"sampleId":sample_id,"pointId":point_id,"assetId":asset,"annotationIds":[annotation,region_id],"members":members,"analyses":analyses,"originalSha256":sha,"fieldOriginalSha256":sha256(field_photo.read_bytes()).hexdigest()},ensure_ascii=False),encoding="utf-8")
print(run,flush=True)
