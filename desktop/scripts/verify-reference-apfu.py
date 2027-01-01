"""Actual built App and Python service, explicit project phase and synthetic mineral formula fixture."""
import hashlib,json,mimetypes,os,sys
from pathlib import Path
from urllib.parse import unquote,urlsplit
from uuid import uuid4
from playwright.sync_api import sync_playwright
ROOT=Path(__file__).resolve().parents[2];sys.path[:0]=[str(ROOT/'src'),str(ROOT/'tests')]
from petrolab.ndjson_service import handle_request
from petrolab.mineral_formulae import MICA_11
from petrolab.semantic_import import apply_semantic_decision
from test_reference_calculated_axes import apfu, reference

def run(out):
 out.mkdir(parents=True,exist_ok=True);os.environ['PETROLAB_REFERENCE_LIBRARY_DIR']=str(out/'reference-library');dist=ROOT/'desktop/dist/client';assert(dist/'index.html').exists();calls=[];errors=[]
 def call(command,**payload):
  envelope={"protocol_version":"1.0","request_id":str(uuid4()),"command":command,"payload":payload};response=handle_request(envelope);calls.append(command);assert 'result' in response,response;return response['result']
 values=dict(SiO2=43.1988668773, Al2O3=12.220, MgO=28.9780325653, K2O=11.2874891553,FeO=0,Fe2O3=0,F=0,Cl=0)
 pack=out/'synthetic-reference';pack.mkdir();rows=[reference(values),{**reference(values),'source_record_id':'wrong-phase','source_locator':'Synthetic row 2','phase':'garnet','phase_original':'garnet','phase_group':'garnet'}]
 data=''.join(json.dumps(row,ensure_ascii=False)+'\n' for row in rows).encode();(pack/'analyses.ndjson').write_bytes(data);(pack/'manifest.json').write_text(json.dumps({'schema_version':1,'dataset_id':'synthetic-phase-qa','version':'1','title':'Synthetic fixture (not publication)','citation':'Synthetic test only, not literature','source_url':'https://example.test/fixture','license':'CC0-1.0','license_url':'https://creativecommons.org/publicdomain/zero/1.0/','redistributable':True,'data_sha256':hashlib.sha256(data).hexdigest()}))
 dataset=call('reference.install',path=str(pack))['dataset'];selector={k:dataset[k] for k in ('dataset_id','version')}
 def fixture(confirmed):
  db=out/('confirmed.sqlite' if confirmed else 'unconfirmed.sqlite');source=out/('confirmed.csv' if confirmed else 'unconfirmed.csv');source.write_text('Analysis,Method,'+','.join(f'{name} [wt.%]' for name in values)+'\nM1,EPMA,'+','.join(map(str,values.values()))+'\n')
  recipe=call('import.recipe.suggest',source_path=str(source))['recipe']
  if confirmed:recipe=apply_semantic_decision(source,recipe,{'role':'mineral','value':'phlogopite','block_id':recipe['sections'][0]['block_id'],'range':{'start_row':2,'end_row':2,'start_column':0,'end_column':len(values)+1}})
  call('import.plan.apply',source_path=str(source),recipe=recipe,project_database_path=str(db));analysis,=call('project.analyses.list',project_database_path=str(db))['analyses']
  args={'project_database_path':str(db),'method_id':MICA_11['method_id'],'analysis_id':analysis['analysis_id'],'measurement_ids':[m['measurement_id'] for m in analysis['measurement_list']]};review=call('formula.review',**args);formula=call('formula.run',**args,input_fingerprint=review['input_fingerprint'],method_definition_fingerprint=review['method_definition_fingerprint'])
  query={'kind':'binary','project_database_path':str(db),'axes':[apfu(formula,'Mg'),apfu(formula,'Si')]};projection=call('plot_data.query',**query);panel={'id':str(uuid4()),'kind':'binary','axes':query['axes']}
  if confirmed:
   derived=call('reference.project',datasets=[selector],filters={'phase':'phlogopite','domain':'mineral'},axes=[{k:a[k] for k in ('field','unit')} for a in query['axes']],project_query=query,project_projection=projection);assert derived['plottable_total']==1
   panel['reference_layer']={k:derived[k] for k in ('datasets','filters','project_projection_sha256','reference_projection_sha256')}
  layout=call('plot_spec.save',project_database_path=str(db),name='APFU QA',analysis_ids=projection['input_analysis_ids'],panels=[panel],colors={});return db,source,panel,layout
 confirmed,source,panel_spec,_=fixture(True);unconfirmed,source2,_,_=fixture(False)
 digest=lambda file:hashlib.sha256(file.read_bytes()).hexdigest()
 before=tuple(map(digest,(confirmed,unconfirmed,source,source2,pack/'analyses.ndjson')))
 exported=out/'apfu-provenance.json'
 def bridge(command,args,db):
  if command=='project_database_path':return str(db)
  if command=='pick_plot_export_path':return str(exported)
  assert command=='petrolab_command',command
  request=json.loads(json.dumps(args['envelope']));calls.append(request['command']);return handle_request(request)
 def local_asset(route):
  uri=urlsplit(route.request.url);assert uri.hostname=='localhost';file=(dist/(unquote(uri.path).lstrip('/')or'index.html')).resolve()
  if not file.is_relative_to(dist) or not file.is_file():route.abort();return
  route.fulfill(body=file.read_bytes(),content_type=mimetypes.guess_type(file)[0] or 'application/octet-stream')
 with sync_playwright() as pw:
  browser=pw.chromium.launch(executable_path=os.environ.get('PETROLAB_CHROMIUM') or None,args=['--no-sandbox','--disable-dev-shm-usage','--disable-gpu'])
  def session(db):
   page=browser.new_page(viewport={'width':1500,'height':1000});page.expose_function('petrolabTestBridge',lambda c,a:bridge(c,a,db));page.add_init_script('window.__TAURI_INTERNALS__={invoke:(c,a)=>window.petrolabTestBridge(c,a||{})}');page.route('**/*',local_asset);page.on('pageerror',lambda e:errors.append(str(e)));page.goto('http://localhost:8214');page.get_by_role('button',name='Построение',exact=True).click();layouts=page.locator('.plot-saved-layouts');layouts.locator('summary').click();layouts.get_by_role('button',name='Открыть «APFU QA»').click();return page
  page=session(confirmed);panel=page.locator('.plot-panel').first;panel.get_by_text('Литература: 1 из 1',exact=False).wait_for(timeout=15000);assert json.loads(panel.get_attribute('data-reference-layer'))==panel_spec['reference_layer'];panel.locator('.reference-point').first.press('Enter');axis=panel.get_by_role('region',name='Происхождение расчётных осей');axis.wait_for();assert 'Фаза источника: Флогопит' in axis.inner_text() and 'назначение при импорте' in axis.inner_text();axis.scroll_into_view_if_needed();page.screenshot(path=out/'01-apfu-confirmed.png')
  panel.get_by_role('button',name='Выгрузить составы и источники (JSON)').click();panel.get_by_text('Сохранены составы и источники литературы.').wait_for();proof=json.loads(exported.read_text())['projection']['rows'][0]['matched_axes'][0]['calculation_provenance'];assert proof['reference_phase_evidence']['phase_identity']=='phlogopite';assert proof['project_phase_evidence'][0]['kind']=='user_assigned_phase'
  page.close();page=session(unconfirmed);panel=page.locator('.plot-panel').first;sidebar=page.locator('.reference-control');sidebar.locator('summary').first.click();sidebar.locator('.reference-dataset input').first.check();sidebar.locator('.reference-filter-details summary').click();sidebar.get_by_label('Литература: Минерал',exact=True).fill('phlogopite');sidebar.get_by_role('button',name='Применить фильтры').click();sidebar.get_by_role('button',name='Показать литературу').click();panel.get_by_text('Подтвердите минерал при импорте',exact=False).wait_for(timeout=15000);assert panel.locator('.reference-point').count()==0;page.screenshot(path=out/'02-apfu-unconfirmed-blocked.png');assert not errors,errors;browser.close()
 assert before==tuple(map(digest,(confirmed,unconfirmed,source,source2,pack/'analyses.ndjson')))
 result={'fixture':'synthetic phase/stoichiometry; not empirical publication','confirmed_apfu_plot_points':1,'unconfirmed_project_blocked':True,'exact_layout_reopened':True,'phase_evidence_exported':True,'project_and_source_files_unchanged':True,'errors':errors,'calls':calls};(out/'acceptance.json').write_text(json.dumps(result,ensure_ascii=False,indent=2));print('PASS',result)
if __name__=='__main__':run(Path(sys.argv[1]).resolve())
