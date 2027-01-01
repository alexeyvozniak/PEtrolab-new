"""Actual published library, exact pinned v9 -> v10 upgrade, service and saved pin QA.
Usage: python scripts/qa_public_reference_v10_upgrade.py V9_ZIP V10_ZIP OUT_JSON
Writes only temporary validation indexes, a synthetic project and summary JSON.
"""
from pathlib import Path
from collections import Counter
import hashlib,io,json,os,sys,tempfile,zipfile
from unittest.mock import patch
from uuid import uuid4
from petrolab.ndjson_service import serve
from petrolab.reference_library import ReferenceLibrary

ROOT=Path(__file__).resolve().parents[1]
OLD,NEW,OUT=(Path(arg).resolve() for arg in sys.argv[1:4])
assert not OUT.exists(), 'Choose a new report path.'
def sha(b):return hashlib.sha256(b).hexdigest()
assert sha(OLD.read_bytes())=='9ece037a1cda56f19f754b73615030c9472218dfd2172a189be381569f5262a0'
assert sha(NEW.read_bytes())=='af2cd3a41c623be32a09cfea821663d4300cb2a8b1768b183164b57893607726'
def manifests(path):
 with zipfile.ZipFile(path) as z:
  assert z.testzip() is None
  sums=dict(line.split('  ',1)[::-1] for line in z.read('CHECKSUMS.sha256').decode().splitlines())
  assert set(sums)==set(z.namelist())-{'CHECKSUMS.sha256'}
  for f,h in sums.items():assert sha(z.read(f))==h,(f,h)
  return [json.loads(z.read(n)) for n in z.namelist() if n.endswith('/manifest.json')]
oldman=manifests(OLD);newman=manifests(NEW)
oldsel={m['dataset_id']:{'dataset_id':m['dataset_id'],'version':m['version']} for m in oldman}
newsel={m['dataset_id']:{'dataset_id':m['dataset_id'],'version':m['version']} for m in newman}
revised=['pangaea-920972-vienna-epma','castillejo-roda-2026-empa','mallnock-altenberger-2024-epma']
added='andean-3691-san-jose-guaviare-minerals'
def call(command,**payload):
 req={'protocol_version':'1.0','request_id':str(uuid4()),'command':command,'payload':payload}
 out=io.StringIO();serve(io.StringIO(json.dumps(req)+'\n'),out);return json.loads(out.getvalue())
def ok(command,**payload):
 r=call(command,**payload);assert 'result' in r,r;return r['result']
def install(path,new,already,records):
 p=ok('reference.install_bundle',path=str(path))
 assert (p['new_count'],p['already_installed_count'],p['conflict_count'],p['analysis_count'])==(new,already,0,records),[p.get(k) for k in ('new_count','already_installed_count','conflict_count','analysis_count')]
 d=ok('reference.install_bundle',path=str(path),preview_sha256=p['preview_sha256'])
 assert d['installed_count']==new,d
 print('install',path.parent.name,new,already,records,flush=True)
 return dict(new=new,already=already,records=records,installed=d['installed_count'])
def q(sel,*fields,phase=None,kind='measured',unit='wt.%'):
 filters={'observation_kind':kind}
 if phase:filters['phase']=phase
 return ok('reference.query',datasets=[sel],filters=filters,axes=[{'field':f,'unit':unit} for f in fields],limit=3)
def verify_selected():
 cov=ok('reference.coverage',datasets=list(newsel.values()))['totals']
 assert cov['records']==13211,cov
 assert cov['observation_kind_counts']=={'measured':12334,'unknown':663,'aggregate':197,'source_derived':17},cov
 results={}
 for slug,fields,eligible in [(revised[0],['CoO'],2250),(revised[0],['CoO','FeOt'],2248),
    (revised[1],['Rb2O'],386),(revised[1],['Cs2O'],304),(revised[1],['WO3'],18),
    (revised[2],['WO3'],298),(revised[2],['MoO3'],108),(revised[2],['WO3','MoO3'],108)]:
  r=q(newsel[slug],*fields);assert r['plottable_total']==eligible,(slug,fields,r['plottable_total'],eligible);results[slug+':'+','.join(fields)]=eligible
 for phase,fields,kind,unit,total,plottable in [
   ('sodalite',['SiO2'],'unknown','wt.%',3,0),('cancrinite',['SiO2'],'unknown','wt.%',1,0),
   ('rhodochrosite',['MnO','SrO'],'measured','wt.%',1,1),('strontianite',['CaO','SrO'],'measured','wt.%',1,1),
   ('ancylite-(ce)',['La','Ce'],'measured','wt.%',2,2),('ancylite-(ce)',['La','Ce'],'measured','ppm',2,0),
   ('euxenite',['Nb2O5','UO2'],'measured','wt.%',3,2),('wöhlerite',['Nb2O5','ZrO2'],'measured','wt.%',1,1)]:
  r=q(newsel[added],*fields,phase=phase,kind=kind,unit=unit);assert (r['total'],r['plottable_total'])==(total,plottable),(phase,r['total'],r['plottable_total'])
  results[phase+':'+','.join(fields)+':'+unit]=[total,plottable]
 return cov,results

with tempfile.TemporaryDirectory() as t:
 base=Path(t)
 with patch.dict(os.environ,{'PETROLAB_REFERENCE_LIBRARY_DIR':str(base/'fresh')}):
  report={'fresh':[install(NEW,51,0,13211),install(NEW,0,51,13211)]}
  fresh,report['axes']=verify_selected()
  assert len(ok('reference.list')['datasets'])==51
 with patch.dict(os.environ,{'PETROLAB_REFERENCE_LIBRARY_DIR':str(base/'upgrade')}):
  report['upgrade']=[install(OLD,50,0,13191)]
  lib=ReferenceLibrary();pinned={k:lib._filename(v) for k,v in oldsel.items()}
  oldhash={k:sha(p.read_bytes()) for k,p in pinned.items()}
  oldqueries={k:q(oldsel[k],*f) for k,f in zip(revised,[['Cr2O3','Al2O3'],['SiO2','Al2O3'],['CaO','MnO']])}
  for k,f in zip(revised,['CoO','Rb2O','WO3']):assert q(oldsel[k],f)['plottable_total']==0
  # Exact old source v2 Calera plotted against a tiny synthetic test project.
  src=base/'test-only-synthetic-project.csv'
  src.write_text('Analysis,Method,Al2O3 [wt.%],MgO [wt.%]\nA,EPMA,10,5\nB,EPMA,20,10\n')
  db=base/'test-project.sqlite';recipe=ok('import.recipe.suggest',source_path=str(src))['recipe']
  ok('import.plan.apply',source_path=str(src),recipe=recipe,project_database_path=str(db))
  catalog=ok('plot_data.catalog',project_database_path=str(db))['axes']
  keys=[next(a for a in catalog if a['field']==f and a['method']=='EPMA') for f in ('Al2O3','MgO')]
  query={'kind':'binary','axes':keys,'project_database_path':str(db)}
  project=ok('plot_data.query',**query)
  refargs=dict(datasets=[oldsel[revised[0]]],filters={'domain':'mineral','phase':'cr-spinel','sample':'19.20-21.79 m'},
               axes=[{'field':f,'unit':'wt.%'} for f in ('Al2O3','MgO')],project_query=query,project_projection=project)
  projection=ok('reference.project',**refargs)
  layer={k:projection[k] for k in ('datasets','filters','reference_projection_sha256','project_projection_sha256')}
  saved=ok('plot_spec.save',project_database_path=str(db),name='Calera immutable v2',
           analysis_ids=project['input_analysis_ids'],panels=[{'id':str(uuid4()),'kind':'binary','axes':keys,'reference_layer':layer}],colors={})
  report['upgrade'] += [install(NEW,4,47,13211),install(NEW,0,51,13211)]
  upgraded,axes=verify_selected();assert fresh==upgraded and axes==report['axes']
  assert len(ok('reference.list')['datasets'])==54
  assert {k:sha(p.read_bytes()) for k,p in pinned.items()}==oldhash
  assert {k:q(oldsel[k],*f) for k,f in zip(revised,[['Cr2O3','Al2O3'],['SiO2','Al2O3'],['CaO','MnO']])}==oldqueries
  for k in revised:
   r=call('reference.query',datasets=[oldsel[k],newsel[k]],axes=[{'field':'Al2O3','unit':'wt.%'}]);assert 'error' in r
  assert ok('reference.coverage')['totals'] is None
  assert ok('plot_spec.open',project_database_path=str(db),id=saved['id'])==saved
  assert ok('reference.project',**refargs)==projection
  report.update(old_versions_exact_hashes_preserved=len(oldhash),old_queries_preserved=3,old_saved_plot_reopen=True,
                both_version_query_rejected=True,installed_physical_versions=54,active_versions=51,
                fresh_upgrade_coverage_equal=True,active_records=13211)
 report.update(old_sha=sha(OLD.read_bytes()),candidate_sha=sha(NEW.read_bytes()),status='PASS')
 OUT.write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n')
 print(json.dumps(report,ensure_ascii=False,indent=2),flush=True)
