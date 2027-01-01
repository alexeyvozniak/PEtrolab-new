"""Actual built App and Python calculated-reference smoke (PANGAEA 772275)."""
import hashlib,json,mimetypes,os,subprocess,sys
from pathlib import Path
from urllib.parse import unquote,urlsplit
from playwright.sync_api import sync_playwright
ROOT=Path(__file__).resolve().parents[2];CORE=Path(os.environ.get('PETROLAB_CORE_SRC',ROOT/'src'));sys.path.insert(0,str(CORE))
from petrolab.ndjson_service import handle_request

def run(out,pack):
 out.mkdir(parents=True,exist_ok=True);os.environ['PETROLAB_REFERENCE_LIBRARY_DIR']=str(out/'reference-library');dist=ROOT/'desktop/dist/client';assert (dist/'index.html').exists()
 fixture=json.loads(subprocess.check_output([sys.executable,str(ROOT/'desktop/tests/reference_overlay_fixture.py'),str(out/'fixture')],env={**os.environ,'PYTHONPATH':str(CORE)},text=True));db=Path(fixture['path']);source=out/'fixture/test chemistry.csv'
 def digest(p):return hashlib.sha256(p.read_bytes()).hexdigest()
 before=(digest(db),digest(source),digest(pack/'analyses.ndjson'));calls=[];errors=[];jsonpath=out/'calculated-reference.json';svgpath=out/'calculated-reference.svg'
 def bridge(command,args):
  if command=='project_database_path':return str(db)
  if command=='pick_media_folder':return str(pack)
  if command=='pick_plot_export_path':return str(jsonpath if args.get('name','').endswith('.json') else svgpath)
  assert command=='petrolab_command',command
  req=json.loads(json.dumps(args['envelope']));calls.append(req['command']);return handle_request(req)
 def local_asset(route):
  url=urlsplit(route.request.url);assert url.hostname=='localhost';file=(dist/(unquote(url.path).lstrip('/')or'index.html')).resolve()
  if not file.is_relative_to(dist) or not file.is_file():route.abort();return
  route.fulfill(body=file.read_bytes(),content_type=mimetypes.guess_type(file)[0] or 'application/octet-stream')
 with sync_playwright() as pw:
  browser=pw.chromium.launch(executable_path=os.environ.get('PETROLAB_CHROMIUM') or None,args=['--no-sandbox','--disable-dev-shm-usage','--disable-gpu']);page=browser.new_page(viewport={'width':1440,'height':1024})
  page.expose_function('petrolabTestBridge',bridge);page.add_init_script('window.__TAURI_INTERNALS__={invoke:(c,a)=>window.petrolabTestBridge(c,a||{})}');page.route('**/*',local_asset);page.on('pageerror',lambda e:errors.append(str(e)));page.goto('http://localhost:8214')
  page.get_by_role('button',name='Построение',exact=True).click();panel=page.locator('.plot-panel').first;panel.locator('svg.plot-canvas').wait_for();panel.get_by_label('Тип диаграммы').select_option('binary')
  def set_field(select,field):
   options=select.locator('option').evaluate_all('els=>els.map(e=>e.value)');select.select_option(next(v for v in options if v and json.loads(v)[0]==field and json.loads(v)[1]=='wt.%'))
  set_field(panel.get_by_label('Ось 1'),'MgO');set_field(panel.get_by_label('Ось 2'),'TiO2')
  editor=panel.locator('.plot-calculated-axis');editor.locator('summary').click()
  try:editor.locator('select').nth(1).wait_for(timeout=6000)
  except Exception:
   print('EDITOR',editor.evaluate('e=>e.outerHTML'));page.screenshot(path=out/'editor-failure.png');raise
  editor.locator('select').nth(1).select_option('mg_number')
  set_field(editor.locator('select').nth(2),'MgO');set_field(editor.locator('select').nth(3),'FeOt');editor.get_by_role('button',name='Применить расчётную ось').click()
  panel.get_by_text('Mg# (FeOt, total Fe) / TiO2',exact=True).wait_for();panel.locator('.plot-point').first.wait_for();panel.locator('.plot-point').first.press('Enter')
  control=page.locator('.reference-control');control.locator('summary').first.click();control.get_by_role('button',name='Подключить один пакет').click();control.get_by_text('Справочный пакет проверен.',exact=False).wait_for()
  control.locator('.reference-dataset input').first.check();control.get_by_role('button',name='Показать литературу').click()
  panel.get_by_text('Литература: 1 из 5',exact=False).wait_for(timeout=15000);assert panel.locator('.reference-point').count()==1
  panel.get_by_text('Ниже предела обнаружения: 4',exact=True).wait_for();panel.locator('.reference-point').first.press('Enter')
  inspector=panel.get_by_role('region',name='Карточка опубликованного анализа');axis=inspector.get_by_role('region',name='Происхождение расчётных осей');axis.wait_for();text=axis.inner_text();assert '94.42837' in text and 'суммарное Fe как FeO' in text and 'Рассчитано PetroLab' in text and 'FeOt' in text,text
  assert 'Выбранные анализы · 1' in page.locator('.plot-selection-footer').inner_text();page.screenshot(path=out/'01-mg-number-actual.png');axis.scroll_into_view_if_needed();page.screenshot(path=out/'04-calculation-provenance.png')
  panel.locator('.reference-calculated-summary summary').click();assert panel.locator('.reference-exclusions-list article').count()==4;page.screenshot(path=out/'02-below-detection-exclusions.png')
  panel.get_by_role('button',name='Выгрузить составы и источники (JSON)').click();panel.get_by_text('Сохранены составы и источники литературы.').wait_for();payload=json.loads(jsonpath.read_text());row=payload['projection']['rows'][0];assert abs(row['values'][0]-94.42836965)<1e-6 and row['values'][1]==.08
  assert row['matched_axes'][0]['value_kind']=='petrolab_calculated' and row['matched_axes'][0]['calculation_provenance']['basis']=='molar_Mg_over_Mg_plus_total_Fe'
  panel.get_by_role('button',name='Выгрузить панель').click();page.get_by_role('button',name='Сохранить графики').click();page.get_by_text('Сохранено:',exact=False).wait_for();assert 'reference-legend' in svgpath.read_text() and 'Расчётные оси' in svgpath.read_text()
  assert before==(digest(db),digest(source),digest(pack/'analyses.ndjson')),'comparison modified originals'
  layer=json.loads(panel.get_attribute('data-reference-layer'));layouts=page.locator('.plot-saved-layouts');layouts.locator('summary').click();layouts.get_by_label('Название раскладки').fill('Calculated Mg# QA');layouts.get_by_role('button',name='Сохранить раскладку').click();layouts.get_by_text('Сохранена раскладка',exact=False).wait_for(timeout=15000)
  page.reload();page.get_by_role('button',name='Построение',exact=True).click();layouts=page.locator('.plot-saved-layouts');layouts.locator('summary').click();layouts.get_by_role('button',name='Открыть «Calculated Mg# QA»').click();panel=page.locator('.plot-panel').first;panel.locator('.reference-point').first.wait_for(timeout=15000);assert json.loads(panel.get_attribute('data-reference-layer'))==layer
  assert not errors,errors;page.screenshot(path=out/'03-calculated-layout-reopened.png');browser.close()
 evidence={'actual_reference_points':1,'below_detection_excluded':4,'mg_number_total_iron_mol_percent':row['values'][0],'TiO2_wt_percent':row['values'][1],'layout_hash_restored':True,'exact_source_unchanged':before[1:]==(digest(source),digest(pack/'analyses.ndjson')),'native_dialog_replaced':True,'errors':errors,'commands':calls};(out/'acceptance.json').write_text(json.dumps(evidence,ensure_ascii=False,indent=2));print('PASS',evidence)
if __name__=='__main__':run(Path(sys.argv[1]).resolve(),Path(sys.argv[2]).resolve())
