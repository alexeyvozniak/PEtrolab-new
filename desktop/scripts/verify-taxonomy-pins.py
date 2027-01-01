"""Old PR155 and candidate real NDJSON subprocesses: exact pin preservation, explicit group-vocabulary review and v14 discovery.
Usage: python verify-taxonomy-pins.py OLD_PYTHON_SRC PUBLIC_V13 PUBLIC_V14 RESULT_JSON
"""
import contextlib,hashlib,io,json,os,sqlite3,subprocess,sys,tempfile,zipfile
from pathlib import Path
from uuid import uuid4
ROOT=Path(__file__).resolve().parents[2];newsrc=ROOT/'src'
sha=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()
@contextlib.contextmanager
def process(src,lib):
 with subprocess.Popen([sys.executable,'-m','petrolab.ndjson_service'],stdin=subprocess.PIPE,stdout=subprocess.PIPE,text=True,env={**os.environ,'PYTHONPATH':str(src),'PETROLAB_REFERENCE_LIBRARY_DIR':str(lib)},bufsize=1) as proc:
  def rpc(cmd,**payload):
   proc.stdin.write(json.dumps({'protocol_version':'1.0','request_id':uuid4().hex,'command':cmd,'payload':payload})+'\n');proc.stdin.flush()
   return json.loads(proc.stdout.readline())
  try:yield rpc
  finally:proc.stdin.close()
def ok(rpc,cmd,**kwargs):
 res=rpc(cmd,**kwargs);assert 'result' in res,(cmd,res);return res['result']
def install(rpc,p,expected):
 a=ok(rpc,'reference.install_bundle',path=str(p));assert [a[k] for k in ('new_count','already_installed_count','conflict_count','analysis_count')]==expected,a
 b=ok(rpc,'reference.install_bundle',path=str(p),preview_sha256=a['preview_sha256']);assert b['installed_count']==expected[0]
 return expected
def run(oldsrc,v13,v14,out):
 assert sha(v13)=='2cf8ad52c8ec139c5718ec6cf4f63a5a32b0622017d229774ca39a5f9e4aae6e'
 assert sha(v14)=='972dcf7169308cbbbe62c26a3ce98fe5362d75d5f43880714963944903dd07bd'
 with tempfile.TemporaryDirectory() as td,zipfile.ZipFile(v14) as z:
  t=Path(td);lib=t/'reference';src=t/'synthetic.csv';db=t/'project.sqlite'
  manifest={m['dataset_id']:m for p in z.namelist() if p.endswith('/manifest.json') for m in [json.loads(z.read(p))]}
  C=lambda k:{q:manifest[k][q] for q in ['dataset_id','version']}
  cal=C('pangaea-920972-vienna-epma');src.write_text('Analysis,Method,Al2O3 [wt.%],MgO [wt.%]\nA,EPMA,10,5\nB,EPMA,20,10\n')
  with process(oldsrc,lib) as rpc:
   install(rpc,v13,[59,0,0,13496]);kwargs=dict(source_path=str(src),project_database_path=str(db))
   recipe=ok(rpc,'import.recipe.suggest',source_path=str(src))['recipe'];ok(rpc,'import.plan.apply',**kwargs,recipe=recipe)
   axes=ok(rpc,'plot_data.catalog',project_database_path=str(db))['axes'];keys=[next(v for v in axes if v['field']==f and v['method']=='EPMA') for f in ('Al2O3','MgO')]
   q=dict(kind='binary',axes=keys,project_database_path=str(db));pr=ok(rpc,'plot_data.query',**q)
   args=dict(datasets=[cal],axes=[{'field':f,'unit':'wt.%'} for f in ('Al2O3','MgO')],project_query=q,project_projection=pr)
   exactfilters={'domain':'mineral','phase':'cr-spinel','sample':'19.20-21.79 m'}
   groupedfilters={**exactfilters,'canonical_group':'spinel-group'}
   saved={};projections={}
   for label,flt in [('exact',exactfilters),('grouped',groupedfilters)]:
    ref=ok(rpc,'reference.project',**args,filters=flt);assert ref['plottable_total']>0;projections[label]=ref
    layer={k:ref[k] for k in ('datasets','filters','reference_projection_sha256','project_projection_sha256')}
    saved[label]=ok(rpc,'plot_spec.save',project_database_path=str(db),name='Historic '+label,analysis_ids=pr['input_analysis_ids'],panels=[{'id':str(uuid4()),'kind':'binary','axes':keys,'reference_layer':layer}],colors={})
    assert saved[label]==ok(rpc,'plot_spec.open',project_database_path=str(db),id=saved[label]['id'])
  hashes={str(p.relative_to(lib)):sha(p) for p in lib.rglob('*.sqlite')};assert len(hashes)==59,hashes
  before=sha(db)
  with process(newsrc,lib) as rpc:
   install(rpc,v14,[3,59,0,13565]);install(rpc,v14,[0,62,0,13565])
   assert exactfilters=={k:projections['exact']['filters'][k] for k in exactfilters}
   assert ok(rpc,'reference.project',**args,filters=exactfilters)==projections['exact']
   assert ok(rpc,'plot_spec.open',project_database_path=str(db),id=saved['exact']['id'])==saved['exact']
   err=rpc('plot_spec.open',project_database_path=str(db),id=saved['grouped']['id']);assert err.get('error',{}).get('code')=='REFERENCE_PROJECTION_INVALID',err
   review=ok(rpc,'plot_spec.review_reference',project_database_path=str(db),id=saved['grouped']['id']);assert not review['persisted'] and review['original']['panels'][0]['reference_layer']==saved['grouped']['panels'][0]['reference_layer'] and review['proposal'],{k:review.get(k) for k in ('persisted','review_error','panels')}
   group=ok(rpc,'reference.project',**args,filters=groupedfilters)
   assert group['rows']==projections['grouped']['rows'] and group['discovery_vocabulary_version']!=projections['grouped']['discovery_vocabulary_version']
   from collections import Counter
   expected=Counter()
   for k,m in manifest.items():
    for r in map(json.loads,z.read('datasets/'+k+'/analyses.ndjson').splitlines()):
     if r.get('domain','mineral')=='mineral':expected[r['phase']]+=1
   assert len(expected)==110
   from petrolab.reference_discovery_groups import discovery_classification
   assert all(discovery_classification(k)['mineral_class']!='unclassified' for k in expected)
   total=ok(rpc,'reference.coverage',datasets=list(map(C,manifest)))['totals'];assert total['records']==13565
   for k,m in manifest.items():
    if 'tolbachik' in k:
     result=ok(rpc,'reference.query',datasets=[C(k)],filters={'canonical_group':'spinel-group'},limit=1);assert result['total']==31
   sr=ok(rpc,'reference.query',datasets=[C('nanping-rao-2020-sr-isotopes')],filters={'mineral_class':'phosphate'},axes=[{'field':f,'unit':'ratio'} for f in ['87Rb/86Sr','87Sr/86Sr']],limit=1);assert sr['plottable_total']==28
  assert sha(db)==before and all(sha(lib/name)==h for name,h in hashes.items())
  report={'status':'pass','old_v13_packages_same_bytes':59,'v14_records':13565,'old_exact_pin_and_projection_identical':True,'old_group_pin_refused_before_explicit_review':True,'review_not_persisted':True,'group_rows_identical':True,'old_vocab':projections['grouped']['discovery_vocabulary_version'],'new_vocab':group['discovery_vocabulary_version'],'all_110_mineral_labels_mapped':True,'new_sr_points_grouped':28,'new_oxide_spinel_points_grouped':31,'project_db_unchanged':True}
  out.write_text(json.dumps(report,indent=2));print(json.dumps(report,indent=2))
if __name__=='__main__':run(*[Path(s).resolve() for s in sys.argv[1:]])
