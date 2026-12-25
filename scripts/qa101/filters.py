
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





from petrolab.clean_table import classify_clean_table
from petrolab.import_preview import inspect_source
run=root/'filters'
run.mkdir(parents=True)
db=run/'project.sqlite'
source=run/'filter.csv'
source.write_text("Analysis,SiO2 [wt.%],MgO [wt.%]\nValue,40,12\nZero,41,0\nMissing,42,\nTrace,43,<0.01\n",encoding='utf8')
s=Service()
try:
 recipe=classify_clean_table(inspect_source(source))['recipe']
 s.call('import.plan.apply',source_path=str(source),recipe=recipe)
 assert s.call('analysis.query')['total']==4
finally:
 s.close()
