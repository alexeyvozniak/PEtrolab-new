"""Verify historical exact 415 APFU layout vs new guard and unchanged raw layout, no mutation.
Both historical and new implementations are run against disposable fixtures and a shared test library.
"""
import hashlib,json,os,subprocess,sys
from pathlib import Path
from uuid import uuid4
ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT/'src'))
from petrolab.ndjson_service import handle_request

OLD_SOURCE='''
import hashlib,json,os,sys
from pathlib import Path
from uuid import uuid4
from petrolab.ndjson_service import handle_request
from petrolab.mineral_formulae import MICA_11
from petrolab.semantic_import import apply_semantic_decision
from test_reference_calculated_axes import apfu,reference
out=Path(sys.argv[1]);out.mkdir(parents=True,exist_ok=True)
def call(command,**payload):
 r=handle_request({'protocol_version':'1.0','request_id':str(uuid4()),'command':command,'payload':payload});assert 'result' in r,r;return r['result']
values=dict(SiO2=43.1988668773,Al2O3=12.220,MgO=28.9780325653,K2O=11.2874891553,FeO=0,Fe2O3=0,F=0,Cl=0)
source=out/'source.csv';db=out/'project.sqlite';source.write_text('Analysis,Method,'+','.join(f'{name} [wt.%]' for name in values)+'\\nM1,EPMA,'+','.join(map(str,values.values()))+'\\n');recipe=call('import.recipe.suggest',source_path=str(source))['recipe'];recipe=apply_semantic_decision(source,recipe,{'role':'mineral','value':'phlogopite','block_id':recipe['sections'][0]['block_id'],'range':{'start_row':2,'end_row':2,'start_column':0,'end_column':len(values)+1}});call('import.plan.apply',source_path=str(source),recipe=recipe,project_database_path=str(db));analysis,=call('project.analyses.list',project_database_path=str(db))['analyses']
args={'project_database_path':str(db),'method_id':MICA_11['method_id'],'analysis_id':analysis['analysis_id'],'measurement_ids':[m['measurement_id'] for m in analysis['measurement_list']]};review=call('formula.review',**args);run=call('formula.run',**args,input_fingerprint=review['input_fingerprint'],method_definition_fingerprint=review['method_definition_fingerprint']);pack=out/'synthetic-reference';pack.mkdir();data=(json.dumps(reference(values),ensure_ascii=False)+'\\n').encode();(pack/'analyses.ndjson').write_bytes(data);(pack/'manifest.json').write_text(json.dumps({'schema_version':1,'dataset_id':'historic-synthetic-reference','version':'1','title':'Synthetic fixture (not publication)','citation':'Synthetic test only, not literature','source_url':'https://example.test/fixture','license':'CC0-1.0','license_url':'https://creativecommons.org/publicdomain/zero/1.0/','redistributable':True,'data_sha256':hashlib.sha256(data).hexdigest()}));selector={k:call('reference.install',path=str(pack))['dataset'][k] for k in ('dataset_id','version')};defs=call('plot_data.catalog',project_database_path=str(db))['axes'];raw=[next(a for a in defs if a['field']==f) for f in ('SiO2','MgO')];specs={}
for name,axes in [('Historic APFU',[apfu(run,'Mg'),apfu(run,'Si')]),('Historic raw',raw)]:
 query={'kind':'binary','project_database_path':str(db),'axes':axes};p=call('plot_data.query',**query);pr=call('reference.project',datasets=[selector],filters={'phase':'phlogopite','domain':'mineral'},axes=[{k:a[k] for k in ('field','unit')} for a in axes],project_query=query,project_projection=p);assert pr['plottable_total']==1;panel={'id':str(uuid4()),'kind':'binary','axes':axes,'reference_layer':{k:pr[k] for k in ('datasets','filters','project_projection_sha256','reference_projection_sha256')}};specs[name]=call('plot_spec.save',project_database_path=str(db),name=name,analysis_ids=p['input_analysis_ids'],panels=[panel],colors={})
print(json.dumps(specs))
'''
def run(out,old):
 out.mkdir(parents=True,exist_ok=True);os.environ['PETROLAB_REFERENCE_LIBRARY_DIR']=str(out/'reference-library')
 actual_tree=subprocess.check_output(['git','-C',str(old),'rev-parse','HEAD^{tree}'],text=True).strip();assert actual_tree=='60ae3eab5a62e1ffdbf8faed7497cd2aab3ac72d';specs=json.loads(subprocess.check_output([sys.executable,'-c',OLD_SOURCE,str(out/'old')],cwd=old,env={**os.environ,'PYTHONPATH':os.pathsep.join(map(str,(old/'src',old/'tests')))},text=True));db=out/'old/project.sqlite';before=hashlib.sha256(db.read_bytes()).hexdigest()
 def call(command,**payload):return handle_request({'protocol_version':'1.0','request_id':str(uuid4()),'command':command,'payload':{'project_database_path':str(db),**payload}})
 raw=call('plot_spec.open',id=specs['Historic raw']['id']);assert raw.get('result')==specs['Historic raw'],raw
 historic=specs['Historic APFU'];blocked=call('plot_spec.open',id=historic['id']);assert blocked['error']['code']=='REFERENCE_PROJECTION_INVALID',blocked
 reviewed=call('plot_spec.review_reference',id=historic['id'])['result'];assert reviewed['proposal'] and not reviewed['persisted'],reviewed;assert reviewed['original']['panels'][0]['reference_layer']==historic['panels'][0]['reference_layer'];assert reviewed['panels'][0]['old_reference_sha256']!=reviewed['panels'][0]['new_reference_sha256'];assert reviewed['panels'][0]['plottable_total']==1;assert hashlib.sha256(db.read_bytes()).hexdigest()==before
 result={'historical_verified_tree':actual_tree,'raw_exact_unchanged':True,'historical_apfu_open_blocked':True,'review_can_recalculate_same_pinned_sources':True,'read_only_db_unchanged':True,'review':reviewed['panels']};(out/'acceptance.json').write_text(json.dumps(result,ensure_ascii=False,indent=2));print('PASS',result)
if __name__=='__main__':run(Path(sys.argv[1]).resolve(),Path(sys.argv[2]).resolve())
