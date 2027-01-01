"""Independent global catalog in real built desktop App and Python service.
Usage: PETROLAB_CHROMIUM=/tmp/chromium python desktop/scripts/verify-reference-catalog.py OUT ZIP
Only native path picker and absence of an open project substituted. No external network.
"""
import hashlib,json,mimetypes,os,sqlite3,subprocess,sys,zipfile
from pathlib import Path
from urllib.parse import unquote,urlsplit
from playwright.sync_api import sync_playwright
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'src'))
from petrolab.ndjson_service import handle_request

def run(out,archive):
 out.mkdir(parents=True,exist_ok=True);os.environ['PETROLAB_REFERENCE_LIBRARY_DIR']=str(out/'reference-library')
 dist=ROOT/'desktop/dist/client';assert (dist/'index.html').is_file()
 with zipfile.ZipFile(archive) as z:expected=json.loads(z.read('COVERAGE.json'))
 fixture=json.loads(subprocess.check_output([sys.executable,str(ROOT/'desktop/tests/reference_overlay_fixture.py'),str(out/'fixture')],env={**os.environ,'PYTHONPATH':str(ROOT/'src')},text=True));db=Path(fixture['path'])
 digest=lambda file:hashlib.sha256(file.read_bytes()).hexdigest()
 source=out/'fixture/test chemistry.csv'
 def measurements():
  with sqlite3.connect(db) as conn:return conn.execute('SELECT * FROM measurement ORDER BY measurement_id').fetchall()
 before=(digest(db),digest(archive),digest(source),measurements());calls=[];errors=[]
 def bridge(command,args,project):
  if command=='project_database_path':
   if not project:raise RuntimeError('No project selected in this acceptance session')
   return str(db)
  if command=='pick_reference_bundle':assert args.get('folder') is False;return str(archive)
  if command=='pick_plot_export_path':return str(out/'apatite-source.json')
  assert command=='petrolab_command',command
  request=json.loads(json.dumps(args['envelope']));calls.append(request['command']);return handle_request(request)
 def local_asset(route):
  uri=urlsplit(route.request.url);assert uri.hostname=='localhost'
  file=(dist/(unquote(uri.path).lstrip('/') or 'index.html')).resolve()
  if not file.is_relative_to(dist) or not file.is_file():route.abort();return
  route.fulfill(body=file.read_bytes(),content_type=mimetypes.guess_type(file)[0] or 'application/octet-stream')
 with sync_playwright() as pw:
  browser=pw.chromium.launch(executable_path=os.environ.get('PETROLAB_CHROMIUM') or None,args=['--no-sandbox','--disable-dev-shm-usage','--disable-gpu'])
  def session(project):
   page=browser.new_page(viewport={'width':1500,'height':1000},device_scale_factor=1)
   page.expose_function('petrolabTestBridge',lambda c,a:bridge(c,a,project));page.add_init_script('window.__TAURI_INTERNALS__={invoke:(c,a)=>window.petrolabTestBridge(c,a||{})}')
   page.route('**/*',local_asset);page.on('pageerror',lambda e:errors.append(str(e)));page.goto('http://localhost:8213')
   return page
  page=session(False)
  page.get_by_role('button',name='Минералы',exact=True).click();control=page.locator('.reference-library-workspace')
  control.get_by_text('Пакеты ещё не подключены.',exact=False).wait_for(timeout=15000)
  assert control.get_by_role('button',name='Сравнить',exact=True).count()==0
  control.get_by_role('button',name='Подключить ZIP-библиотеку').click();preview=control.get_by_role('region',name='Предпросмотр библиотеки')
  n=expected['dataset_count'];total=expected['totals']['observations'];preview.get_by_text(f'Проверено наборов: {n} · записей {total}').wait_for(timeout=15000)
  preview.get_by_role('button',name=f'Установить · {n}').click();control.get_by_text(f'Установлено новых пакетов: {n}.').wait_for(timeout=15000)
  summary=control.get_by_label('Покрытие библиотеки');summary.get_by_text(str(total),exact=True).wait_for(timeout=15000)
  assert all(str(expected['kind_counts'][kind]) in summary.inner_text() for kind in ('measured','aggregate','source_derived'))
  assert control.get_by_role('button',name='Сравнить',exact=True).count()==0
  page.screenshot(path=out/'01-global-inventory.png')
  # Real independent discovery metadata, not substitution for the source phase.
  class_test=False;hydrous_test=False
  if expected['dataset_count'] in (36,39,44,46,48,50,51):
   oxide_count={36:73,39:2614,44:2614,46:2639,48:2639,50:2816,51:2820}[expected['dataset_count']];spinel_count=32 if expected['dataset_count']==36 else 2513
   control.get_by_label('Найти: Минеральный класс').fill('оксиды');class_choice=control.get_by_label('Каталог: Минеральный класс',exact=True);class_choice.select_option('oxide');control.get_by_role('button',name='Применить фильтры').click();summary.locator(':scope > div').first.get_by_text(str(oxide_count),exact=True).wait_for(timeout=15000)
   control.get_by_label('Найти: Общая группа (справочник)').fill('шпинели');group_choice=control.get_by_label('Каталог: Общая группа (справочник)',exact=True);group_choice.select_option('spinel-group');control.get_by_role('button',name='Применить фильтры').click();summary.locator(':scope > div').first.get_by_text(str(spinel_count),exact=True).wait_for(timeout=15000);assert 'Группа в источнике' in control.get_by_role('table',name='Покрытие по фазам и источникам').inner_text();page.screenshot(path=out/'01b-class-group-oxide.png')
   control.get_by_label('Найти: Общая группа (справочник)').fill('слюды');group_choice.select_option('mica-group');control.get_by_role('button',name='Применить фильтры').click();control.get_by_text('Нет записей по заданным точным фильтрам.',exact=False).wait_for(timeout=15000);class_test=True
   control.get_by_role('button',name='Сбросить').click();summary.locator(':scope > div').first.get_by_text(str(total),exact=True).wait_for(timeout=15000)
  if expected['dataset_count'] in (44,46,48,50,51):
   for mineral_class,alias,count,group,group_alias,group_count in [('halide','галогениды',314,'fluorite-group','группа флюорита',314),('hydroxide','гидроксиды',9,'brucite-group','группа брусита',9)]:
    control.get_by_label('Найти: Минеральный класс').fill(alias);control.get_by_label('Каталог: Минеральный класс',exact=True).select_option(mineral_class);control.get_by_role('button',name='Применить фильтры').click();summary.locator(':scope > div').first.get_by_text(str(count),exact=True).wait_for(timeout=15000)
    control.get_by_label('Найти: Общая группа (справочник)').fill(group_alias);control.get_by_label('Каталог: Общая группа (справочник)',exact=True).select_option(group);control.get_by_role('button',name='Применить фильтры').click();summary.locator(':scope > div').first.get_by_text(str(group_count),exact=True).wait_for(timeout=15000)
    if mineral_class=='halide':
     control.get_by_label('Каталог: Тип наблюдения').select_option('measured');control.get_by_role('button',name='Применить фильтры').click();summary.locator(':scope > div').first.get_by_text('304',exact=True).wait_for(timeout=15000)
     control.get_by_label('Каталог: Тип наблюдения').select_option('unknown');control.get_by_role('button',name='Применить фильтры').click();summary.locator(':scope > div').first.get_by_text('10',exact=True).wait_for(timeout=15000);page.screenshot(path=out/'01c-halide-unknown-separate.png')
    control.get_by_role('button',name='Сбросить').click();summary.locator(':scope > div').first.get_by_text(str(total),exact=True).wait_for(timeout=15000)
   hydrous_test=True
  tungsten_test=False
  if expected['dataset_count'] in (48,50,51):
   control.get_by_label('Найти: Минеральный класс').fill('вольфраматы');control.get_by_label('Каталог: Минеральный класс',exact=True).select_option('tungstate');control.get_by_role('button',name='Применить фильтры').click();summary.locator(':scope > div').first.get_by_text('576',exact=True).wait_for(timeout=15000)
   group=control.get_by_label('Каталог: Общая группа (справочник)',exact=True)
   control.get_by_label('Найти: Общая группа (справочник)').fill('группа шеелита');group.select_option('scheelite-group');control.get_by_role('button',name='Применить фильтры').click();summary.locator(':scope > div').first.get_by_text('320',exact=True).wait_for(timeout=15000)
   control.get_by_label('Найти: Общая группа (справочник)').fill('группа вольфрамита');group.select_option('wolframite-group');control.get_by_role('button',name='Применить фильтры').click();summary.locator(':scope > div').first.get_by_text('256',exact=True).wait_for(timeout=15000);page.screenshot(path=out/'01d-tungstate-ferberite.png');tungsten_test=True
   control.get_by_role('button',name='Сбросить').click();summary.locator(':scope > div').first.get_by_text(str(total),exact=True).wait_for(timeout=15000)
  geyer_test=False
  if expected['dataset_count'] in (50,51):
   control.get_by_label('Найти: Минеральный класс').fill('силикаты');control.get_by_label('Каталог: Минеральный класс',exact=True).select_option('silicate');control.get_by_role('button',name='Применить фильтры').click();summary.locator(':scope > div').first.get_by_text('7948' if expected['dataset_count']==51 else '7938',exact=True).wait_for(timeout=15000)
   group=control.get_by_label('Каталог: Общая группа (справочник)',exact=True)
   control.get_by_label('Найти: Общая группа (справочник)').fill('группа везувиана');group.select_option('vesuvianite-group');control.get_by_role('button',name='Применить фильтры').click();summary.locator(':scope > div').first.get_by_text('456',exact=True).wait_for(timeout=15000)
   control.get_by_label('Каталог: Тип наблюдения').select_option('measured');control.get_by_role('button',name='Применить фильтры').click();summary.locator(':scope > div').first.get_by_text('400',exact=True).wait_for(timeout=15000)
   control.get_by_label('Каталог: Тип наблюдения').select_option('unknown');control.get_by_role('button',name='Применить фильтры').click();summary.locator(':scope > div').first.get_by_text('56',exact=True).wait_for(timeout=15000)
   control.get_by_role('button',name='Сбросить').click();summary.locator(':scope > div').first.get_by_text(str(total),exact=True).wait_for(timeout=15000)
   control.get_by_label('Найти: Общая группа (справочник)').fill('титаниты');group.select_option('titanite-group');control.get_by_role('button',name='Применить фильтры').click();summary.locator(':scope > div').first.get_by_text('419',exact=True).wait_for(timeout=15000);page.screenshot(path=out/'01e-titanite-series.png');geyer_test=True
   control.get_by_role('button',name='Сбросить').click();summary.locator(':scope > div').first.get_by_text(str(total),exact=True).wait_for(timeout=15000)
  def phase(name,rus,n):
   control.get_by_label('Найти: Минерал',exact=True).fill(rus);select=control.get_by_label('Каталог: Минерал',exact=True);select.locator(f'option[value="{name}"]').wait_for(state='attached',timeout=15000);select.select_option(name);control.get_by_role('button',name='Применить фильтры').click();summary.locator(':scope > div').first.get_by_text(str(n),exact=True).wait_for(timeout=15000)
  empirical_phases=[('apatite','апатит'),('phlogopite','флогопит'),('spinel','шпинель'),('pyrite','пирит'),('clinopyroxene','клинопироксен')]
  if expected['dataset_count'] in (44,46,48,50,51):empirical_phases += [('fluorite','флюорит'),('brucite','брусит'),('prehnite','пренит'),('pumpellyite','пумпеллиит')]
  if expected['dataset_count'] in (46,48,50,51):empirical_phases += [('tourmaline','турмалин'),('topaz','топаз'),('petalite','петалит'),('cassiterite','касситерит'),('columbite-group','колумбит'),('triplite','триплит'),('heterosite-purpurite','гетерозит'),('varulite','варулит'),('montebrasite','монтебразит')]
  if expected['dataset_count'] in (48,50,51):empirical_phases += [('scheelite','шеелит'),('ferberite','ферберит')]
  if expected['dataset_count'] in (50,51):empirical_phases += [('vesuvianite','везувиан'),('malayaite','малайаит'),('titanite-malayaite-solid-solution','титанит–малайаит')]
  if expected['dataset_count']==51:empirical_phases += [('sodalite','содалит'),('cancrinite','канкринит'),('rhodochrosite','родохрозит'),('strontianite','стронцианит'),('ancylite-(ce)','анкилит'),('euxenite','эвксенит'),('wöhlerite','вёлерит')]
  for name,rus in empirical_phases:
   n=expected['by_phase'][name]['observations'];phase(name,rus,n)
   assert name in control.get_by_role('table',name='Покрытие по фазам и источникам').inner_text().lower()
   if name=='apatite':
    page.screenshot(path=out/'02-apatite.png');assert control.get_by_role('button',name='Записи',exact=True).count()>=3
    control.get_by_role('button',name='Записи',exact=True).first.click();control.locator('.reference-library-records button').first.wait_for(timeout=15000);control.locator('.reference-library-records button').first.click();inspector=control.get_by_role('region',name='Карточка опубликованного анализа');assert inspector.get_by_role('table',name='Состав из источника').locator('tbody tr').count()>0;assert 'DOI:' in inspector.inner_text();page.screenshot(path=out/'03-source-record.png')
  andean_test=False
  if expected['dataset_count']==51:
   control.get_by_role('button',name='Сбросить').click();summary.locator(':scope > div').first.get_by_text(str(total),exact=True).wait_for(timeout=15000)
   control.get_by_label('Найти: Общая группа (справочник)').fill('эвксенита');control.get_by_label('Каталог: Общая группа (справочник)',exact=True).select_option('euxenite-group');control.get_by_role('button',name='Применить фильтры').click();summary.locator(':scope > div').first.get_by_text('3',exact=True).wait_for(timeout=15000);page.screenshot(path=out/'01f-andean-euxenite-group.png')
   control.get_by_role('button',name='Сбросить').click();phase('sodalite','содалит',3);control.get_by_label('Каталог: Тип наблюдения').select_option('measured');control.get_by_role('button',name='Применить фильтры').click();control.get_by_text('Нет записей по заданным точным фильтрам.',exact=False).wait_for(timeout=15000)
   control.get_by_label('Каталог: Тип наблюдения').select_option('unknown');control.get_by_role('button',name='Применить фильтры').click();summary.locator(':scope > div').first.get_by_text('3',exact=True).wait_for(timeout=15000);page.screenshot(path=out/'01g-andean-unknown-granularity.png');andean_test=True
  control.get_by_role('button',name='Сбросить').click();control.get_by_label('Каталог: Материал').select_option('whole-rock');control.get_by_role('button',name='Применить фильтры').click();summary.get_by_text('17',exact=True).first.wait_for(timeout=15000);assert control.get_by_role('button',name='Сравнить',exact=True).count()==0
  control.get_by_label('Каталог: Тип наблюдения').select_option('measured');control.get_by_role('button',name='Применить фильтры').click();control.get_by_text('Нет записей по заданным точным фильтрам.',exact=False).wait_for(timeout=15000);page.screenshot(path=out/'04-honest-zero.png');page.close()
  # The same public library is installed once, independently of any project.
  page=session(True);page.get_by_role('button',name='Построение',exact=True).click();panel=page.locator('.plot-panel').first;panel.locator('svg.plot-canvas').wait_for();panel.get_by_label('Тип диаграммы').select_option('binary')
  for n,field in [(1,'SiO2'),(2,'MgO')]:
   selector=panel.get_by_label(f'Ось {n}');options=selector.locator('option').evaluate_all('els=>els.map(e=>e.value)');selector.select_option(next(v for v in options if json.loads(v)[0]==field and json.loads(v)[1]=='wt.%'))
  own=panel.locator('.plot-point').first;own.wait_for();own.press('Enter');ownid=own.get_attribute('data-analysis-id')
  page.locator('.reference-control summary').first.click();page.get_by_role('button',name='Открыть каталог минералов').click()
  control=page.locator('.reference-library-workspace');summary=control.get_by_label('Покрытие библиотеки');summary.get_by_text(str(total),exact=True).wait_for(timeout=15000)
  phase('phlogopite','флогопит',expected['by_phase']['phlogopite']['observations'])
  row=control.get_by_role('row').filter(has_text='pangaea-772275').first;row.get_by_role('button',name='Сравнить',exact=True).click()
  panel=page.locator('.plot-panel').first;panel.locator('svg.plot-canvas').wait_for();sidebar=page.locator('.reference-control');sidebar.locator('summary').first.click();assert sidebar.locator('.reference-dataset input:checked').count()==1
  sidebar.get_by_role('button',name='Показать литературу').click();panel.get_by_text('Литература: 5 из 5',exact=False).wait_for(timeout=15000);assert panel.locator('.reference-point').count()==5;assert panel.locator(f'[data-analysis-id="{ownid}"]').get_attribute('aria-pressed')=='true';page.screenshot(path=out/'05-catalog-to-plot.png')
  # Non-silicate phases use the very same catalog and exact raw-axis contract.
  for mineral,alias,dataset_id,records,plottable in [('calcite','кальцит','wajilitage-cheng-2025-sims',90,0),('pyrite','пирит','pangaea-779006',189,0),('apatite','апатит','wajilitage-cheng-2025-epma',134,130)]:
   sidebar.get_by_role('button',name='Открыть каталог минералов').click();control=page.locator('.reference-library-workspace');summary=control.get_by_label('Покрытие библиотеки');summary.locator(':scope > div').first.get_by_text(str(total),exact=True).wait_for(timeout=15000)
   phase(mineral,alias,expected['by_phase'][mineral]['observations']);row=control.get_by_role('row').filter(has_text=dataset_id).first;row.get_by_role('button',name='Сравнить',exact=True).click()
   panel=page.locator('.plot-panel').first;panel.locator('svg.plot-canvas').wait_for();sidebar=page.locator('.reference-control');sidebar.locator('summary').first.click();sidebar.get_by_role('button',name='Показать литературу').click()
   panel.get_by_text(f'Литература: {plottable} из {records}',exact=False).wait_for(timeout=15000);assert panel.locator('.reference-point').count()==plottable;assert panel.locator(f'[data-analysis-id="{ownid}"]').get_attribute('aria-pressed')=='true'
   page.screenshot(path=out/f'06-compare-{mineral}.png')
   if mineral=='apatite':
    panel.get_by_role('button',name='Выгрузить составы и источники (JSON)').click();panel.get_by_text('Сохранены составы и источники литературы.').wait_for();exported=json.loads((out/'apatite-source.json').read_text());assert exported['projection']['plottable_total']==130;assert all(r['phase']=='apatite' and r['method']=='EPMA' for r in exported['projection']['rows']);assert exported['projection']['dataset_metadata'][0]['doi']=='10.60520/IEDA/114000';assert exported['projection']['filters']['phase_original']=='Ap'
    layer=json.loads(panel.get_attribute('data-reference-layer'));layouts=page.locator('.plot-saved-layouts');layouts.locator('summary').click();layouts.get_by_label('Название раскладки').fill('Apatite QA');layouts.get_by_role('button',name='Сохранить раскладку').click();layouts.get_by_text('Сохранена раскладка',exact=False).wait_for(timeout=15000)
    page.reload();page.get_by_role('button',name='Построение',exact=True).click();layouts=page.locator('.plot-saved-layouts');layouts.locator('summary').click();layouts.get_by_role('button',name='Открыть «Apatite QA»').click();panel=page.locator('.plot-panel').first;panel.locator('.reference-point').first.wait_for(timeout=15000);assert json.loads(panel.get_attribute('data-reference-layer'))==layer
  assert not errors,errors;browser.close()
 assert before[1:]==(digest(archive),digest(source),measurements()),"catalog changed source archive or own measurements" # saved layout deliberately updates project metadata
 result={'bundles':expected['dataset_count'],'records':total,'no_project_catalog':True,'phase_records':{phase:expected['by_phase'][phase]['observations'] for phase,_ in empirical_phases},'exact_source_record_inspected':True,'zero_result_verified':True,'catalog_plot_reference_points':5,'own_selection_unchanged':True,'exact_discovery_class_group_tested':class_test,'halide_hydroxide_exact_and_kind_separation':hydrous_test,'tungstate_distinct_discovery_groups':tungsten_test,'geyer_groups_and_kind_separation':geyer_test,'andean_exact_phase_group_and_kind_separation':andean_test,'discovery_oxide_count':oxide_count if class_test else None,'discovery_spinel_group_count':spinel_count if class_test else None,'source_archive_and_own_measurements_unchanged':True,'apatite_axis_points':130,'calcite_incompatible_axes':90,'pyrite_incompatible_axes':189,'apatite_layout_hash_restored':True,'native_picker_replaced':True,'errors':errors,'commands':calls};(out/'acceptance.json').write_text(json.dumps(result,ensure_ascii=False,indent=2));print('PASS',result)
if __name__=='__main__':run(Path(sys.argv[1]).resolve(),Path(sys.argv[2]).resolve())
