from pathlib import Path
from openpyxl import Workbook
import hashlib,sys,subprocess,json,zipfile,uuid,sqlite3,time
d=Path(__file__).parent.resolve()
source=Path('fixtures/import/real-world/mica+Chl_all_zond.xlsx').resolve()
assert hashlib.sha256(source.read_bytes()).hexdigest()=='81c6978d9893da92f4fe9e32f651ca05c2a170339c8040e2da96e8bbecf1745b'
import re,tempfile
base=source
folder=Path(tempfile.mkdtemp(dir=d,prefix="whitespace-"))
source=folder/"mica-whitespace.xlsx"
print(folder,flush=True)
with zipfile.ZipFile(base) as originalbook,zipfile.ZipFile(source,'x',zipfile.ZIP_DEFLATED) as result:
 for f in originalbook.namelist():
  content=originalbook.read(f)
  if f=='xl/worksheets/sheet1.xml':
   marker=b'<row r="11" spans="1:23">'
   assert content.count(marker)==1
   content=content.replace(marker,marker+b'<c r="A11" t="inlineStr"><is><t xml:space="preserve">   </t></is></c>')
   for col,new in [(b'D',b'<c r="D2"><v>0</v></c>'),(b'E',b'<c r="E2"/>'),(b'F',b'<c r="F2" t="inlineStr"><is><t>&lt;0.01</t></is></c>')]:
    content,n=re.subn(b'<c r="'+col+b'2" s="2"><v>[^<]+</v></c>',new,content)
    assert n==1
  result.writestr(f,content)
original=hashlib.sha256(source.read_bytes()).hexdigest()
db=folder/'mica.sqlite'
assert not db.exists()
cmd=[sys.argv[1]]
def exchange(*commands):
 payload=''.join(json.dumps(dict(protocol_version="1.0",request_id=str(uuid.uuid4()),command=k,payload=dict(project_database_path=str(db),**v)))+'\n' for k,v in commands)
 res=subprocess.run(cmd,input=payload.encode(),capture_output=True,check=True,timeout=160)
 responses=[json.loads(line) for line in res.stdout.splitlines()]
 assert len(responses)==len(commands),res.stderr[-250:]
 for x in responses:assert not x.get("error"),str(x)[:350]
 return [x["result"] for x in responses]
start=time.time()
prep,=exchange(('import.workspace.create',dict(sources=[dict(staged_path=str(source))])))
s=prep['session']

(folder/'mica.json').write_text(json.dumps(prep,ensure_ascii=False),encoding='utf8')
print(s['readiness'],len(prep['active']['plan']['planned_records']))
assert hashlib.sha256(source.read_bytes()).hexdigest()==original
assert not s['readiness']['ready_to_commit'] and 'UNIT_REQUIRES_REVIEW' in s['readiness']['blocking_reason_codes']
assert len(prep['active']['plan']['planned_records'])==22
_,ready=exchange(('import.workspace.restore',{}),('import.workspace.apply_bulk_decision',dict(workspace_id=s['workspace_id'],expected_revision=s['draft_revision'],source_id=s['active_source_id'],decision=dict(kind='unit',unit='wt.%',bulk_scope_id=prep['active']['bulk_unit_scopes'][0]['bulk_scope_id']))))
s=ready['session']
print(s['readiness'])
assert s['readiness']['ready_to_commit']
_,saved=exchange(('import.workspace.restore',{}),('import.workspace.commit',dict(workspace_id=s['workspace_id'],expected_revision=s['draft_revision'])))
data,=exchange(('project.analyses.list',dict(limit=100)))
assert len(data['analyses'])==22
(folder/'mica-reopened.json').write_text(json.dumps(data,ensure_ascii=False),encoding='utf8')
assert hashlib.sha256(source.read_bytes()).hexdigest()==original
print(saved['analysis_count'],saved['measurement_count'])

assert hashlib.sha256(base.read_bytes()).hexdigest()=='81c6978d9893da92f4fe9e32f651ca05c2a170339c8040e2da96e8bbecf1745b'
rows=data['analyses']
assert sorted(r['source_row_number'] for r in rows)==[*range(2,11),*range(13,18),*range(20,28)]
fields={m['source_cell']:m for r in rows for m in r['measurement_list']}
report={key:{k:fields[key][k] for k in ('numeric_value','raw_token','value_status','detection_limit')} for key in ('D2','E2','F2')}
print(report)
assert fields['D2']['numeric_value']==0 and fields['D2']['value_status']=='numeric'
assert fields['E2']['numeric_value'] is None and fields['E2']['value_status']=='missing'
assert fields['F2']['numeric_value'] is None and fields['F2']['value_status']=='below_detection_limit' and fields['F2']['detection_limit']==0.01
(folder/'proof.json').write_text(json.dumps(dict(cells=report,source=original,ids={r['source_row_number']:r['analysis_id'] for r in rows}),indent=2))
