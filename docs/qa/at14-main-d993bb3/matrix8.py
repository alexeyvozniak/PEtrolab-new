from pathlib import Path
from openpyxl import Workbook
import hashlib,sys,subprocess,json,uuid,sqlite3,tempfile
root=Path(sys.argv[1]).resolve()
cmd=[str(root/'image/PFiles/PetroLab/binaries/petrolab-service.exe')]
assert hashlib.sha256(Path(cmd[0]).read_bytes()).hexdigest()==json.loads((root/'native-results.json').read_text('utf8'))['service']
def exchange(*commands):
 payload=''.join(json.dumps(dict(protocol_version="1.0",request_id=str(uuid.uuid4()),command=k,payload=dict(project_database_path=str(db),**v)))+'\n' for k,v in commands)
 res=subprocess.run(cmd,input=payload.encode(),capture_output=True,check=True,timeout=180)
 responses=[json.loads(line) for line in res.stdout.splitlines()]
 assert len(responses)==len(commands),res.stderr[-250:]
 for x in responses:assert not x.get("error"),str(x)[:450]
 return [x["result"] for x in responses]
from openpyxl import load_workbook
import sqlite3
def verify(d,name):
 source=d/(name+'.xlsx')
 sheet=load_workbook(source).active
 wide=name=='wide'
 rows=([*range(2,122),*range(124,244)] if wide else list(range(2,3002)))
 cells={}
 metadata={}
 for r in rows:
  for i in ([3,4,5,6] if wide else [1,2,3]):
   cell=sheet.cell(r,i)
   unit=(['wt.%','wt.%','ppm','ppm'][i-3] if wide else ['ratio','epsilon','epsilon'][i-1])
   cells[cell.coordinate]=(r,unit,cell.value)
  if wide:
   for i in [7,*range(9,110)]:
    cell=sheet.cell(r,i)
    metadata[cell.coordinate]=(r,sheet.cell(1,i).value,cell.value)
 c=sqlite3.connect((d/'project.sqlite').as_uri()+'?mode=ro',uri=True)
 assert c.execute('select source_row_number from analysis order by 1').fetchall()==[(r,) for r in rows]
 n=len(cells)
 m=len(metadata)
 for addr,r,u,raw,status,dl,field in c.execute('select m.source_cell,a.source_row_number,m.unit,m.raw_token,m.value_status,m.detection_limit,m.canonical_field from measurement m join analysis a using(analysis_id)'):
  rr,unit,v=cells.pop(addr)
  assert (r,u)==(rr,unit)
  if addr.startswith('F'):assert field==('Ce' if r<122 else 'Y')
  if v=='<0.05':assert (raw,status,float(dl))==(v,'below_detection_limit',.05)
  else:assert abs(float(raw)-v)<1e-12 and status=='numeric'
 for addr,r,key,raw in c.execute('select m.source_cell,a.source_row_number,m.canonical_field,m.raw_token from analysis_source_metadata m join analysis a using(analysis_id)'):
  assert metadata.pop(addr)==(r,key,raw),(addr,r,key,raw)
 assert not cells and not metadata
 c.close()
 return dict(rows=len(rows),columns=sheet.max_column,measurements=n,metadata=m,source_sha256=hashlib.sha256(source.read_bytes()).hexdigest())
report={"service_sha256":hashlib.sha256(Path(cmd[0]).read_bytes()).hexdigest()}
for name in ['isotopes','wide']:
 d=Path(tempfile.mkdtemp(prefix=name+'-',dir=root))
 db=d/'project.sqlite'
 source=d/(name+'.xlsx')
 print(d,flush=True)
 book=Workbook()
 sh=book.active
 if name=='isotopes':
  sh.append(['(87Sr/86Sr)0','eSr(T)','eNd(T)'])
  for n in range(3000): sh.append([round(.7+n/1000000,6),n-1400,3-n])
 else:
  for block in range(2):
   sh.append(['Sample','Analysis','SiO2 (wt.%)','MgO (wt.%)','La (ppm)','Ce (ppm)' if not block else 'Y (ppm)','Class','Index','Error']+[f'Note {i}' for i in range(100)])
   for n in range(block*120,block*120+120):
    r=sh.max_row+1
    sh.append([f'S{n}',f'A{n}',42,0,'<0.05' if n%10==0 else n,n+1,'Group A',f'=C{r}+D{r}','#N/A']+[f'text-{i}' for i in range(100)])
   sh.append([])
 book.save(source)
 before=hashlib.sha256(source.read_bytes()).hexdigest()
 prep,=exchange(('import.workspace.create',dict(sources=[dict(staged_path=str(source))])))
 s=prep['session']
 initial=s['readiness']['blocking_issue_count']
 if name=='wide':
  assert s['readiness']['blocking_reason_codes']==['UNMAPPED_FIELD_REQUIRES_REVIEW']
  decisions=[dict(block_id=b["block_id"],source_axis="column",source_index=i,canonical_field=sh.cell(1,i+1).value,target="Metadata" if i!=7 else "Ignore") for b in prep['active']['recipe']['sections'] for i in range(6,109)]
  _,changed=exchange(('import.workspace.restore',{}),('import.workspace.apply_decision',dict(workspace_id=s['workspace_id'],expected_revision=s['draft_revision'],source_id=s['active_source_id'],decision=dict(kind='mappings',decisions=decisions))))
  s=changed['session']
 assert s['readiness']['ready_to_commit'],s['readiness']
 _,saved=exchange(('import.workspace.restore',{}),('import.workspace.commit',dict(workspace_id=s['workspace_id'],expected_revision=s['draft_revision'])))
 print(saved['analysis_count'],saved['measurement_count'],flush=True)
 data,=exchange(('project.analyses.list',dict(limit=1)))
 assert data['analyses'][0]['measurement_list'][0]['source_cell']==('C2' if name=='wide' else 'A2')
 assert before==hashlib.sha256(source.read_bytes()).hexdigest()
 report[name]=dict(**verify(d,name),initial_blocking_issues=initial,source_unchanged=True)
print(json.dumps(report,indent=2))
(root/'matrix8.json').write_text(json.dumps(report,indent=2)+'\n','utf8')
