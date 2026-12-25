from pathlib import Path
from openpyxl import load_workbook
import json,csv,hashlib,sqlite3
d=Path('build/main-a3982cb/formula')
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
original=sha(next(d.glob("published*.bak")))
changed=sha(d/"published.xlsx")
assert original!=changed
with next(d.glob('published*.bak')).open('rb') as stream:
 assert load_workbook(stream,data_only=True).active['H2'].value==47.971
assert load_workbook(d/'published.xlsx',data_only=True).active['H2'].value==46.5
f=max(d.glob('corrected-*.xlsx'),key=lambda p:p.stat().st_mtime)
book=load_workbook(f,read_only=True)
def rows(name):
 stream=iter(book[name].values);header=next(stream);return [dict(zip(header,r)) for r in stream]
a,=rows('Analyses')
assert a['source_sha256']==original
x=rows('Measurements')
book.close()
with f.with_suffix('.csv').open(encoding='utf-8-sig',newline='') as stream:c=list(csv.DictReader(stream))
assert len(c)==len(x)==10
db=sqlite3.connect((d/'project.sqlite').resolve().as_uri()+'?mode=ro',uri=True)
operations=[json.loads(r[0]) for r in db.execute('select entry_json from operation_journal')]
op,=[r for r in operations if r['action']=='commit_edit_draft' and r['state']=='applied']
for row,b in zip(c,x):
 assert row['source_sha256']==original and row['analysis_id']==a['analysis_id']
 for k in ('analysis_id','measurement_id','raw_token','corrected_token','corrected_value_status','correction_operation_id','corrected_source_sha256','source_cell'):
  assert row[k]==(b[k] or ''),k
 if row['canonical_field']=='MgO':
  assert (row['source_cell'],row['raw_token'],row['corrected_token'],row['corrected_value_status'],row['corrected_source_sha256'])==('H2','47.971','46.5','numeric',changed)
  assert row['correction_operation_id']==op['id']
 else:assert not row['correction_operation_id']
assert sum(bool(r['correction_operation_id']) for r in c)==1
assert db.execute('pragma integrity_check').fetchone()==('ok',)
report=dict(source=original,corrected=changed,operation=op['id'],analysis=a['analysis_id'],measurementCount=len(c),originalMgO=47.971,correctedMgO=46.5,files={p.name:sha(p) for p in (f,f.with_suffix('.csv'))})
(d/'export-proof.json').write_text(json.dumps(report,indent=2))
print(report)

