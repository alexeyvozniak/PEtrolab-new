from pathlib import Path
from openpyxl import Workbook
import hashlib,sys,subprocess,json,uuid,sqlite3,tempfile
root=Path(sys.argv[1]).resolve()
cmd=[sys.executable,'-m','petrolab.ndjson_service'] if len(sys.argv)==2 else [sys.argv[2]]
def exchange(*commands):
 payload=''.join(json.dumps(dict(protocol_version="1.0",request_id=str(uuid.uuid4()),command=k,payload=dict(project_database_path=str(db),**v)))+'\n' for k,v in commands)
 res=subprocess.run(cmd,input=payload.encode(),capture_output=True,check=True,timeout=180)
 responses=[json.loads(line) for line in res.stdout.splitlines()]
 assert len(responses)==len(commands),res.stderr[-250:]
 for x in responses:assert not x.get("error"),str(x)[:450]
 return [x["result"] for x in responses]
from openpyxl import load_workbook
import sqlite3

import zipfile
d=Path(tempfile.mkdtemp(prefix='cached-',dir=root))
print(d)
db=d/'project.sqlite'
source=d/'mixed.xlsx'
book=Workbook()
sh=book.active
sh.append(['Analysis','SiO2 (wt.%)','MgO (wt.%)','Mg# [ratio]'])
sh.append(['A',41,5,.5])
sh.append(['B','=B2+1',6,'=C3/10'])
sh.append(['C','=B2+2',7,.7])
book.save(d/'seed.xlsx')
with zipfile.ZipFile(d/'seed.xlsx') as z,zipfile.ZipFile(source,'w') as w:
 for f in z.namelist():
  b=z.read(f)
  if f.endswith('/sheet1.xml'):
   b=b.replace(b'<v />',b'<v></v>').replace(b'<v/>',b'<v></v>')
   for expr,v in [(b'B2+1',b'42'),(b'C3/10',b'0.6')]:
    a=b'<f>'+expr+b'</f><v>'
    assert a in b
    b=b.replace(a,a+v)
  w.writestr(f,b)
assert load_workbook(source,data_only=True).active['B3'].value==42
prep,=exchange(('import.workspace.create',dict(sources=[dict(staged_path=str(source))])))
s=prep['session']
print(s['readiness'])
print(str(s['issues'])[:500])
print([(m['source_header'],m.get('measurement_semantics')) for m in prep['active']['recipe']['sections'][0]['mappings']])
(d/'prep.json').write_text(json.dumps(prep,indent=2))
assert not s['readiness']['ready_to_commit'] and s['readiness']['blocking_reason_codes']==['FORMULA_IN_MEASURED_FIELD']
