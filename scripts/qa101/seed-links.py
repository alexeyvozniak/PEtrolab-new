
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




from test_import_preview import FIXTURE, fixture_recipe
from zipfile import ZipFile
from petrolab.clean_table import classify_clean_table
from petrolab.import_preview import inspect_source
for name in ['publication','ok','blocked']:
 run=root/name
 run.mkdir(parents=True)
 db=run/'project.sqlite'
 s=Service()
 try:
  if name=='publication':
   docs={'first.csv':'Analysis,SiO2 [wt.%],DOI\nA1,40,10.1234/article\nB,41,10.1234/other\n',
         'second.csv':'Analysis,SiO2 [wt.%]\n'+''.join(f'A{i},42\n' for i in range(1,61))}
  elif name=='ok':
   docs={'original.csv':'Analysis,SiO2 [wt.%],FeOt [wt.%]\nA1,41,12\nA2,42,13\n'}
  else:
   docs={}
  for filename,content in docs.items():
   source=run/filename
   source.write_text(content,encoding='utf8')
   recipe=classify_clean_table(inspect_source(source))['recipe']
   s.call('import.plan.apply',source_path=str(source),recipe=recipe)
  if name=='publication':
   assert s.call('analysis.query')['total']==62
   continue
  if name=='ok':
   target=run/'candidate.csv'
   target.write_text(docs['original.csv'].replace('41,12','44,12'),encoding='utf8')
  else:
   result=s.call('import.plan.apply',source_path=str(FIXTURE),recipe=fixture_recipe())
   target=run/'candidate.xlsx'
   with ZipFile(FIXTURE) as src, ZipFile(target,'w') as dst:
    for m in src.infolist():
     data=src.read(m)
     if m.filename=='xl/worksheets/sheet2.xml':
      assert b'Li (ppm)' in data
      data=data.replace(b'Li (ppm)',b'Li (ppb)',1)
     dst.writestr(m,data)
   refused=s.call('import.recipe.open_revision',source_path=str(target),recipe_revision_id=result['recipe_revision_id'])
   assert refused['status']=='incompatible' and refused['recipe'] is None
  s.call('import.workspace.create',sources=[dict(staged_path=str(target))])
 finally:
  s.close()
