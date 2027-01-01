"""Real built App + Python service; disposable fixture and open ZIP library.
Usage: PETROLAB_CHROMIUM=/tmp/chromium python desktop/scripts/verify-reference-usability.py OUT ZIP
Only native path picker is substituted. No project or external network access.
"""
import hashlib,json,mimetypes,os,subprocess,sys
from pathlib import Path
from urllib.parse import unquote,urlsplit
from playwright.sync_api import sync_playwright
ROOT=Path(__file__).resolve().parents[2]
CORE=Path(os.environ.get('PETROLAB_CORE_SRC',ROOT/'src'));sys.path.insert(0,str(CORE))
from petrolab.ndjson_service import handle_request

def run(out,archive):
 out.mkdir(parents=True,exist_ok=True);os.environ['PETROLAB_REFERENCE_LIBRARY_DIR']=str(out/'reference-library')
 dist=ROOT/'desktop/dist/client';assert (dist/'index.html').is_file()
 fixture=json.loads(subprocess.check_output([sys.executable,str(ROOT/'desktop/tests/reference_overlay_fixture.py'),str(out/'fixture')],env={**os.environ,'PYTHONPATH':str(CORE)},text=True));db=Path(fixture['path'])
 digest=lambda file:hashlib.sha256(file.read_bytes()).hexdigest()
 before=(digest(db),digest(archive));calls=[];errors=[]
 def bridge(command,args):
  if command=='project_database_path':return str(db)
  if command=='pick_reference_bundle':assert args.get('folder') is False;return str(archive)
  assert command=='petrolab_command',command
  request=json.loads(json.dumps(args['envelope']));calls.append(request['command']);return handle_request(request)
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
  axes('SiO2','MgO');own=panel.locator('.plot-point').first;own.wait_for();own.press('Enter');own_id=own.get_attribute('data-analysis-id')
  control=page.locator('.reference-control');control.locator('summary').first.click();control.get_by_role('button',name='Подключить библиотеку (ZIP)').click()
  preview=control.get_by_role('region',name='Проверка библиотеки');preview.get_by_text('Проверено наборов: 15').wait_for(timeout=15000)
  assert '414' in preview.inner_text();assert not list((out/'reference-library').glob('*.sqlite'))
  page.screenshot(path=out/'01-bundle-preview.png');preview.get_by_role('button',name='Установить библиотеку · 15').click()
  control.get_by_text('Библиотека установлена: новых пакетов 15.').wait_for(timeout=15000)
  assert control.locator('.reference-dataset').count()==15
  assert control.locator('.reference-dataset-list').evaluate('e=>e.clientHeight<=240')
  control.locator('.reference-filter-details summary').click();control.get_by_label('Литература: Минерал',exact=True).fill('флогопит')
  select=control.get_by_label('Выбрать: Минерал',exact=True);select.locator('option[value="phlogopite"]').wait_for(state="attached",timeout=15000)
  assert 'Флогопит (phlogopite)' in select.inner_text();select.select_option('phlogopite')
  control.get_by_role('button',name='Применить фильтры').click();control.get_by_role('button',name='Все подходящие · 1',exact=True).wait_for(timeout=15000)
  page.screenshot(path=out/'02-canonical-filter.png');control.get_by_role('button',name='Все подходящие · 1',exact=True).click()
  assert control.locator('.reference-dataset input:checked').count()==1
  control.get_by_role('button',name='Показать литературу').click();panel.get_by_text('Литература: 5 из 5',exact=False).wait_for(timeout=15000)
  assert panel.locator('.reference-point').count()==5;assert 'Выбранные анализы · 1' in page.locator('.plot-selection-footer').inner_text()
  page.screenshot(path=out/'03-five-compatible-points.png')
  control.locator('.reference-presets summary').click();control.get_by_label('Имя набора сравнения').fill('Флогопиты PANGAEA');control.get_by_role('button',name='Сохранить набор сравнения').click()
  control.get_by_role('button',name='Снять все · 1').click();assert panel.locator('.reference-point').count()==0
  control.get_by_role('button',name='Флогопиты PANGAEA · 1').click();assert control.locator('.reference-dataset input:checked').count()==1
  assert control.get_by_label('Литература: Минерал',exact=True).input_value()=='phlogopite'
  control.get_by_role('button',name='Показать литературу').click();panel.get_by_text('Литература: 5 из 5',exact=False).wait_for(timeout=15000)
  assert panel.locator(f'[data-analysis-id="{own_id}"]').get_attribute('aria-pressed')=='true'
  control.get_by_role('button',name='Скрыть литературу').click();control.get_by_role('button',name='Очистить фильтры').click();control.get_by_role('button',name='Снять все · 1').click()
  # The same catalog exposes Grib and Diavik aggregates only after a deliberate choice.
  control.get_by_label('Поиск набора').fill('grib');assert control.locator('.reference-dataset').count()==4
  control.get_by_label('Литература: Тип анализа').select_option('aggregate');control.get_by_role('button',name='Применить фильтры').click()
  control.get_by_text('Сейчас выбран слой средних составов',exact=False).wait_for();axes('CaO','MgO')
  control.get_by_label('Литература: Минерал',exact=True).fill('гранат');garnet=control.get_by_label('Выбрать: Минерал',exact=True);garnet.locator('option[value="garnet"]').wait_for(state="attached",timeout=15000);garnet.select_option('garnet');control.get_by_role('button',name='Применить фильтры').click();control.get_by_label('Поиск набора').fill('')
  control.get_by_role('button',name='Все подходящие · 2',exact=True).wait_for(timeout=15000);control.get_by_role('button',name='Все подходящие · 2',exact=True).click();assert control.locator('.reference-dataset input:checked').count()==2
  control.get_by_role('button',name='Показать литературу').click();panel.locator('.reference-point').first.wait_for(timeout=15000)
  page.screenshot(path=out/'04-aggregate-comparison.png')
  assert len(set(panel.locator('.reference-point').evaluate_all('els=>els.map(e=>e.getAttribute("stroke"))')))>1
  control.get_by_role('button',name='Скрыть литературу').click();control.get_by_role('button',name='Снять все · 2').click()
  axes('MgO','Al2O3');control.get_by_label('Литература: Тип анализа').select_option('measured');control.get_by_role('button',name='Применить фильтры').click()
  for phase,alias in [('clinopyroxene','клинопироксен'),('spinel','шпинель')]:
   control.get_by_label('Литература: Минерал',exact=True).fill(alias);select=control.get_by_label('Выбрать: Минерал',exact=True);select.locator(f'option[value="{phase}"]').wait_for(state='attached',timeout=15000);select.select_option(phase);control.get_by_role('button',name='Применить фильтры').click()
   control.get_by_role('button',name='Все подходящие · 1',exact=True).wait_for(timeout=15000);control.get_by_role('button',name='Все подходящие · 1',exact=True).click();control.get_by_role('button',name='Показать литературу').click()
   panel.get_by_text('Литература: 32 из 32',exact=False).wait_for(timeout=15000);assert panel.locator('.reference-point').count()==32
   page.screenshot(path=out/f'05-{phase}.png');control.get_by_role('button',name='Скрыть литературу').click();control.get_by_role('button',name='Снять все · 1').click()
  control.get_by_label('Литература: Минерал',exact=True).fill('оливин');select=control.get_by_label('Выбрать: Минерал',exact=True);select.locator('option[value="olivine"]').wait_for(state='attached',timeout=15000);select.select_option('olivine');control.get_by_role('button',name='Применить фильтры').click();
  control.get_by_text('Записей по фильтрам: 32 · числовые оси 0.',exact=False).wait_for(timeout=15000);assert control.get_by_role('button',name='Все подходящие · 0').is_disabled();page.screenshot(path=out/'06-olivine-no-compatible-axes.png')
  page.wait_for_timeout(1200);page.reload();page.get_by_role('button',name='Построение',exact=True).click();control=page.locator('.reference-control');control.locator('summary').first.click();control.locator('.reference-presets summary').click();control.get_by_role('button',name='Флогопиты PANGAEA · 1').click();assert control.locator('.reference-dataset input:checked').count()==1
  assert not errors,errors;browser.close()
 assert before==(digest(db),digest(archive)),"read-only comparison changed input database/archive"
 result={'bundles':15,'records':414,'compatible_phlogopite_points':5,'compatible_clinopyroxene_points':32,'compatible_spinel_points':32,'olivine_records_without_compatible_axes':32,'aggregate_source_colors_distinct':True,'preset_restored':True,'originals_unchanged':True,'native_picker_replaced':True,'errors':errors,'commands':calls};(out/'acceptance.json').write_text(json.dumps(result,ensure_ascii=False,indent=2));print('PASS',result)
if __name__=='__main__':run(Path(sys.argv[1]).resolve(),Path(sys.argv[2]).resolve())
