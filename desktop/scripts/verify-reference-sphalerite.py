"""Actual built App + Python on 36 real published PANGAEA sphalerite rows, 1 measured S basis."""
import hashlib,json,mimetypes,os,sqlite3,sys
from pathlib import Path
from urllib.parse import unquote,urlsplit
from uuid import uuid4
from playwright.sync_api import sync_playwright
ROOT=Path(__file__).resolve().parents[2];sys.path[:0]=[str(ROOT/'src'),str(ROOT/'tests')]
from petrolab.ndjson_service import handle_request
from petrolab.sphalerite_formula import SPHALERITE_S
from test_recovered_science_methods import create_project,apfu

def run(out,pack):
 out.mkdir(parents=True,exist_ok=True);os.environ['PETROLAB_REFERENCE_LIBRARY_DIR']=str(out/'reference-library');dist=ROOT/'desktop/dist/client';assert(dist/'index.html').exists();calls=[];errors=[]
 db,run=create_project(out,SPHALERITE_S,{'S':34.86,'Zn':55.47,'Fe':5.42},'sphalerite');source=out/'test.csv'
 def request(command,**payload):
  envelope={"protocol_version":"1.0","request_id":str(uuid4()),"command":command,"payload":payload};response=handle_request(envelope);calls.append(command);assert 'result' in response,response;return response['result']
 query={'kind':'binary','project_database_path':str(db),'axes':[apfu(run,'Zn'),apfu(run,'Fe')]};project=request('plot_data.query',**query);panel_spec={'id':str(uuid4()),'kind':'binary','axes':query['axes']};request('plot_spec.save',project_database_path=str(db),name='Sphalerite QA',analysis_ids=project['input_analysis_ids'],panels=[panel_spec],colors={})
 digest=lambda file:hashlib.sha256(file.read_bytes()).hexdigest()
 def measurements():
  with sqlite3.connect(db) as conn:return conn.execute('SELECT * FROM measurement ORDER BY measurement_id').fetchall()
 before=(digest(source),digest(pack/'analyses.ndjson'),measurements());exported=out/'sphalerite-provenance.json'
 def bridge(command,args):
  if command=='project_database_path':return str(db)
  if command=='pick_media_folder':return str(pack)
  if command=='pick_plot_export_path':return str(exported)
  assert command=='petrolab_command',command
  req=json.loads(json.dumps(args['envelope']));calls.append(req['command']);return handle_request(req)
 def local_asset(route):
  uri=urlsplit(route.request.url);assert uri.hostname=='localhost';file=(dist/(unquote(uri.path).lstrip('/')or'index.html')).resolve()
  if not file.is_relative_to(dist) or not file.is_file():route.abort();return
  route.fulfill(body=file.read_bytes(),content_type=mimetypes.guess_type(file)[0] or 'application/octet-stream')
 with sync_playwright() as pw:
  browser=pw.chromium.launch(executable_path=os.environ.get('PETROLAB_CHROMIUM') or None,args=['--no-sandbox','--disable-dev-shm-usage','--disable-gpu']);page=browser.new_page(viewport={'width':1500,'height':1000});page.expose_function('petrolabTestBridge',bridge);page.add_init_script('window.__TAURI_INTERNALS__={invoke:(c,a)=>window.petrolabTestBridge(c,a||{})}');page.route('**/*',local_asset);page.on('pageerror',lambda e:errors.append(str(e)));page.goto('http://localhost:8214');page.get_by_role('button',name='Построение',exact=True).click();layouts=page.locator('.plot-saved-layouts');layouts.locator('summary').click();layouts.get_by_role('button',name='Открыть «Sphalerite QA»').click();panel=page.locator('.plot-panel').first;panel.locator('.plot-point').first.wait_for(timeout=15000);panel.locator('.plot-point').first.press('Enter');sidebar=page.locator('.reference-control');sidebar.locator('summary').first.click();sidebar.get_by_role('button',name='Подключить один пакет').click();sidebar.get_by_text('Справочный пакет проверен.',exact=False).wait_for(timeout=15000);sidebar.locator('.reference-dataset input').first.check();sidebar.locator('.reference-filter-details summary').click();sidebar.get_by_label('Литература: Минерал',exact=True).fill('sphalerite');sidebar.get_by_role('button',name='Применить фильтры').click();sidebar.get_by_role('button',name='Показать литературу').click()
  panel.get_by_text('Литература: 36 из 36',exact=False).wait_for(timeout=15000);assert panel.locator('.reference-point').count()==36;panel.locator('.reference-point').first.press('Enter');axis=panel.get_by_role('region',name='Происхождение расчётных осей');axis.wait_for();assert 'измеренной S · не структурная формула, не валентность' in axis.inner_text();page.screenshot(path=out/'01-sphalerite-36-points.png');axis.scroll_into_view_if_needed();page.screenshot(path=out/'02-sphalerite-basis.png')
  panel.get_by_role('button',name='Выгрузить составы и источники (JSON)').click();panel.get_by_text('Сохранены составы и источники литературы.').wait_for();j=json.loads(exported.read_text());assert j['projection']['plottable_total']==36;assert j['projection']['calculated_axes']['definitions'][0]['formula_basis']['sulfur_basis']==1;assert all(r['matched_axes'][0]['calculation_provenance']['sulfur_basis']==1 for r in j['projection']['rows']);assert all(r['phase']=='sphalerite' for r in j['projection']['rows']);assert j['projection']['dataset_metadata'][0]['doi']=='10.1594/PANGAEA.779008';layer=json.loads(panel.get_attribute('data-reference-layer'));layouts.get_by_label('Название раскладки').fill('Sphalerite literature QA');layouts.get_by_role('button',name='Сохранить раскладку').click();layouts.get_by_text('Сохранена раскладка',exact=False).wait_for(timeout=15000);page.reload();page.get_by_role('button',name='Построение',exact=True).click();layouts=page.locator('.plot-saved-layouts');layouts.locator('summary').click();layouts.get_by_role('button',name='Открыть «Sphalerite literature QA»').click();panel=page.locator('.plot-panel').first;panel.locator('.reference-point').first.wait_for(timeout=15000);assert json.loads(panel.get_attribute('data-reference-layer'))==layer;assert not errors,errors;browser.close()
 assert before==(digest(source),digest(pack/'analyses.ndjson'),measurements());result={'reference_points':36,'dataset':'PANGAEA.779008','measured_sulfur_basis':1,'nonstructural_no_valence':True,'source_unchanged':True,'own_measurements_unchanged':True,'exact_reopened_hash':True,'errors':errors,'calls':calls};(out/'acceptance.json').write_text(json.dumps(result,ensure_ascii=False,indent=2));print('PASS',result)
if __name__=='__main__':run(Path(sys.argv[1]).resolve(),Path(sys.argv[2]).resolve())
