"""Actual delivered v8 code tree + exact unchanged 48-package subset of v9 → new dictionary code + actual v9 bundle.
Old historical v8 ZIP was tested before cloud reset; reconstructed source subset is NOT the original archive.
Usage: python desktop/scripts/verify-reference-dictionary-upgrade.py OUT OLD_REPO SUBSET_ZIP V9_ZIP
"""
from pathlib import Path
from uuid import uuid4
import hashlib,json,os,subprocess,sys,time,zipfile
ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT/'src'))
from petrolab.ndjson_service import handle_request
from petrolab.analyte_dictionary import DICTIONARY_VERSION


def run(out,old_repo,subset_zip,new_zip):
 out.mkdir(parents=True,exist_ok=False);library=out/'library';os.environ['PETROLAB_REFERENCE_LIBRARY_DIR']=str(library)
 sha=lambda f:hashlib.sha256(f.read_bytes()).hexdigest()
 archive_hashes=(sha(subset_zip),sha(new_zip));assert archive_hashes[1]=='9ece037a1cda56f19f754b73615030c9472218dfd2172a189be381569f5262a0'
 assert subprocess.check_output(['git','-C',str(old_repo),'rev-parse','HEAD^{tree}'],text=True).strip()=='4edb9a1118eaebe845a5c3f43f73e66755f4be51'
 selectors=lambda archive:[{k:m[k] for k in ('dataset_id','version')} for m in _manifests(archive)]
 old_selectors=selectors(subset_zip);new_selectors=selectors(new_zip);assert len(old_selectors)==48 and len(new_selectors)==50
 with zipfile.ZipFile(subset_zip) as sm,zipfile.ZipFile(new_zip) as full:
  assert all(sm.read(n)==full.read(n) for n in sm.namelist() if n.startswith('datasets/'))
 old_proc=subprocess.Popen([sys.executable,str(old_repo/'scripts/petrolab_service.py')],cwd=old_repo,env={**os.environ,'PYTHONPATH':str(old_repo/'src')},stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,encoding='utf-8')
 def request(command,**params):return {'protocol_version':'1.0','request_id':str(uuid4()),'command':command,'payload':params}
 def old(command,**params):
  old_proc.stdin.write(json.dumps(request(command,**params))+'\n');old_proc.stdin.flush();resp=json.loads(old_proc.stdout.readline());assert 'result' in resp,resp;return resp['result']
 def new(command,**params):
  resp=handle_request(request(command,**params));assert 'result' in resp,resp;return resp['result']
 def install(call,path,count):
  started=time.monotonic();preview=call('reference.install_bundle',path=str(path));duration=time.monotonic()-started
  assert preview['can_install'] and preview['new_count']==count,(preview['new_count'],preview['conflict_count'],[(d['dataset_id'],d['reason']) for d in preview['datasets'] if d['status']=='conflict'])
  begin=time.monotonic();done=call('reference.install_bundle',path=str(path),preview_sha256=preview['preview_sha256']);elapsed=time.monotonic()-begin
  assert done['installed_count']==count,done
  return preview,duration,elapsed
 try:
  old_preview,old_preview_seconds,old_install_seconds=install(old,subset_zip,48)
  assert old_preview['analysis_count']==8861 and all(d['dictionary_version']=='2026.09.3' for d in old('reference.list')['datasets'])
  source=out/'synthetic.csv';source.write_text('Analysis,Method,SiO2 (wt.%),MgO (wt.%)\nQ1,EPMA,40,25\nQ2,EPMA,45,20\n');db=out/'project.sqlite'
  recipe=old('import.recipe.suggest',source_path=str(source))['recipe'];old('import.plan.apply',project_database_path=str(db),source_path=str(source),recipe=recipe)
  keys=[next(a for a in old('plot_data.catalog',project_database_path=str(db))['axes'] if a['field']==f and a['unit']=='wt.%') for f in ('SiO2','MgO')]
  query={'kind':'binary','project_database_path':str(db),'axes':keys};project=old('plot_data.query',**query);selector=next(s for s in old_selectors if s['dataset_id']=='pangaea-772275')
  payload={'datasets':[selector],'filters':{'domain':'mineral','observation_kind':'measured','phase':'phlogopite'},'axes':[{k:a[k] for k in ('field','unit')} for a in keys],'project_query':query,'project_projection':project}
  projection=old('reference.project',**payload);assert projection['plottable_total']==5
  panel={'id':str(uuid4()),'kind':'binary','axes':keys,'reference_layer':{k:projection[k] for k in ('datasets','filters','reference_projection_sha256','project_projection_sha256')}}
  saved=old('plot_spec.save',project_database_path=str(db),name='Pinned v8 source',analysis_ids=project['input_analysis_ids'],panels=[panel],colors={})
  assert old('plot_spec.open',project_database_path=str(db),id=saved['id'])==saved
 finally:
  old_proc.stdin.close();old_proc.wait(timeout=20);old_proc.stdout.close();old_proc.stderr.close();assert old_proc.returncode==0
 def stat_sha(f):
  stat=f.stat();return (sha(f),stat.st_size,stat.st_mtime_ns)
 old_files={str(f.relative_to(library)):stat_sha(f) for f in library.rglob('*.sqlite')};assert len(old_files)==48
 before=(stat_sha(source),stat_sha(db));before_infos={tuple(s[k] for k in ('dataset_id','version')):s for s in new('reference.list')['datasets']}
 preview,preview_seconds,install_seconds=install(new,new_zip,2);assert preview['already_installed_count']==48 and preview['analysis_count']==13191
 after_infos={tuple(s[k] for k in ('dataset_id','version')):s for s in new('reference.list')['datasets']};assert len(after_infos)==50 and all(after_infos[k]==s for k,s in before_infos.items());assert {after_infos[k]['dictionary_version'] for k in after_infos.keys()-before_infos.keys()}=={DICTIONARY_VERSION}
 assert new('reference.coverage')['totals']['records']==13191
 assert before==(stat_sha(source),stat_sha(db)) and all(stat_sha(library/f)==value for f,value in old_files.items())
 assert new('reference.project',**payload)==projection and new('plot_spec.open',project_database_path=str(db),id=saved['id'])==saved
 with zipfile.ZipFile(new_zip) as z:
  stage=out/'standalone';stage.mkdir();prefix='datasets/pangaea-772275/'
  for name in z.namelist():
   if name.startswith(prefix):
    p=Path(name.removeprefix(prefix));assert not p.is_absolute() and '..' not in p.parts;dest=stage/p;dest.parent.mkdir(parents=True,exist_ok=True);dest.write_bytes(z.read(name))
 single=new('reference.install',path=str(stage));assert single=={'dataset':before_infos[(selector['dataset_id'],selector['version'])],'installed':False}
 second,repeat_preview_seconds,repeat_install_seconds=install(new,new_zip,0);assert second['already_installed_count']==50
 assert before==(stat_sha(source),stat_sha(db)) and all(stat_sha(library/f)==value for f,value in old_files.items()) and archive_hashes==(sha(subset_zip),sha(new_zip))
 summary={'actual_old_v8_tree':'4edb9a1118eaebe845a5c3f43f73e66755f4be51','reconstructed_subset_not_original_v8':True,'exact_source_subset_sha256':archive_hashes[0],'archive_v9_sha256':archive_hashes[1],'old_dictionary_version':'2026.09.3','new_dictionary_version':DICTIONARY_VERSION,'old_existing_versions_exact_noop':48,'new_versions':2,'v9_total_records':13191,'old_file_sha_size_mtime_unchanged':True,'old_pinned_raw_projection_hash_unchanged':True,'project_bytes_and_mtime_unchanged':True,'source_archives_unchanged':True,'standalone_same_exact_noop':True,'repeat_bundle_noop':50,'seconds':{'subset_preview':round(old_preview_seconds,3),'subset_install':round(old_install_seconds,3),'v9_preview':round(preview_seconds,3),'v9_install':round(install_seconds,3),'repeat_preview':round(repeat_preview_seconds,3),'repeat_install':round(repeat_install_seconds,3)}}
 (out/'acceptance.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2));print('PASS',summary)

def _manifests(archive):
 with zipfile.ZipFile(archive) as z:return [json.loads(z.read(n)) for n in z.namelist() if n.endswith('/manifest.json')]
if __name__=='__main__':run(*(Path(s).resolve() for s in sys.argv[1:5]))
