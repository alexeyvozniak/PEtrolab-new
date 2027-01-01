"""Actual built App and Python coverage of public pinned library + licensed standalone IMA file.
No external network or user records. Only native project absence and bundle picker replaced.
Usage PETROLAB_CHROMIUM=/tmp/chromium python desktop/scripts/verify-ima-catalog.py OUT LIBRARY_ZIP IMA_NDJSON
"""
import hashlib,json,mimetypes,os,sys,zipfile
from pathlib import Path
from urllib.parse import unquote,urlsplit
from playwright.sync_api import sync_playwright
ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT/'src'))
from petrolab.ndjson_service import handle_request

def run(out,archive,names):
 out.mkdir(parents=True,exist_ok=True);lib=out/'reference-library';os.environ['PETROLAB_REFERENCE_LIBRARY_DIR']=str(lib)
 dist=ROOT/'desktop/dist/client';assert (dist/'index.html').is_file()
 with zipfile.ZipFile(archive) as z:expected=json.loads(z.read('COVERAGE.json'))
 digest=lambda file:hashlib.sha256(file.read_bytes()).hexdigest()
 before=(digest(archive),digest(names));calls=[];errors=[];last={}
 def snapshot():return {str(p.relative_to(lib)):digest(p) for p in lib.rglob('*.sqlite')}
 def bridge(command,args):
  if command=='project_database_path':raise RuntimeError('No user project selected in this public-only acceptance')
  if command=='pick_reference_bundle':assert args.get('folder') is False;return str(archive)
  assert command=='petrolab_command',command
  request=json.loads(json.dumps(args['envelope']));calls.append(request['command']);reply=handle_request(request)
  if request['command']=='reference.coverage' and request['payload'].get('filters',{}).get('phase_original') in ('pyrite','Calcite'):last['exact']=reply
  return reply
 def asset(route):
  uri=urlsplit(route.request.url);assert uri.hostname=='localhost'
  file=(dist/(unquote(uri.path).lstrip('/') or 'index.html')).resolve()
  if not file.is_relative_to(dist) or not file.is_file():route.abort();return
  route.fulfill(body=file.read_bytes(),content_type=mimetypes.guess_type(file)[0] or 'application/octet-stream')
 with sync_playwright() as pw:
  browser=pw.chromium.launch(executable_path=os.getenv('PETROLAB_CHROMIUM') or None,args=['--no-sandbox','--disable-dev-shm-usage','--disable-gpu','--disable-software-rasterizer']);page=browser.new_page(viewport={'width':1280,'height':900},device_scale_factor=1)
  page.expose_function('petrolabTestBridge',bridge);page.add_init_script('window.__TAURI_INTERNALS__={invoke:(c,a)=>window.petrolabTestBridge(c,a||{})}');page.route('**/*',asset);page.on('pageerror',lambda e:errors.append(str(e)));page.goto('http://localhost:8213')
  page.get_by_role('button',name='Минералы',exact=True).click();control=page.locator('.reference-library-workspace');control.get_by_text('Пакеты ещё не подключены.',exact=False).wait_for()
  ima=control.locator('details.ima-catalog');ima.locator('summary').click();upload=ima.get_by_label('Файл номенклатуры IMA')
  upload.set_input_files({'name':'fake.ndjson','mimeType':'application/x-ndjson','buffer':b'{}\n'});ima.get_by_role('alert').wait_for();assert not ima.get_by_role('table',name='Названия IMA').count()
  upload.set_input_files(str(names));ima.get_by_text('Проверено названий: 6252.',exact=False).wait_for(timeout=15000)
  table=ima.get_by_role('table',name='Названия IMA');assert table.locator('tbody tr').count()==32
  search=ima.get_by_label('Найти название IMA');search.fill('Pyrite');pyrite=table.get_by_role('row').filter(has=page.get_by_role('button',name='Pyrite',exact=True));pyrite.wait_for();assert pyrite.locator('[data-ima-availability]').get_attribute('data-ima-availability')=='unchecked'
  check=ima.get_by_role('button',name='Проверить исходные названия в выбранных версиях');assert check.is_disabled();assert 'reference.install_bundle' not in calls
  search.fill('');ima.get_by_role('button',name='Следующие названия').click();ima.get_by_text('33–64 из 6252',exact=True).wait_for()
  ima.get_by_label('Статус IMA').select_option('A ?');assert table.locator('tbody tr').count()==6;ima.get_by_label('Статус IMA').select_option('');search.fill('Pyrite')
  control.get_by_role('button',name='Подключить ZIP-библиотеку').click();preview=control.get_by_role('region',name='Предпросмотр библиотеки')
  n=expected['dataset_count'];total=expected['totals']['observations'];preview.get_by_text(f'Проверено наборов: {n} · записей {total}').wait_for(timeout=60000);preview.get_by_role('button',name=f'Установить · {n}').click()
  control.get_by_text(f'Установлено новых пакетов: {n}.').wait_for(timeout=60000);summary=control.get_by_label('Покрытие библиотеки');summary.get_by_text(str(total),exact=True).wait_for(timeout=60000)
  installed=snapshot();assert len(installed)==n
  check.click();ima.get_by_text(f'Проверены индивидуальные опубликованные измерения: {n} выбранных версий.',exact=False).wait_for(timeout=60000)
  assert pyrite.locator('[data-ima-availability]').get_attribute('data-ima-availability')=='exact_label';pyrite.get_by_role('button',name='Pyrite',exact=True).click();card=ima.get_by_role('region',name='Карточка названия IMA')
  card.get_by_label('Исходное совпавшее название').select_option('pyrite');card.get_by_role('button',name='Проверить число записей и измерений').click();exact=card.get_by_label('Подтверждённое покрытие исходной надписи');exact.wait_for(timeout=60000)
  counts=last['exact']['result']['totals'];assert counts['records']==189 and counts['individual_measured_numeric_slots']>0
  assert exact.get_by_text('189',exact=True).is_visible();exact.screenshot(path=out/'01-pyrite-source.png');ima.screenshot(path=out/'02-ima-1280.png')
  card.get_by_role('button',name='Открыть эти составы в каталоге').click();summary.locator(':scope > div').first.get_by_text('189',exact=True).wait_for(timeout=60000);assert control.get_by_label('Каталог: Название в источнике').input_value()=='pyrite'
  search.fill('Calcite');calcite=table.get_by_role('row').filter(has=page.get_by_role('button',name='Calcite',exact=True));calcite.wait_for()
  # The exact Andean Calcite source label enters v10; before v10 no literal name existed.
  calcite_exact=2 if n==51 else 0
  assert calcite.locator('[data-ima-availability]').get_attribute('data-ima-availability')==('exact_label' if calcite_exact else 'canonical_only')
  calcite.get_by_role('button',name='Calcite',exact=True).click()
  if calcite_exact:
   card.get_by_label('Исходное совпавшее название').select_option('Calcite');card.get_by_role('button',name='Проверить число записей и измерений').click();exact=card.get_by_label('Подтверждённое покрытие исходной надписи');exact.wait_for(timeout=60000)
   c=last['exact']['result']['totals'];assert c['records']==2 and c['individual_measured_numeric_slots']==16;assert exact.get_by_text('2',exact=True).is_visible();exact.screenshot(path=out/'02b-calcite-new-exact-source.png')
  else:assert not card.get_by_label('Исходное совпавшее название').count()
  page.set_viewport_size({'width':1024,'height':768});assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth');assert ima.locator('.project-search-table').evaluate('e=>e.scrollWidth<=e.clientWidth+1');table.screenshot(path=out/'03-ima-1024-canonical-only.png');card.screenshot(path=out/'04-ima-1024-name-card.png')
  search.fill('Chromite');chromite=table.get_by_role('row').filter(has=page.get_by_role('button',name='Chromite',exact=True));chromite.wait_for();assert chromite.locator('[data-ima-availability]').get_attribute('data-ima-availability') in ('no_exact_label','incomplete')
  search.fill('Abellaite');rare=table.get_by_role('row').filter(has=page.get_by_role('button',name='Abellaite',exact=True));rare.wait_for();assert rare.locator('[data-ima-availability]').get_attribute('data-ima-availability') in ('no_exact_label','incomplete')
  # Selecting one new scope invalidates all old-name badges; no source version is silently replaced.
  control.get_by_label('Версия справочного набора').select_option(index=1);assert rare.locator('[data-ima-availability]').get_attribute('data-ima-availability')=='unchecked'
  ima.get_by_role('button',name='Отключить номенклатуру (только этот сеанс)').click();assert not table.count();assert snapshot()==installed
  assert not errors,errors;browser.close()
 assert before==(digest(archive),digest(names));assert calls.count('reference.install_bundle')==2
 result={'bundles':n,'records':total,'catalogue_names':6252,'pyrite_exact_measured':counts['records'],'pyrite_numeric_slots':counts['individual_measured_numeric_slots'],'calcite_canonical_only':not bool(calcite_exact),'calcite_exact_measured':calcite_exact,'chromite_not_inferred':True,'scope_change_invalidates':True,'library_bytes_unchanged':True,'licensed_names_file_unchanged':True,'screen_1280_1024':True,'errors':errors,'commands':calls};(out/'acceptance.json').write_text(json.dumps(result,ensure_ascii=False,indent=2));print('PASS',result)
if __name__=='__main__':run(*(Path(x).resolve() for x in sys.argv[1:4]))
