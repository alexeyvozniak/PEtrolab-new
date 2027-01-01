"""Real built App and Python, regional published data without known observation granularity.
The stale hash is intentionally simulated in a disposable synthetic project; no historical plot is modified.
"""
import hashlib,json,mimetypes,os,sqlite3,subprocess,sys
from pathlib import Path
from urllib.parse import unquote,urlsplit
from uuid import uuid4
from playwright.sync_api import sync_playwright
ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT/'src'))
from petrolab.ndjson_service import handle_request

def run(out,pack):
 out.mkdir(parents=True,exist_ok=True);os.environ['PETROLAB_REFERENCE_LIBRARY_DIR']=str(out/'reference-library');dist=ROOT/'desktop/dist/client';assert(dist/'index.html').exists();calls=[];errors=[]
 fixture=json.loads(subprocess.check_output([sys.executable,str(ROOT/'desktop/tests/reference_overlay_fixture.py'),str(out/'fixture')],env={**os.environ,'PYTHONPATH':str(ROOT/'src')},text=True));db=Path(fixture['path']);source=out/'fixture/test chemistry.csv';exported=out/'unknown-source.json'
 digest=lambda file:hashlib.sha256(file.read_bytes()).hexdigest()
 def measurements():
  with sqlite3.connect(db) as conn:return conn.execute('SELECT * FROM measurement ORDER BY measurement_id').fetchall()
 before=(digest(source),digest(pack/'analyses.ndjson'),measurements())
 def call(command,**payload):
  r=handle_request({'protocol_version':'1.0','request_id':str(uuid4()),'command':command,'payload':payload});calls.append(command);assert 'result' in r,r;return r['result']
 def bridge(command,args):
  if command=='project_database_path':return str(db)
  if command=='pick_media_folder':return str(pack)
  if command=='pick_plot_export_path':return str(exported)
  assert command=='petrolab_command',command
  request=json.loads(json.dumps(args['envelope']));calls.append(request['command']);return handle_request(request)
 def local_asset(route):
  uri=urlsplit(route.request.url);assert uri.hostname=='localhost';file=(dist/(unquote(uri.path).lstrip('/')or'index.html')).resolve()
  if not file.is_relative_to(dist) or not file.is_file():route.abort();return
  route.fulfill(body=file.read_bytes(),content_type=mimetypes.guess_type(file)[0] or 'application/octet-stream')
 with sync_playwright() as pw:
  browser=pw.chromium.launch(executable_path=os.environ.get('PETROLAB_CHROMIUM') or None,args=['--no-sandbox','--disable-dev-shm-usage','--disable-gpu']);page=browser.new_page(viewport={'width':1500,'height':1000})
  page.expose_function('petrolabTestBridge',bridge);page.add_init_script('window.__TAURI_INTERNALS__={invoke:(c,a)=>window.petrolabTestBridge(c,a||{})}');page.route('**/*',local_asset);page.on('pageerror',lambda e:errors.append(str(e)));page.goto('http://localhost:8214')
  page.get_by_role('button',name='Построение',exact=True).click();panel=page.locator('.plot-panel').first;panel.locator('svg.plot-canvas').wait_for();panel.get_by_label('Тип диаграммы').select_option('binary')
  for n,field in [(1,'SiO2'),(2,'MgO')]:
   selector=panel.get_by_label(f'Ось {n}');options=selector.locator('option').evaluate_all('els=>els.map(e=>e.value)');selector.select_option(next(v for v in options if json.loads(v)[0]==field and json.loads(v)[1]=='wt.%'))
  own=panel.locator('.plot-point').first;own.wait_for();own.press('Enter');ownid=own.get_attribute('data-analysis-id')
  side=page.locator('.reference-control');side.locator('summary').first.click();side.get_by_role('button',name='Подключить один пакет').click();side.get_by_text('Справочный пакет проверен.',exact=False).wait_for();side.locator('.reference-dataset input').first.check();side.get_by_role('button',name='Показать литературу').click();panel.get_by_text('Литература: 0 из 0',exact=False).wait_for(timeout=15000)
  side.get_by_role('button',name='Скрыть литературу').click();side.get_by_label('Литература: Тип анализа').select_option('unknown');side.get_by_role('button',name='Применить фильтры').click();side.locator('.reference-filter-details summary').click();side.get_by_label('Литература: Минерал',exact=True).fill('aegirine');side.get_by_role('button',name='Применить фильтры').click()
  m=json.loads((pack/'manifest.json').read_text());selector={k:m[k] for k in ('dataset_id','version')};scope={'phase':'aegirine','observation_kind':'unknown','domain':'mineral'}
  exact=call('reference.query',datasets=[selector],filters=scope,axes=[{'field':'SiO2','unit':'wt.%'},{'field':'MgO','unit':'wt.%'}]);assert exact['total']==6 and exact['plottable_total']>0,exact
  side.get_by_role('button',name='Показать литературу').click();panel.get_by_text(f'Литература (гранулярность не указана): {exact["plottable_total"]} из 6',exact=False).wait_for(timeout=15000);assert panel.locator('.reference-point').count()==exact['plottable_total'];assert panel.locator(f'[data-analysis-id="{ownid}"]').get_attribute('aria-pressed')=='true';page.screenshot(path=out/'01-unknown-explicit.png')
  panel.get_by_role('button',name='Выгрузить составы и источники (JSON)').click();panel.get_by_text('Сохранены составы и источники литературы.').wait_for();j=json.loads(exported.read_text());assert j['projection']['filters']['observation_kind']=='unknown';assert all(r['observation_kind']=='unknown' for r in j['projection']['rows']);assert 'reference_observation_granularity_unknown' in j['projection']['warnings']
  layouts=page.locator('.plot-saved-layouts');layouts.locator('summary').click();layouts.get_by_label('Название раскладки').fill('Old regional QA');layouts.get_by_role('button',name='Сохранить раскладку').click();layouts.get_by_text('Сохранена раскладка',exact=False).wait_for(timeout=15000);stored,=call('plot_spec.list',project_database_path=str(db));spec=call('plot_spec.open',project_database_path=str(db),id=stored['id']);original=spec['panels'][0]['reference_layer']['reference_projection_sha256'];spec['panels'][0]['reference_layer']['reference_projection_sha256']='0'*64
  with sqlite3.connect(db) as conn:conn.execute('UPDATE plot_specification SET definition_json=? WHERE id=?',(json.dumps(spec,ensure_ascii=False),stored['id']))
  stale_db_hash=digest(db);page.reload();page.get_by_role('button',name='Построение',exact=True).click();layouts=page.locator('.plot-saved-layouts');layouts.locator('summary').click();layouts.get_by_role('button',name='Открыть «Old regional QA»').click();layouts.get_by_role('button',name='Проверить заново без изменения исходной раскладки').click();review=layouts.get_by_role('region',name='Проверка сохранённой раскладки');review.get_by_text('Сохранённый SHA-256: '+'0'*64).wait_for();review.get_by_text('Новый SHA-256: '+original).wait_for();assert digest(db)==stale_db_hash;page.screenshot(path=out/'02-review-stale-layout.png')
  review.get_by_role('button',name='Открыть пересчитанную копию как черновик').click();layouts.get_by_text('Открыт пересчитанный черновик.',exact=False).wait_for();panel=page.locator('.plot-panel').first;panel.locator('.reference-point').first.wait_for(timeout=15000);assert digest(db)==stale_db_hash
  layouts.get_by_role('button',name='Сохранить раскладку').click();layouts.get_by_text('Сохранена раскладка',exact=False).wait_for(timeout=15000);copies=call('plot_spec.list',project_database_path=str(db));assert len(copies)==2;new=next(x for x in copies if x['id']!=stored['id']);reopened=call('plot_spec.open',project_database_path=str(db),id=new['id']);assert reopened['panels'][0]['reference_layer']['reference_projection_sha256']==original
  with sqlite3.connect(db) as conn:unchanged=json.loads(conn.execute('SELECT definition_json FROM plot_specification WHERE id=?',(stored['id'],)).fetchone()[0]);assert unchanged==spec
  assert not errors,errors;browser.close()
 assert before==(digest(source),digest(pack/'analyses.ndjson'),measurements())
 result={'dataset':selector,'declared_observation_kind':'unknown','measured_default_points':0,'explicit_unknown_phase':'aegirine','total':exact['total'],'plottable_total':exact['plottable_total'],'historical_hash_simulated':True,'strict_open_rejected':True,'read_only_metadata_review':True,'explicit_new_copy':True,'original_layout_and_measurements_unchanged':True,'source_unchanged':True,'native_dialog_replaced':True,'errors':errors,'calls':calls};(out/'acceptance.json').write_text(json.dumps(result,ensure_ascii=False,indent=2));print('PASS',result)
if __name__=='__main__':run(Path(sys.argv[1]).resolve(),Path(sys.argv[2]).resolve())
