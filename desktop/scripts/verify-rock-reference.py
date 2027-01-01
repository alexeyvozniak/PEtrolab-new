"""Acceptance: actual built desktop UI and real Python service, only OS bridge replaced.
Use a fresh output directory and published Kola candidate ZIP. Optional v14 bundle.
"""
import json,sys,os,hashlib,mimetypes,subprocess,uuid
from pathlib import Path
from urllib.parse import unquote,urlsplit
from playwright.sync_api import sync_playwright
ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT/'src'))
from petrolab.ndjson_service import handle_request
def digest(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def run(out,bundle,legacy=None):
 out.mkdir(parents=True,exist_ok=False);os.environ['PETROLAB_REFERENCE_LIBRARY_DIR']=str(out/'ref')
 assert digest(bundle)=='79f5660ac0dd5c02ee1015879d3fa1ae17b1a8344b987cc2fa4e6676509e02a0'
 commands=[];errors=[];exports=[];projections=[]
 def call(command,**payload):
  r=handle_request(dict(command=command,payload=payload,protocol_version="1.0",request_id=str(uuid.uuid4())))
  assert 'result' in r,r;return r['result']
 integrated=legacy and digest(legacy)=="3dec02cd4501da85a2c35f9e643b8a0e08b917320f5775afc3eb7306225c3df4"
 for b in ([legacy] if integrated else [legacy,bundle]):
  if b:
   preview=call('reference.install_bundle',path=str(b));done=call('reference.install_bundle',path=str(b),preview_sha256=preview['preview_sha256']); print('installed',done['installed_count'],flush=True)
 f=json.loads(subprocess.check_output([sys.executable,str(ROOT/'desktop/tests/rocks_reference_fixture.py'),str(out/'fixture')],env={**os.environ,'PYTHONPATH':str(ROOT/'src')},text=True));db=Path(f['path']);before=digest(db)
 dist=ROOT/'desktop/dist/client';assert (dist/'index.html').is_file()
 def bridge(command,args):
  if command=='project_database_path':return str(db)
  if command=='pick_plot_export_path':return str(out/f'comparison-{len(exports)+1}.json')
  assert command=='petrolab_command',(command,args)
  req=json.loads(json.dumps(args['envelope']));cmd=req['command'];commands.append(cmd)
  if cmd=='reference.project':projections.append(req['payload'])
  if cmd=='reference.export':exports.append(req['payload'])
  return handle_request(req)
 def asset(route):
  uri=urlsplit(route.request.url);p=(dist/(unquote(uri.path).lstrip('/') or 'index.html')).resolve()
  if uri.hostname!='localhost':raise ValueError(uri)
  if not p.is_relative_to(dist) or not p.is_file():route.abort();return
  route.fulfill(body=p.read_bytes(),content_type=mimetypes.guess_type(p)[0] or 'application/octet-stream')
 with sync_playwright() as pw:
  browser=pw.chromium.launch(executable_path=os.environ.get('PETROLAB_CHROMIUM','/usr/bin/chromium'),args=['--no-sandbox','--disable-dev-shm-usage','--disable-gpu'])
  page=browser.new_page(viewport={'width':1440,'height':1000});page.set_default_timeout(35000)
  page.expose_function('petrolabTestBridge',bridge);page.add_init_script('window.__TAURI_INTERNALS__={invoke:(c,a)=>window.petrolabTestBridge(c,a||{})}');page.route('**/*',asset);page.on('pageerror',lambda e:errors.append(str(e)))
  page.goto('http://localhost:8213');page.get_by_role('button',name='Породы',exact=True).click()
  for group,sample in [('A','S1'),('B','S2')]:
   page.get_by_role('button',name=f'Изменить выборку {group}').click()
   dialog=page.get_by_role('dialog');dialog.get_by_role('button',name=f'{sample} ·',exact=False).click()
   dialog.get_by_role('checkbox').first.check();dialog.get_by_role('button',name='Применить · 1',exact=True).click()
  page.get_by_role('button',name='Сравнить с публикациями',exact=True).click()
  view=page.get_by_role('region',name='Сравнить валовые породы с публикациями')
  pin=view.get_by_label('Источник и редакция валовых анализов')
  pin.locator('option').nth(1).wait_for(state='attached')
  opts=pin.locator('option').evaluate_all('els=>els.map(e=>e.value)');print('options',opts,flush=True)
  kp=next(v for v in opts if v and json.loads(v)[0]=="kola-nosova-2021-bulk-dykes")
  wp=next((v for v in opts if v and json.loads(v)[0]=="zhu-2025-wafangdian-kimberlite-whole-rock"),None)
  assert len(opts)==(3 if integrated else 2) and bool(wp)==bool(integrated);pin.select_option(kp)
  expected_pin=[{'dataset_id':'kola-nosova-2021-bulk-dykes','version':'2021-08-19-r1'}]
  for label,fld in [('Валовая ось X','MgO'),('Валовая ось Y','CaO')]:
   sel=view.get_by_label(label);sel.locator('option').nth(1).wait_for(state='attached');vals=sel.locator('option').evaluate_all('els=>els.map(e=>e.value)')
   sel.select_option(next(v for v in vals if v and json.loads(v)[0]==fld and json.loads(v)[1]=='wt.%'))
  build=view.get_by_role('button',name='Построить сравнение',exact=True)
  build.click();result=view.get_by_role('region',name='Результат валового сравнения')
  result.locator('svg.plot-canvas').wait_for()
  assert result.locator('.reference-point').count()==64 and result.locator('.plot-point').count()==2
  result.locator('svg').scroll_into_view_if_needed();page.screenshot(path=out/'binary.png')
  svg=result.locator('svg');result.locator('.reference-point').first.focus();page.keyboard.press('Enter')
  assert 'T1-' in result.get_by_role('region',name='Опубликованная валовая проба').inner_text()
  result.get_by_role('button',name='Выгрузить составы и источники (JSON)').click()
  result.get_by_text('Сохранены составы, оси, нормировка и закреплённые версии источников.').wait_for()
  saved=json.loads((out/'comparison-1.json').read_text())['projection'];assert saved['datasets']==expected_pin and saved['filters']=={'domain':'whole-rock','observation_kind':'measured'} and saved['plottable_total']==64 and len(saved['project_points'])==2
  assert result.get_attribute('data-reference-sha256')==saved['reference_projection_sha256']
  region=view.get_by_label('Регион в источнике');region.select_option('Kandalaksha');assert not result.is_visible()
  build.click();result.locator('svg').wait_for();assert result.locator('.reference-point').count()==17
  region.select_option('');view.get_by_label('Вид сравнения пород').select_option('ree_pattern')
  group=view.get_by_label('Контекст валового профиля');group.select_option(index=1)
  view.get_by_label('Эталон валового профиля').select_option('sun_mcdonough_1989_c1_v1')
  build.click();result.locator('svg').wait_for()
  assert result.locator('.reference-series').count()==64
  result.locator('svg').scroll_into_view_if_needed();page.screenshot(path=out/'ree.png')
  result.get_by_role('button',name='Выгрузить составы и источники (JSON)').click()
  result.get_by_text('Сохранены составы, оси, нормировка и закреплённые версии источников.').wait_for()
  ree=json.loads((out/'comparison-2.json').read_text())['projection'];assert ree['datasets']==expected_pin and ree['plottable_total']==64 and ree['normalization']['label']=='C1 chondrite'
  assert all(len(p['vertices'])==len(ree['normalization']['concentrations']) for p in ree['rows'])
  for p in ree['rows']:
   for v in p['vertices']:
    if v['element'] in {'Gd','Yb'}:assert v['v'] is None and v['ratio'] is None
  # Verify the second supported normalized chart and its separate source pin.
  view.get_by_label('Вид сравнения пород').select_option('spider')
  view.get_by_label('Контекст валового профиля').select_option(index=1)
  view.get_by_label('Эталон валового профиля').select_option('sun_mcdonough_1989_mantle_diagram_v1')
  build.click();result.locator('svg').wait_for();assert result.locator('.reference-series').count()==64
  result.get_by_role('button',name='Выгрузить составы и источники (JSON)').click()
  result.get_by_text('Сохранены составы, оси, нормировка и закреплённые версии источников.').wait_for()
  spider=json.loads((out/'comparison-3.json').read_text())['projection'];assert spider['datasets']==expected_pin and spider['normalization']['label']=='Primitive mantle (diagram values)'
  second_report=None
  if integrated:
   view.get_by_label('Вид сравнения пород').select_option('binary');pin.select_option(wp)
   assert not result.is_visible() and region.input_value()=='';build.click();result.locator('svg').wait_for()
   assert result.locator('.reference-point').count()==28
   assert [[r['dataset_id'],r['version']] for r in projections[-1]['datasets']]==[json.loads(wp)]
   view.get_by_label('Регион в источнике').select_option('L1 pipe, Wafangdian kimberlite cluster, North China Craton, China');build.click()
   result.locator('svg').wait_for();assert result.locator('.reference-point').count()==10
   result.get_by_role('button',name='Выгрузить составы и источники (JSON)').click()
   result.get_by_text('Сохранены составы, оси, нормировка и закреплённые версии источников.').wait_for()
   waf=json.loads((out/'comparison-4.json').read_text())['projection'];assert waf['datasets']==[dict(zip(('dataset_id','version'),json.loads(wp)))] and waf['plottable_total']==10
   result.locator('svg').scroll_into_view_if_needed();page.screenshot(path=out/'wafangdian-L1.png')
   second_report={"pin":waf['datasets'],"all_points":28,"L1_points":10,"file_sha256":digest(out/'comparison-4.json')}
  assert not errors,errors
  assert all(q['filters']['domain']=='whole-rock' and q['filters']['observation_kind']=='measured' and len(q['datasets'])==1 and q['datasets'][0]['dataset_id'] in {'kola-nosova-2021-bulk-dykes','zhu-2025-wafangdian-kimberlite-whole-rock'} for q in projections)
  n_exports=4 if integrated else 3
  assert len(exports)==n_exports and before==digest(db)
  # Change the synthetic A's confirmed material through the real service,
  # simulating a stale cohort. The UI must refuse building or exporting.
  aid=ree['project_points'][0]['analysis_id'];call('project.rocks.analysis_domain.save',project_database_path=str(db),analysis_id=aid,domain='mineral',expected_revision=1,author='QA',basis='deliberate stale domain test')
  result.get_by_role('button',name='Выгрузить составы и источники (JSON)').click();view.get_by_role('alert').get_by_text('Состав выборки изменился',exact=False).wait_for()
  assert len(exports)==n_exports
  build.click();view.get_by_role('alert').get_by_text('Состав выборки изменился',exact=False).wait_for();assert not result.is_visible()
  browser.close()
 assert digest(bundle)=='79f5660ac0dd5c02ee1015879d3fa1ae17b1a8344b987cc2fa4e6676509e02a0'
 summary={'Kola_pin':expected_pin,'binary':{'reference_points':64,'own':2,'fingerprint':saved['reference_projection_sha256'],'file_sha256':digest(out/'comparison-1.json')},'Kandalaksha_subset':17,'REE':{'reference_series':64,'own':2,'standard':ree['normalization']['label'],'fields':list(ree['normalization']['concentrations']),'fingerprint':ree['reference_projection_sha256'],'file_sha256':digest(out/'comparison-2.json')},'spider':{'reference_series':64,'standard':spider['normalization']['label'],'file_sha256':digest(out/'comparison-3.json')},'independent_source_switch':second_report,'library_sha256':digest(legacy) if legacy else None,'stale_domain_rejected':True,'readonly_project_hash_verified_before_negative_test':before,'JS_errors':errors,'synthetic_project':True,'native_bridge_substituted':True}
 (out/'acceptance.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2));print(json.dumps(summary,ensure_ascii=False))
if __name__=='__main__':run(Path(sys.argv[1]).resolve(),Path(sys.argv[2]).resolve(),Path(sys.argv[3]).resolve() if len(sys.argv)>3 else None)
