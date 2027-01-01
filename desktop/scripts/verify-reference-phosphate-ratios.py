"""Actual built App + Python on real Taylor monazite and xenotime atom/P comparisons.
Exact selected elemental scope; no APFU, no valence or site assignment. Synthetic project rows use published values.
"""
import hashlib,json,mimetypes,os,sqlite3,sys
from pathlib import Path
from urllib.parse import unquote,urlsplit
from uuid import uuid4
from playwright.sync_api import sync_playwright
ROOT=Path(__file__).resolve().parents[2];sys.path[:0]=[str(ROOT/'src'),str(ROOT/'tests')]
from petrolab.ndjson_service import handle_request
from test_ree_phosphate_ratios import ratio_axis,PUBLISHED
from test_recovered_science_methods import create_project

def run(out,pack):
 out.mkdir(parents=True,exist_ok=True);os.environ['PETROLAB_REFERENCE_LIBRARY_DIR']=str(out/'reference-library');dist=ROOT/'desktop/dist/client';assert(dist/'index.html').exists();calls=[];errors=[];results={}
 def request(command,**payload):
  envelope={"protocol_version":"1.0","request_id":str(uuid4()),"command":command,"payload":payload};response=handle_request(envelope);calls.append(command);assert 'result' in response,response;return response['result']
 digest=lambda file:hashlib.sha256(file.read_bytes()).hexdigest()
 def measurements(db):
  with sqlite3.connect(db) as conn:return conn.execute('SELECT * FROM measurement ORDER BY measurement_id').fetchall()
 with sync_playwright() as pw:
  browser=pw.chromium.launch(executable_path=os.environ.get('PETROLAB_CHROMIUM') or None,args=['--no-sandbox','--disable-dev-shm-usage','--disable-gpu'])
  for method,phase,values,expected in PUBLISHED[1:]:
   folder=out/phase;folder.mkdir();metal='Ce' if phase=='monazite' else 'Y';total,num=(247,224) if phase=='monazite' else (67,48)
   db,formula=create_project(folder,method,{k:values[k] for k in ('P',metal,'Th')},phase);source=folder/'test.csv';axes=[ratio_axis(formula,metal),ratio_axis(formula,'Th')];query={'kind':'binary','project_database_path':str(db),'axes':axes};project=request('plot_data.query',**query);request('plot_spec.save',project_database_path=str(db),name='Element/P QA',analysis_ids=project['input_analysis_ids'],panels=[{'id':str(uuid4()),'kind':'binary','axes':axes}],colors={});before=(digest(source),digest(pack/'analyses.ndjson'),measurements(db));exported=folder/'element-ratios.json'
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
   page=browser.new_page(viewport={'width':1500,'height':1000});page.expose_function('petrolabTestBridge',bridge);page.add_init_script('window.__TAURI_INTERNALS__={invoke:(c,a)=>window.petrolabTestBridge(c,a||{})}');page.route('**/*',local_asset);page.on('pageerror',lambda e:errors.append(str(e)));page.goto('http://localhost:8214');page.get_by_role('button',name='Построение',exact=True).click();layouts=page.locator('.plot-saved-layouts');layouts.locator('summary').click();layouts.get_by_role('button',name='Открыть «Element/P QA»').click();panel=page.locator('.plot-panel').first;panel.locator('.plot-point').first.wait_for(timeout=15000);panel.locator('.plot-point').first.press('Enter');sidebar=page.locator('.reference-control');sidebar.locator('summary').first.click();sidebar.get_by_role('button',name='Подключить один пакет').click();sidebar.get_by_text('Справочный пакет проверен.',exact=False).wait_for(timeout=15000);sidebar.locator('.reference-dataset input').first.check();sidebar.locator('.reference-filter-details summary').click();sidebar.get_by_label('Литература: Минерал',exact=True).fill(phase);sidebar.get_by_role('button',name='Применить фильтры').click();sidebar.get_by_role('button',name='Показать литературу').click()
   panel.get_by_text(f'Литература: {num} из {total}',exact=False).wait_for(timeout=15000);assert panel.locator('.reference-point').count()==num;panel.locator('.reference-point').first.press('Enter');axis=panel.get_by_role('region',name='Происхождение расчётных осей');axis.wait_for();text=axis.inner_text();assert 'atom/P' in text and 'не структурные APFU' in text,text;page.screenshot(path=folder/'comparison.png');axis.scroll_into_view_if_needed();page.screenshot(path=folder/'basis.png')
   panel.get_by_role('button',name='Выгрузить составы и источники (JSON)').click();panel.get_by_text('Сохранены составы и источники литературы.').wait_for();j=json.loads(exported.read_text());assert j['projection']['plottable_total']==num;assert all(d['operation']=='formula_ratio' and d['unit']=='atom/P' and d['formula_basis']['phosphorus_basis']==1 for d in j['projection']['calculated_axes']['definitions']);assert all(r['matched_axes'][0]['calculation_provenance']['phosphorus_basis']==1 and r['matched_axes'][0]['unit']=='atom/P' and r['phase']==phase for r in j['projection']['rows']);assert j['projection']['dataset_metadata'][0]['doi']=='10.1007/s00126-023-01240-5';layer=json.loads(panel.get_attribute('data-reference-layer'));layouts.get_by_label('Название раскладки').fill(f'{phase} ratios literature QA');layouts.get_by_role('button',name='Сохранить раскладку').click();layouts.get_by_text('Сохранена раскладка',exact=False).wait_for(timeout=15000);page.reload();page.get_by_role('button',name='Построение',exact=True).click();layouts=page.locator('.plot-saved-layouts');layouts.locator('summary').click();layouts.get_by_role('button',name=f'Открыть «{phase} ratios literature QA»').click();panel=page.locator('.plot-panel').first;panel.locator('.reference-point').first.wait_for(timeout=15000);assert json.loads(panel.get_attribute('data-reference-layer'))==layer
   assert before==(digest(source),digest(pack/'analyses.ndjson'),measurements(db));results[phase]={'declared_total':total,'plottable':num,'excluded':total-num,'exact_reopened_hash':True,'unit':'atom/P','unchanged_source_and_measurements':True};page.close()
  assert not errors,errors;browser.close()
 result={'dataset':'Taylor 2024 hydrothermal phosphates','rows':314,'phases':results,'errors':errors,'calls':calls};(out/'acceptance.json').write_text(json.dumps(result,ensure_ascii=False,indent=2));print('PASS',result)
if __name__=='__main__':run(Path(sys.argv[1]).resolve(),Path(sys.argv[2]).resolve())
