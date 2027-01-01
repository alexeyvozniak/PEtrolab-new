"""Public v14 in real built UI, measured Sr ratio overlay with a computed-initial-ratio inspector check.
A synthetic project and substituted native picker/IPC only. No user project or persistent catalog touched.
Usage: PETROLAB_CHROMIUM=/tmp/chromium python desktop/scripts/verify-isotope-search-integration.py NEW_DIR VERIFIED_PUBLIC_ZIP EXPECTED_SHA COUNT
"""
import hashlib,json,mimetypes,os,sys,zipfile,re
from pathlib import Path
from urllib.parse import unquote,urlsplit
from uuid import uuid4
from contextlib import closing
from playwright.sync_api import sync_playwright
ROOT=Path(__file__).resolve().parents[2];CORE=ROOT/'src';sys.path.insert(0,str(CORE))
from petrolab.ndjson_service import handle_request
from petrolab.desktop_workflow import suggest_import_recipe
from petrolab.import_apply import apply_import_plan,open_project
from petrolab.import_preview import inspect_source,create_import_plan,semantic_fingerprint
from petrolab.rocks import save_domain
from petrolab.reference_library import command
def digest(file):return hashlib.sha256(file.read_bytes()).hexdigest()
def run(out,archive,expected_sha,count):
 out.mkdir(parents=True,exist_ok=False);os.environ['PETROLAB_REFERENCE_LIBRARY_DIR']=str(out/'reference-library')
 dist=ROOT/'desktop/dist/client';assert (dist/'index.html').is_file()
 f=out/'synthetic-own.csv';db=out/'synthetic-own.sqlite'
 f.write_text('Analysis,Mineral,Method,87Rb/86Sr [ratio],87Sr/86Sr [ratio],87Sr/86Sr(i) [ratio]\nA,apatite,LA-MC-ICP-MS,0.008,0.71940,0.71900\nB,apatite,LA-MC-ICP-MS,0.009,0.72920,0.72800\n',encoding='utf-8')
 recipe=suggest_import_recipe(f)['recipe'];plan=create_import_plan(inspect_source(f),recipe);recipe['global_decisions']['sample_assignments']={r['preview_id']:{'sample_id':str(uuid4()),'sample_name':'own-'+str(i+1),'mode':'new','decided_at':'2027-01-02T00:00:00Z'} for i,r in enumerate(plan['planned_records'])};recipe['semantic_fingerprint']=semantic_fingerprint(recipe);apply_import_plan(db,f,recipe)
 with closing(open_project(db)) as conn: ids=[r[0] for r in conn.execute('select analysis_id from analysis order by source_row_number')]
 for aid in ids:save_domain(db,dict(analysis_id=aid,domain='mineral',author='QA',basis='Synthetic own mineral sample',expected_revision=0))
 before=(digest(db),digest(f),digest(archive));assert before[-1]==expected_sha
 selected={'dataset_id':'nanping-rao-2020-sr-isotopes','version':'2020-table4-in-situ-ratios-v1'}
 with zipfile.ZipFile(archive) as z:
  m=json.loads(z.read('datasets/'+selected['dataset_id']+'/manifest.json'));assert selected['version']==m['version']
  rows=list(map(json.loads,z.read('datasets/'+selected['dataset_id']+'/analyses.ndjson').splitlines()));assert len(rows)==28
  wanted=next(r for r in rows if any(x.get('source_metadata',{}).get('rounded_zero_2SD') for x in r['measurements']) and any(x.get('uncertainty') is not None for x in r['measurements']))
 raw_cells=[x['source_metadata']['full_published_cell'] for x in wanted['measurements']]
 errors=[];projected=[]
 def bridge(cmd,args):
  if cmd=='project_database_path':return str(db)
  if cmd=='pick_reference_bundle':assert args.get('folder') is False;return str(archive)
  assert cmd=='petrolab_command',cmd
  req=json.loads(json.dumps(args['envelope']))
  if req['command']=='reference.project':projected.append(req['payload'])
  return handle_request(req)
 def asset(route):
  uri=urlsplit(route.request.url);assert uri.hostname=='localhost'
  file=(dist/(unquote(uri.path).lstrip('/') or 'index.html')).resolve()
  if not file.is_relative_to(dist) or not file.is_file():route.abort();return
  route.fulfill(body=file.read_bytes(),content_type=mimetypes.guess_type(file)[0] or 'application/octet-stream')
 with sync_playwright() as pw:
  browser=pw.chromium.launch(executable_path=os.environ.get('PETROLAB_CHROMIUM') or None,args=['--no-sandbox','--disable-dev-shm-usage','--disable-gpu'])
  page=browser.new_page(viewport={'width':1440,'height':1024},device_scale_factor=1);page.set_default_timeout(120000)
  page.expose_function('petrolabTestBridge',bridge);page.add_init_script('window.__TAURI_INTERNALS__={invoke:(c,a)=>window.petrolabTestBridge(c,a||{})}')
  page.route('**/*',asset);page.on('pageerror',lambda e:errors.append(str(e)));page.goto('http://localhost:8214')
  page.get_by_role('button',name='Построение',exact=True).click();panel=page.locator('.plot-panel').first;panel.locator('svg.plot-canvas').wait_for()
  panel.get_by_label('Тип диаграммы').select_option('binary')
  for i,field in [(1,'87Rb/86Sr'),(2,'87Sr/86Sr')]:
   a=panel.get_by_label(f'Ось {i}');options=a.locator('option').evaluate_all('els=>els.map(e=>e.value)');a.select_option(next(v for v in options if json.loads(v)[0]==field and json.loads(v)[1]=='ratio'))
  control=page.locator('.reference-control');control.locator('summary').first.click();control.get_by_role('button',name='Подключить библиотеку (ZIP)').click()
  install=control.get_by_role('region',name='Проверка библиотеки').get_by_role('button',name='Установить библиотеку',exact=False);install.wait_for();assert int(install.inner_text().split('·')[-1])==count;install.click();control.get_by_text(f'Библиотека установлена: новых пакетов {count}.').wait_for()
  control.locator('.reference-filter-details summary').click()
  class_control=control.get_by_label('Литература: Минеральный класс');class_control.fill('phosphate')
  control.get_by_role('button',name='Применить фильтры',exact=True).click()
  control.get_by_label('Поиск набора').fill(selected['dataset_id']);add=control.get_by_role('button',name='Добавить из найденных · 1',exact=True);add.wait_for();assert add.is_enabled();add.click()
  control.get_by_role('button',name='Показать литературу').click();panel.locator('.reference-point').first.wait_for()
  assert panel.locator('.reference-point').count()==28 and panel.get_by_text(re.compile(r"Свои: 2.*Литература: 28 из 28")).count()==1
  assert panel.get_by_text(re.compile(r"без интервалов неопределённости")).count()>=1
  layer=json.loads(panel.get_attribute('data-reference-layer'));assert layer['datasets']==[selected] and layer['filters']['mineral_class']=='phosphate'
  point=panel.get_by_role('button',name=f"Опубликованный анализ {wanted['source_record_id']} · {selected['dataset_id']} · {selected['version']}",exact=True)
  point.focus();point.press('Enter')
  table=panel.get_by_role('table',name='Состав из источника');table.wait_for();text=table.inner_text();assert all(x in text for x in raw_cells) and 'округлено до 0' in text and '±' in text and '±0 ratio' not in text
  initial=panel.get_by_role('region',name='Начальное изотопное отношение (расчёт источника)');assert wanted['source_metadata']['derived_initial_ratio']['raw_token'] in initial.inner_text() and 'не измеренное' in initial.inner_text()
  assert not errors;panel.scroll_into_view_if_needed();page.screenshot(path=out/'isotope-comparison.png')
  table.scroll_into_view_if_needed();page.screenshot(path=out/'isotope-provenance.png');browser.close()
  req=next(a for a in projected if a['datasets']==[selected] and a['filters']['mineral_class']=='phosphate' and a['project_projection']['projection_sha256']==layer['project_projection_sha256'])
  export=command('export',{**req,'reference_projection_sha256':layer['reference_projection_sha256'],'output_path':str(out/'reference-export.json')})
  data=json.loads((out/'reference-export.json').read_text())['projection'];assert data['reference_projection_sha256']==layer['reference_projection_sha256'] and len(data['rows'])==28
  actual={r['source_record_id']:r for r in data['rows']}
  for r in rows:
   x=actual[r['source_record_id']];assert all(m.get('uncertainty')==n.get('uncertainty') and m['source_metadata']==n['source_metadata'] and m['raw_token']==n['raw_token'] for m,n in zip(x['measurements'],r['measurements']))
  assert before==(digest(db),digest(f),digest(archive))
  report={'reference_sha256':expected_sha,'packages_installed':count,'project_points':2,'reference_points':28,'explicit_group_filter':'phosphate','pinned':selected,'all_source_cells_and_uncertainty_verified':112,'rounded_zero_and_derived_initial_ratio_displayed':True,'export_sha256':export['sha256'],'sources_and_project_unchanged':True,'native_bridge_substituted':True,'js_errors':errors}
  (out/'acceptance.json').write_text(json.dumps(report,indent=2));print(json.dumps(report,indent=2),flush=True)
if __name__=='__main__':run(Path(sys.argv[1]).resolve(),Path(sys.argv[2]).resolve(),sys.argv[3],int(sys.argv[4]))
