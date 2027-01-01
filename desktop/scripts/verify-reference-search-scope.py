"""Real built App + Python service; disposable fixture and open ZIP library.
Usage: PETROLAB_CHROMIUM=/usr/bin/chromium python desktop/scripts/verify-reference-search-scope.py NEW_OUTPUT_DIR VERIFIED_ZIP [EXPECTED_SHA256 EXPECTED_PACKAGES]
The OS picker and Tauri transport are substituted; the built UI and Python service are real. No user project or network is needed.
"""
import hashlib,json,mimetypes,os,subprocess,sys
from pathlib import Path
from urllib.parse import unquote,urlsplit
from playwright.sync_api import sync_playwright
ROOT=Path(__file__).resolve().parents[2]
CORE=Path(os.environ.get('PETROLAB_CORE_SRC',ROOT/'src'));sys.path.insert(0,str(CORE))
from petrolab.ndjson_service import handle_request

def run(out,archive,expected_sha="91530cf591f2836e3514a513efc0e1d19f9540a94f195769e17535de495835e2",expected_packages=57):
 out.mkdir(parents=True,exist_ok=False);os.environ['PETROLAB_REFERENCE_LIBRARY_DIR']=str(out/'reference-library')
 dist=ROOT/'desktop/dist/client';assert (dist/'index.html').is_file()
 fixture=json.loads(subprocess.check_output([sys.executable,str(ROOT/'desktop/tests/reference_overlay_fixture.py'),str(out/'fixture')],env={**os.environ,'PYTHONPATH':str(CORE)},text=True));db=Path(fixture['path'])
 digest=lambda file:hashlib.sha256(file.read_bytes()).hexdigest()
 before=(digest(db),digest(archive));errors=[];projected=[]
 assert before[1]==expected_sha,'requires the exact pinned public source bundle'
 def bridge(command,args):
  if command=='project_database_path':return str(db)
  if command=='pick_reference_bundle':assert args.get('folder') is False;return str(archive)
  assert command=='petrolab_command',command
  request=json.loads(json.dumps(args['envelope']))
  if request['command']=='reference.project':projected.append(request['payload'])
  return handle_request(request)
 def local_asset(route):
  uri=urlsplit(route.request.url);assert uri.hostname=='localhost'
  file=(dist/(unquote(uri.path).lstrip('/') or 'index.html')).resolve()
  if not file.is_relative_to(dist) or not file.is_file():route.abort();return
  route.fulfill(body=file.read_bytes(),content_type=mimetypes.guess_type(file)[0] or 'application/octet-stream')
 with sync_playwright() as pw:
  browser=pw.chromium.launch(executable_path=os.environ.get('PETROLAB_CHROMIUM') or None,args=['--no-sandbox','--disable-dev-shm-usage','--disable-gpu'])
  page=browser.new_page(viewport={'width':1440,'height':1024},device_scale_factor=1)
  page.expose_function('petrolabTestBridge',bridge);page.add_init_script('window.__TAURI_INTERNALS__={invoke:(c,a)=>window.petrolabTestBridge(c,a||{})}')
  page.route('**/*',local_asset);page.on('pageerror',lambda e:errors.append(str(e)));page.goto('http://localhost:8213')
  page.get_by_role('button',name='Построение',exact=True).click();panel=page.locator('.plot-panel').first;panel.locator('svg.plot-canvas').wait_for()
  panel.get_by_label('Тип диаграммы').select_option('binary')
  def axes(x,y):
   for n,field in [(1,x),(2,y)]:
    selector=panel.get_by_label(f'Ось {n}');options=selector.locator('option').evaluate_all('els=>els.map(e=>e.value)')
    selector.select_option(next(v for v in options if json.loads(v)[0]==field and json.loads(v)[1]=='wt.%'))
  axes('CaO','MgO');control=page.locator('.reference-control');control.locator('summary').first.click()
  page.set_default_timeout(120000)
  control.get_by_role('button',name='Подключить библиотеку (ZIP)').click()
  preview=control.get_by_role('region',name='Проверка библиотеки')
  install=preview.get_by_role('button',name='Установить библиотеку',exact=False)
  install.wait_for();count=int(install.inner_text().split('·')[-1]);assert count==expected_packages;install.click()
  control.get_by_text(f'Библиотека установлена: новых пакетов {count}.').wait_for()
  page.wait_for_function("() => document.querySelectorAll('.reference-dataset').length>20")
  from petrolab import reference_library
  facet=reference_library.command('facets',{'axes':[{'field':'CaO','unit':'wt.%'},{'field':'MgO','unit':'wt.%'}],'filters':{'domain':'mineral','observation_kind':'measured'}})
  keep={(p['dataset_id'],p['version']) for p in facet['compatible_datasets']}
  good=[d for d in facet['datasets'] if (d['dataset_id'],d['version']) in keep and d['exportable'] and 0<d['plottable_total']<100 and not d.get('source_metadata',{}).get('revision_parent')]
  # Exclude ambiguous revisions, and choose titles/IDs with a single matching version.
  good=[d for d in good if sum(d['dataset_id'] in ' '.join((q.get('title',''),q['dataset_id'],q['version'])) for q in facet['datasets'])==1 and sum(q['dataset_id']==d['dataset_id'] for q in facet['datasets'])==1]
  assert len(good)>=2 and len(keep)>20,(len(good),len(keep))
  reset=control.get_by_role('button',name=f'Все подходящие · {len(keep)}',exact=True)
  reset.wait_for();assert not reset.is_enabled()
  picks=[good[0],good[1]]
  pins=[{k:d[k] for k in ('dataset_id','version')} for d in picks]
  sel=control.get_by_label('Поиск набора')
  for i,d in enumerate(picks):
   sel.fill(d['dataset_id']);add=control.get_by_role('button',name='Добавить из найденных · 1',exact=True)
   add.wait_for();assert add.is_enabled();assert control.locator('.reference-dataset').count()==1
   if i==1:
    assert control.locator('.reference-dataset input:checked').count()==0
    assert picks[0]['dataset_id'] in control.get_by_label('Выбранные литературные источники').inner_text()
    add.scroll_into_view_if_needed();page.screenshot(path=out/'source-search-before-add.png')
   add.click();assert control.locator('.reference-active-sources button').count()==i+1
  sel.fill('');control.get_by_role('button',name='Показать литературу').click()
  panel.locator('.reference-point').first.wait_for()
  layer=json.loads(panel.get_attribute('data-reference-layer'));assert layer['datasets']==pins and panel.get_attribute('data-reference-exportable')=='true'
  assert panel.locator('.reference-point').count()==sum(d['plottable_total'] for d in picks)
  assert projected
  matched=next(req for req in projected if req['project_projection']['projection_sha256']==layer['project_projection_sha256'] and req['datasets']==pins)
  export=reference_library.command('export',{**matched,'reference_projection_sha256':layer['reference_projection_sha256'],'output_path':str(out/'pinned-projection.json')})
  metadata=json.loads((out/'pinned-projection.json').read_text())['projection'];assert metadata['datasets']==pins and metadata['reference_projection_sha256']==layer['reference_projection_sha256']
  assert metadata['project_projection_sha256']==layer['project_projection_sha256']
  assert {(r['dataset_id'],r['version']) for r in metadata['rows']}=={(d['dataset_id'],d['version']) for d in picks}
  assert not errors;panel.scroll_into_view_if_needed();page.screenshot(path=out/'source-search-compared.png')
  browser.close()
 assert before==(digest(db),digest(archive))
 result={'source_sha256':before[1],'installed_packages':count,'axis_fields':['CaO','MgO'],'axis_units':'wt.%','global_compatible_by_service':len(keep),'pinned_sources':pins,'project_points':len(metadata['project_points']),'reference_points':len(metadata['rows']),'reference_projection_sha256':layer['reference_projection_sha256'],'export_sha256':export['sha256'],'sources_and_project_unchanged':True,'native_bridge_substituted':True,'js_errors':errors}
 (out/'acceptance.json').write_text(json.dumps(result,ensure_ascii=False,indent=2));print(json.dumps(result,ensure_ascii=False),flush=True)
if __name__=='__main__':
 args=sys.argv[3:];assert len(args) in (0,2)
 run(Path(sys.argv[1]).resolve(),Path(sys.argv[2]).resolve(),**({'expected_sha':args[0],'expected_packages':int(args[1])} if args else {}))
