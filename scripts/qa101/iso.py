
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
run = root / "isotope-search"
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



source=run/"isotopes.csv"
source.write_text("Analysis,87Sr/86Sr [ratio],εNd(t) [epsilon],F [wt.%]\nA,0.72,4,3\nB,0.69,6,1\nC,<0.80,<5,0\nD,0.73,2,2\n",encoding="utf-8")
s=Service()
recipe=s.call("import.recipe.suggest", source_path=str(source))["recipe"]
s.call("import.plan.apply", source_path=str(source),recipe=recipe)
ids={x['identity']:x['analysis_id'] for x in s.call("analysis.query")["analyses"]}
terms={"87Sr/86Sr > 0.7 ratio":["A","D"],"εNd(t) ≥ 4 epsilon":["A","B"],"F > 2 мас.%":["A"],"87Sr/86Sr > 0.7 ppm":[],"87Sr/86Sr > 0.7":[],"εNd(t) > 4 ratio":[]}
for q,expected in terms.items():
 if expected:
  assert s.call('analysis.query.ids',composition=q)['analysis_ids']==[ids[k] for k in expected]
 else:
  s.call('analysis.query',composition=q,error='SEARCH_COMPOSITION_INVALID')
s.close()
(run/'queries.json').write_text(json.dumps(dict(ids=ids,terms=terms,sha=sha256(source.read_bytes()).hexdigest())),encoding="utf8")
print(ids)
