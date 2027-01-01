"""Actual public v6→v7 Maronia revision: immutable releases, pinned raw plots and exact version selection.
Usage: python desktop/scripts/verify-reference-maronia-versions.py OUT V6_ZIP V7_ZIP
Disposable synthetic project; actual NDJSON service, no UI/native boundary or external network.
"""
from pathlib import Path
from uuid import uuid4
import hashlib,json,os,sqlite3,sys,zipfile
ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT/'src'))
from petrolab.ndjson_service import handle_request


def run(out,old_zip,new_zip):
 out.mkdir(parents=True,exist_ok=False)
 library=out/'library';os.environ['PETROLAB_REFERENCE_LIBRARY_DIR']=str(library)
 def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()
 def call(command,**params):return handle_request({'protocol_version':'1.0','request_id':str(uuid4()),'command':command,'payload':params})
 def ok(command,**params):
  result=call(command,**params);assert 'result' in result,result;return result['result']
 def selectors(archive):
  with zipfile.ZipFile(archive) as z:
   manifests=[json.loads(z.read(n)) for n in z.namelist() if n.endswith('/manifest.json')]
   return [{k:m[k] for k in ('dataset_id','version')} for m in manifests]
 old_selectors=selectors(old_zip);new_selectors=selectors(new_zip)
 old=next(x for x in old_selectors if x['dataset_id']=='pangaea-922960');new=next(x for x in new_selectors if x['dataset_id']=='pangaea-922960');assert old!=new
 archives=(sha(old_zip),sha(new_zip)); old_rows=[];new_rows=[]
 for archive,rows in ((old_zip,old_rows),(new_zip,new_rows)):
  with zipfile.ZipFile(archive) as z:rows.extend(json.loads(line) for line in z.read('datasets/pangaea-922960/analyses.ndjson').splitlines())
 raw=lambda rows:{r['source_record_id']:{(m.get('source_cell'),m.get('source_header')):(m['raw_token'],m.get('qualifier'),m.get('value'),m['unit']) for m in r['measurements']} for r in rows}
 assert len(old_rows)==len(new_rows)==123 and raw(old_rows)==raw(new_rows),'Raw source values or source locations changed across canonical Fe revision'
 def install(archive,new_count):
  preview=ok('reference.install_bundle',path=str(archive));assert preview['can_install'] and preview['new_count']==new_count,preview
  done=ok('reference.install_bundle',path=str(archive),preview_sha256=preview['preview_sha256']);assert done['installed_count']==new_count,done
  return preview
 install(old_zip,44)
 source=out/'synthetic.csv';source.write_text('Analysis,Method,TiO2 (wt.%),MnO (wt.%)\nQ1,EPMA,3.0,0.5\nQ2,EPMA,10.0,1.0\n');db=out/'project.sqlite'
 recipe=ok('import.recipe.suggest',source_path=str(source))['recipe'];ok('import.plan.apply',project_database_path=str(db),source_path=str(source),recipe=recipe)
 axes=ok('plot_data.catalog',project_database_path=str(db))['axes'];keys=[next(a for a in axes if a['field']==field and a['unit']=='wt.%') for field in ('TiO2','MnO')]
 query={'kind':'binary','project_database_path':str(db),'axes':keys};project=ok('plot_data.query',**query)
 projection_args={'datasets':[old],'filters':{'domain':'mineral','observation_kind':'measured'},'axes':[{k:a[k] for k in ('field','unit')} for a in keys],'project_query':query,'project_projection':project}
 old_projection=ok('reference.project',**projection_args);assert (old_projection['total'],old_projection['plottable_total'])==(123,123)
 panel={'id':str(uuid4()),'kind':'binary','axes':keys,'reference_layer':{k:old_projection[k] for k in ('datasets','filters','reference_projection_sha256','project_projection_sha256')}}
 saved=ok('plot_spec.save',project_database_path=str(db),name='Pinned Maronia v1, TiO2–MnO',analysis_ids=project['input_analysis_ids'],panels=[panel],colors={})
 hist=ok('plot_spec.open',project_database_path=str(db),id=saved['id']);assert hist==saved
 before=(sha(source),sha(db));old_library_files={str(f.relative_to(library)):sha(f) for f in library.rglob('*.sqlite')};assert old_library_files
 new_preview=install(new_zip,3);assert new_preview['already_installed_count']==43
 all_coverage=ok('reference.coverage');assert len(all_coverage['datasets'])==47;assert all_coverage['totals'] is None and all_coverage['ambiguous_dataset_ids']==[{'dataset_id':old['dataset_id'],'versions':sorted((old['version'],new['version']))}],all_coverage.get('ambiguous_dataset_ids')
 explicit_old=ok('reference.coverage',datasets=old_selectors);explicit_new=ok('reference.coverage',datasets=new_selectors)
 assert explicit_old['totals']['records']==5966 and explicit_new['totals']['records']==8285
 both=ok('reference.coverage',datasets=[old,new]);assert both['totals'] is None
 rejected=call('reference.query',datasets=[old,new]);assert 'error' in rejected
 refs=ok('reference.facets',filters={'domain':'mineral','observation_kind':'measured','phase':'magnetite'},axes=[{'field':'TiO2','unit':'wt.%'},{'field':'MnO','unit':'wt.%'}]);assert old['dataset_id'] in refs['ambiguous_dataset_ids'] and not any(s['dataset_id']==old['dataset_id'] for s in refs['compatible_datasets'])
 counts={}
 for sel in (old,new):
  counts[sel['version']]={}
  for field in ('FeO','FeOt'):
   response=ok('reference.query',datasets=[sel],filters={'domain':'mineral','observation_kind':'measured'},axes=[{'field':field,'unit':'wt.%'}],limit=200)
   counts[sel['version']][field]=response['plottable_total'];assert response['total']==123
 assert counts[old['version']]=={'FeO':0,'FeOt':0} and counts[new['version']]=={'FeO':0,'FeOt':123},counts # v1 legacy iron is scientifically unverified, never a ferrous substitute
 assert ok('plot_spec.open',project_database_path=str(db),id=saved['id'])==hist
 assert ok('reference.project',**projection_args)==old_projection
 new_projection=ok('reference.project',**{**projection_args,'datasets':[new]});assert new_projection['reference_projection_sha256']!=old_projection['reference_projection_sha256'] and new_projection['plottable_total']==123
 assert sorted((r['source_record_id'],r['values']) for r in old_projection['rows'])==sorted((r['source_record_id'],r['values']) for r in new_projection['rows'])
 assert ok('reference.install_bundle',path=str(new_zip))['new_count']==0
 assert before==(sha(source),sha(db));assert archives==(sha(old_zip),sha(new_zip))
 assert all(sha(library/f)==value for f,value in old_library_files.items()),'Old installed release file modified'
 summary={'actual_v6_sha256':archives[0],'actual_v7_sha256':archives[1],'installed_releases':47,'explicit_v6_records':5966,'explicit_v7_records':8285,'global_totals_ambiguous':True,'duplicate_version_query_rejected':rejected['error']['code'],'compatible_auto_excludes_ambiguous_release':True,'maronia_exact_raw_cells_preserved':True,'maronia_revision_counts':counts,'old_pinned_layout_hash_unchanged':True,'different_v2_hash_preserves_non_fe_axes':True,'old_installed_library_files_unchanged':True,'source_archives_and_project_unchanged':True,'idempotent_install':True}
 (out/'acceptance.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2));print('PASS',summary)
if __name__=='__main__':run(*(Path(s).resolve() for s in sys.argv[1:4]))
