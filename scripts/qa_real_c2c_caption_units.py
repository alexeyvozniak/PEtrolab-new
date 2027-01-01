import openpyxl,tempfile,hashlib,collections,json,subprocess,sys,uuid,os
from pathlib import Path
repo, bulk_source, epma_source = map(lambda x: Path(x).resolve(), sys.argv[1:4])
env=os.environ.copy();env['PYTHONPATH']=str(repo/'src')+os.pathsep+env.get('PYTHONPATH','')
cases=[('whole-rock',bulk_source,'Supplementary Table 18','4eaa57c834603a900073716d61cc7fc24c118abb0c0ecb87fcb561947e10ce15',20,1160),
       ('mineral',epma_source,'Supl. Table 6 tourm','c26a784a22c0eee13b913ab5466434543e74380c6f6a547ba7952362f68cc828',22,220)]
results=[]
for domain,source,focus,expected_sha,expected_rows,expected_cells in cases:
 p=Path(source).resolve();sha=hashlib.sha256(p.read_bytes()).hexdigest();assert sha==expected_sha;sheet=openpyxl.load_workbook(p,data_only=True)[focus]

 with tempfile.TemporaryDirectory() as temp:
  db=Path(temp)/'project.sqlite'
  def start():return subprocess.Popen([sys.executable,str(repo/'scripts/petrolab_service.py')],cwd=repo,env=env,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,encoding='utf-8')
  proc=start()
  def close():proc.stdin.close();proc.wait(timeout=10);proc.stdout.close();proc.stderr.close()
  def call(op,**payload):
   proc.stdin.write(json.dumps({'protocol_version':'1.0','request_id':str(uuid.uuid4()),'command':op,'payload':{'project_database_path':str(db),**payload}})+'\n');proc.stdin.flush()
   r=json.loads(proc.stdout.readline());assert 'result' in r,r;return r['result']
  try:
   cur=call('import.workspace.create',sources=[{'staged_path':str(p)}]);r=cur['active']['recipe']
   section=next(s for s in r['sections'] if s['sheet_name']==focus and s['orientation']=='columns_are_analyses')
   mapped=[m for m in section['mappings'] if m['target_role']=='measurement']
   assert all(m['recognition']['unit_evidence']['source_cell']=='A1' for m in mapped)
   assert all('*' not in (m.get('source_header') or '') for m in mapped)
   location=next(m for m in section['mappings'] if m.get('source_header')=='Sample location')
   assert location['target_role']=='metadata' and location['canonical_field']=='Position'

   def decide(**decision):
    global cur
    s=cur['session'];cur=call('import.workspace.apply_decision',workspace_id=s['workspace_id'],source_id=s['active_source_id'],expected_revision=s['draft_revision'],decision=decision)
   decide(kind='sections',decisions=[{'block_id':s['block_id'],'enabled':False} for s in r['sections'] if s['block_id']!=section['block_id']])
   ignores=[dict(block_id=section['block_id'],source_axis='row',source_index=m['source_row_index'],target='Ignore') for m in section['mappings'] if m['target_role']=='ignore']
   decide(kind='mappings',decisions=ignores)
   plan=cur['active']['plan'];block=next(s for s in plan['block_summaries'] if s['block_id']==section['block_id'])
   decide(kind='analysis_domain',block_id=section['block_id'],scope_fingerprint=block['domain_scope_fingerprint'],
          preview_ids=[r['preview_id'] for r in plan['planned_records']],domain=domain,author='QA',basis='explicit publication title')
   plan=cur['active']['plan']
   if plan['summary']['duplicate_candidate_groups']:decide(kind='duplicates')
   assert cur['session']['readiness']['ready_to_commit'],cur['session']['readiness']
   s=cur['session'];commit=call('import.workspace.commit',workspace_id=s['workspace_id'],expected_revision=s['draft_revision'])
   rows=call('project.analyses.list')['analyses'];assert len(rows)==commit['analysis_count']==expected_rows
   count=0;qualifiers=collections.Counter();fields={m['canonical_field']: (m['source_row_index']+1,m['unit']) for m in mapped}
   for rr in rows:
    c=rr['source_column_number']
    assert rr['identity']['Analysis']==str(sheet.cell(section['header_row'],c).value),(rr['identity'],sheet.cell(section['header_row'],c).value,c)
    assert rr['sample_association']['sample_id'] is None,rr['sample_association']
    assert 'Sample' not in rr['identity']
    position=next(m for m in rr['source_metadata_list'] if m['field']=='Position')
    raw_position=sheet.cell(location['source_row_index']+1,c)
    assert position['source_cell']==raw_position.coordinate
    if isinstance(raw_position.value,(int,float)):assert float(position['raw_token'])==raw_position.value
    elif raw_position.value is None:assert position['raw_token'] is None
    else:assert position['raw_token']==raw_position.value
    for f,(physical,unit) in fields.items():
     source_cell=sheet.cell(physical,c);actual=source_cell.value;m=rr['measurements'][f]
     assert m['source_cell']==source_cell.coordinate and m['unit']==unit,(m,source_cell.coordinate,unit)
     if isinstance(actual,(int,float)):assert float(m['raw_token'])==actual,(m,actual)
     elif actual is None:assert m['raw_token'] is None,(m,actual)
     else:
      assert m['raw_token']==actual,(m,actual)
      try:n=float(str(actual).strip().replace(',','.'))
      except ValueError:assert m['numeric_value'] is None,(m,actual)
      else:assert m['numeric_value']==n,(m,actual)
     qualifiers[m['value_status']]+=1;count+=1
   close();proc=start();assert call('project.analyses.list')['analyses']==rows
   assert sha==hashlib.sha256(p.read_bytes()).hexdigest()
   assert count==expected_cells
   results.append(dict(source_sha256=sha, sheet=focus, explicit_domain=domain,
       caption_typed_fields=dict(collections.Counter(m['unit'] for m in mapped)),
       analyses=len(rows), exact_measurement_cells=count, exact_position_metadata=len(rows),
       qualifiers=dict(qualifiers), sample_links=0, source_unchanged=True, restart_identical=True,
       windows_native_tested=False))
  finally:
   if proc.poll() is None:close()

print(json.dumps(results,indent=2))
